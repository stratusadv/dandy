"""Safe JSON-based serialization for `SqliteCache` without `pickle`.

Handles JSON primitives, containers (`tuple`, `set`, `frozenset`, `bytes`,
`Path`, `date`/`datetime`), `pydantic.BaseModel` subclasses (via
`model_validate`), and plain data objects already loaded in `sys.modules` whose
constructor does not override `object.__new__` (hydrated strictly via
`__dict__` with zero callable execution). Never imports arbitrary modules and
never invokes `__reduce__`, `__setstate__`, or `__init__`.
"""

from __future__ import annotations

import base64
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

_TYPE_KEY = '__dandy_cache_type__'
_MAX_DEPTH = 32

_FORBIDDEN_OBJECT_MODULE_PREFIXES: tuple[str, ...] = (
    'builtins',
    'code',
    'codecs',
    'ctypes',
    'functools',
    'importlib',
    'io',
    'marshal',
    'nt',
    'operator',
    'os',
    'pdb',
    'pickle',
    'posix',
    'runpy',
    'shutil',
    'socket',
    'subprocess',
    'sys',
    'tempfile',
    'types',
    'webbrowser',
)


def _is_forbidden_module(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(f'{prefix}.')
        for prefix in _FORBIDDEN_OBJECT_MODULE_PREFIXES
    )


def _resolve_loaded_class(module_name: str, qualname: str) -> type | None:
    if not module_name or not qualname or '<locals>' in qualname:
        return None
    if _is_forbidden_module(module_name):
        return None

    module = sys.modules.get(module_name)
    if module is None:
        return None

    target: Any = module
    for part in qualname.split('.'):
        if part.startswith('_'):
            return None
        target = getattr(target, part, None)
        if target is None:
            return None

    return target if isinstance(target, type) else None


def _encode_scalar_tagged(value: Any) -> dict[str, Any] | None:
    if isinstance(value, bytes):
        return {_TYPE_KEY: 'bytes', 'data': base64.b64encode(value).decode('ascii')}
    if isinstance(value, Path):
        return {_TYPE_KEY: 'path', 'data': str(value)}
    if isinstance(value, datetime):
        return {_TYPE_KEY: 'datetime', 'data': value.isoformat()}
    if isinstance(value, date):
        return {_TYPE_KEY: 'date', 'data': value.isoformat()}
    return None


def _encode_container(value: Any, depth: int) -> Any:
    if isinstance(value, tuple):
        return {_TYPE_KEY: 'tuple', 'items': [_encode(item, depth=depth + 1) for item in value]}
    if isinstance(value, set):
        return {_TYPE_KEY: 'set', 'items': [_encode(item, depth=depth + 1) for item in value]}
    if isinstance(value, frozenset):
        return {_TYPE_KEY: 'frozenset', 'items': [_encode(item, depth=depth + 1) for item in value]}
    if isinstance(value, list):
        return [_encode(item, depth=depth + 1) for item in value]
    if _TYPE_KEY in value or any(not isinstance(key, str) for key in value):
        return {
            _TYPE_KEY: 'dict',
            'items': [
                [_encode(key, depth=depth + 1), _encode(item, depth=depth + 1)]
                for key, item in value.items()
            ],
        }
    return {key: _encode(item, depth=depth + 1) for key, item in value.items()}


def _encode_object(value: Any, depth: int) -> dict[str, Any]:
    cls = type(value)
    if isinstance(value, BaseModel):
        return {
            _TYPE_KEY: 'pydantic',
            'module': cls.__module__,
            'qualname': cls.__qualname__,
            'data': value.model_dump(mode='json'),
        }

    if (
        hasattr(value, '__dict__')
        and cls.__new__ is object.__new__
        and not _is_forbidden_module(cls.__module__)
        and '<locals>' not in cls.__qualname__
    ):
        return {
            _TYPE_KEY: 'object',
            'module': cls.__module__,
            'qualname': cls.__qualname__,
            'attrs': {
                attr_name: _encode(attr_value, depth=depth + 1)
                for attr_name, attr_value in value.__dict__.items()
            },
        }

    message = f'Type "{cls.__module__}.{cls.__qualname__}" is not safely cacheable.'
    raise TypeError(message)


