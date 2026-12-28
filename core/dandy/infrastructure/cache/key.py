import hashlib
import struct
import threading
from typing import Any
from weakref import WeakKeyDictionary

from pydantic import BaseModel

from dandy.infrastructure.cache.exceptions import CacheUsageError
from dandy.shared.constants import CACHE_KEY_HASH_LAYER_LIMIT
from dandy.shared.context import current_project_context

_MODEL_SCHEMA_STR_LOCK = threading.Lock()
_MODEL_SCHEMA_STR_CACHE: WeakKeyDictionary[type[BaseModel], str] = WeakKeyDictionary()


def _cached_model_schema_str(model_class: type[BaseModel]) -> str:
    with _MODEL_SCHEMA_STR_LOCK:
        cached = _MODEL_SCHEMA_STR_CACHE.get(model_class)
    if cached is not None:
        return cached

    schema_str = str(model_class.model_json_schema())
    with _MODEL_SCHEMA_STR_LOCK:
        return _MODEL_SCHEMA_STR_CACHE.setdefault(model_class, schema_str)


def _update_length_prefixed(hasher: Any, value: str) -> None:
    # Dynamic seam: any hashlib hash object (shake_128 vs sha256 expose different
    # digests), so only the shared update() contract is named here.
    encoded = value.encode('utf-8')
    hasher.update(struct.pack('>Q', len(encoded)))
    hasher.update(encoded)


def generate_cache_key(decorated_function: object, *args, **kwargs) -> str:
    hasher = hashlib.shake_128()
    _update_length_prefixed(hasher, str(decorated_function.__module__))
    _update_length_prefixed(hasher, str(decorated_function.__qualname__))

    hasher.update(struct.pack('>Q', len(args)))
    for arg in args:
        _update_length_prefixed(hasher, convert_to_hashable_str(arg))

    hasher.update(struct.pack('>Q', len(kwargs)))
    for key, value in sorted(kwargs.items()):
        _update_length_prefixed(hasher, str(key))
        _update_length_prefixed(hasher, convert_to_hashable_str(value))

    return hasher.hexdigest(16)


def convert_to_hashable_str(hashable_value: Any, hash_layer: int = 1) -> str:  # noqa: PLR0912
    # Dynamic seam: the cache-hashable universe is any object a call site passes,
    # walked structurally rather than typed.
    hashable_string = str(None)

    if hash_layer <= CACHE_KEY_HASH_LAYER_LIMIT:
        try:
            if isinstance(hashable_value, type):
                if issubclass(hashable_value, BaseModel):
                    hashable_string = _cached_model_schema_str(hashable_value)
                else:
                    hashable_string = str(hashable_value.__qualname__)

            elif hasattr(hashable_value, 'deep_hash'):
                hashable_string = hashable_value.deep_hash()

            elif isinstance(hashable_value, BaseModel):
                hashable_string = str(hashable_value.model_dump())

            elif isinstance(hashable_value, dict):
                sorted_items = sorted(
                    (
                        (key, convert_to_hashable_str(value, hash_layer + 1))
                        for key, value in hashable_value.items()
                    ),
                    key=lambda item: (type(item[0]).__qualname__, str(item[0])),
                )
                hashable_string = str(dict(sorted_items))

            elif isinstance(hashable_value, (list, tuple)):
                hashable_string = str(
                    [convert_to_hashable_str(item, hash_layer + 1) for item in hashable_value]
                )

            elif isinstance(hashable_value, (set, frozenset)):
                hashable_string = str(
                    sorted(convert_to_hashable_str(item, hash_layer + 1) for item in hashable_value)
                )

            elif hasattr(hashable_value, 'recorder_event_id'):
                parts = [str(hashable_value.__class__.__qualname__)]
                project_context = current_project_context()
                if project_context is not None and project_context.project_base_path is not None:
                    parts.append(str(project_context.project_base_path.resolve()))
                llm_config = getattr(hashable_value, 'llm_config', None)
                if llm_config is not None and hasattr(llm_config, 'deep_hash'):
                    parts.append(str(llm_config.deep_hash()))
                hashable_string = '|'.join(parts)

            elif hasattr(hashable_value, '__dict__'):
                hashable_string = convert_to_hashable_str(hashable_value.__dict__, hash_layer + 1)

            else:
                hashable_string = str(hashable_value)

        except TypeError as error:
            message = f'Object "{hashable_value}" is not hashable'
            raise CacheUsageError(message) from error

    return hashable_string
