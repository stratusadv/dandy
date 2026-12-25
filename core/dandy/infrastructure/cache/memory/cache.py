import threading
from collections import OrderedDict
from typing import Any

from dandy.infrastructure.cache.cache import BaseCache
from dandy.shared.constants import CACHE_DEFAULT_NAME

# Dynamic seam: cached values are anything a decorated function returned.
_memory_cache: dict[str, OrderedDict[str, Any]] = {}
_memory_cache_lock = threading.RLock()


class MemoryCache(BaseCache):
    """An in-process LRU cache.

    Dynamic seam: the stored values are anything a decorated function returned,
    so every value type below stays `Any`.
    """

    cache_name: str
    limit: int

    @property
    def _cache(self) -> OrderedDict[str, Any]:
        with _memory_cache_lock:
            if self.cache_name not in _memory_cache:
                _memory_cache[self.cache_name] = OrderedDict()

            return _memory_cache[self.cache_name]

    def __len__(self) -> int:
        with _memory_cache_lock:
            return len(self._cache)

    def get(self, key: str) -> Any | None:
        with _memory_cache_lock:
            cache = self._cache
            if key not in cache:
                return None

            cache.move_to_end(key)
            return cache[key]

    def set(self, key: str, value: Any) -> None:
        with _memory_cache_lock:
            cache = self._cache
            cache[key] = value
            cache.move_to_end(key)
            self.clean()

    def clean(self) -> None:
        with _memory_cache_lock:
            cache = self._cache
            while len(cache) > self.limit:
                cache.popitem(last=False)

    @classmethod
    def clear(cls, cache_name: str = CACHE_DEFAULT_NAME) -> None:
        with _memory_cache_lock:
            if cache_name in _memory_cache:
                _memory_cache[cache_name].clear()

    @classmethod
    def clear_all(cls) -> None:
        with _memory_cache_lock:
            _memory_cache.clear()

    @classmethod
    def destroy_all(cls) -> None:
        cls.clear_all()