def _encode(value: Any, *, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        message = 'Cached value exceeds maximum serialization depth.'
        raise ValueError(message)

    if value is None or isinstance(value, (bool, int, float, str)):
        return value

    tagged = _encode_scalar_tagged(value)
    if tagged is not None:
        return tagged

    if isinstance(value, (tuple, set, frozenset, list, dict)):
        return _encode_container(value, depth)

    return _encode_object(value, depth)


def _decode_scalar_tag(tag: str, data: str) -> Any:
    decoders = {
        'bytes': lambda text: base64.b64decode(text.encode('ascii')),
        'path': Path,
        'datetime': datetime.fromisoformat,
        'date': date.fromisoformat,
    }
    decoder = decoders.get(tag)
    return decoder(data) if decoder is not None else None


def _decode_container_tag(tag: str, items: list[Any], depth: int) -> Any:
    if tag == 'tuple':
        return tuple(_decode(item, depth=depth + 1) for item in items)
    if tag == 'set':
        return {_decode(item, depth=depth + 1) for item in items}
    if tag == 'frozenset':
        return frozenset(_decode(item, depth=depth + 1) for item in items)
    if tag == 'dict':
        return {
            _decode(pair[0], depth=depth + 1): _decode(pair[1], depth=depth + 1)
            for pair in items
            if isinstance(pair, list) and len(pair) == 2
        }
    return None


def _decode_object_tag(tag: str, raw: dict[str, Any], depth: int) -> Any:
    resolved_class = _resolve_loaded_class(
        str(raw.get('module') or ''), str(raw.get('qualname') or '')
    )
    if resolved_class is None:
        return None
    if tag == 'pydantic' and issubclass(resolved_class, BaseModel):
        return resolved_class.model_validate(raw.get('data'))
    if (
        tag == 'object'
        and isinstance(raw.get('attrs'), dict)
        and resolved_class.__new__ is object.__new__
    ):
        instance = object.__new__(resolved_class)
        instance.__dict__.update(
            {
                key: _decode(item, depth=depth + 1)
                for key, item in raw['attrs'].items()
                if isinstance(key, str)
            }
        )
        return instance
    return None


def _decode_tagged_dict(tag: str, raw: dict[str, Any], depth: int) -> Any:
    if isinstance(raw.get('data'), str) and tag in {'bytes', 'path', 'datetime', 'date'}:
        return _decode_scalar_tag(tag, raw['data'])
    if isinstance(raw.get('items'), list):
        return _decode_container_tag(tag, raw['items'], depth)
    if tag in {'pydantic', 'object'}:
        return _decode_object_tag(tag, raw, depth)
    return None


def _decode(raw: Any, *, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH or raw is None or isinstance(raw, (bool, int, float, str)):
        return None if depth > _MAX_DEPTH else raw
    if isinstance(raw, list):
        return [_decode(item, depth=depth + 1) for item in raw]
    if not isinstance(raw, dict):
        return None

    tag = raw.get(_TYPE_KEY)
    if tag is None:
        return {key: _decode(item, depth=depth + 1) for key, item in raw.items()}
    return _decode_tagged_dict(tag, raw, depth) if isinstance(tag, str) else None


def serialize_cache_value(value: Any) -> bytes:
    """Serialize a cached Python value into UTF-8 JSON bytes without `pickle`."""
    return json.dumps(_encode(value), separators=(',', ':')).encode('utf-8')


def deserialize_cache_value(payload: bytes | str) -> Any | None:
    """Deserialize UTF-8 JSON cache bytes safely, returning `None` on malformed or legacy data."""
    try:
        text = payload.decode('utf-8') if isinstance(payload, bytes) else payload
        decoded = json.loads(text)
    except (UnicodeDecodeError, ValueError, TypeError):
        return None

    try:
        return _decode(decoded)
    except (ValueError, TypeError):
        return None
