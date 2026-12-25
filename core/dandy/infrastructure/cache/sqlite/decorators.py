import threading
from functools import wraps
from typing import Callable

from dandy.infrastructure.cache.decorators import cache_decorator_function
from dandy.infrastructure.cache.sqlite.cache import SqliteCache
from dandy.shared.constants import CACHE_DEFAULT_NAME
from dandy.shared.settings import settings


def cache_to_sqlite(cache_name: str = CACHE_DEFAULT_NAME, limit: int | None = None) -> Callable:
    def decorator(decorated_function: Callable) -> Callable:
        cache: SqliteCache | None = None
        cache_lock = threading.Lock()

        def get_cache() -> SqliteCache:
            nonlocal cache
            if cache is None:
                with cache_lock:
                    if cache is None:
                        resolved_limit = settings.CACHE_SQLITE_LIMIT if limit is None else limit
                        cache = SqliteCache(cache_name=cache_name, limit=resolved_limit)
            return cache

        @wraps(decorated_function)
        def wrapper(*args, **kwargs) -> Callable:
            return cache_decorator_function(get_cache(), decorated_function, *args, **kwargs)

        return wrapper

    return decorator
