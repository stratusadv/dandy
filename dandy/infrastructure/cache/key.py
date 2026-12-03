import hashlib
import struct
import threading
from typing import Any
from weakref import WeakKeyDictionary

from pydantic import BaseModel

from dandy.infrastructure.cache.exceptions import CacheUsageError
from dandy.shared.constants import CACHE_KEY_HASH_LAYER_LIMIT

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
    encoded = value.encode('utf-8')
    hasher.update(struct.pack('>Q', len(encoded)))
    hasher.update(encoded)


def generate_cache_key(func: object, *args, **kwargs) -> str:
    hasher = hashlib.shake_128()
    _update_length_prefixed(hasher, str(func.__module__))
    _update_length_prefixed(hasher, str(func.__qualname__))

    hasher.update(struct.pack('>Q', len(args)))
    for arg in args:
        _update_length_prefixed(hasher, convert_to_hashable_str(arg))

    hasher.update(struct.pack('>Q', len(kwargs)))
    for key, value in sorted(kwargs.items()):
        _update_length_prefixed(hasher, str(key))
        _update_length_prefixed(hasher, convert_to_hashable_str(value))

    return hasher.hexdigest(16)


def convert_to_hashable_str(obj: Any, hash_layer: int = 1) -> str:  # noqa: PLR0912
    hashable_string = str(None)

    if hash_layer <= CACHE_KEY_HASH_LAYER_LIMIT:
        try:
            if isinstance(obj, type):
                if issubclass(obj, BaseModel):
                    hashable_string = _cached_model_schema_str(obj)
                else:
                    hashable_string = str(obj.__qualname__)

            elif hasattr(obj, 'deep_hash'):
                hashable_string = obj.deep_hash()

            elif isinstance(obj, BaseModel):
                hashable_string = str(obj.model_dump())

            elif isinstance(obj, dict):
                sorted_items = sorted(
                    (
                        (key, convert_to_hashable_str(value, hash_layer + 1))
                        for key, value in obj.items()
                    ),
                    key=lambda item: (type(item[0]).__qualname__, str(item[0])),
                )
                hashable_string = str(dict(sorted_items))

            elif isinstance(obj, (list, tuple)):
                hashable_string = str([convert_to_hashable_str(x, hash_layer + 1) for x in obj])

            elif isinstance(obj, (set, frozenset)):
                hashable_string = str(
                    sorted(convert_to_hashable_str(x, hash_layer + 1) for x in obj)
                )

            elif hasattr(obj, 'recorder_event_id'):
                hashable_string = str(obj.__class__.__qualname__)

            elif hasattr(obj, '__dict__'):
                hashable_string = convert_to_hashable_str(obj.__dict__, hash_layer + 1)

            else:
                hashable_string = str(obj)

        except TypeError as error:
            message = f'Object "{obj}" is not hashable'
            raise CacheUsageError(message) from error

    return hashable_string
