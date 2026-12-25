from typing import Any, Callable

from dandy.domain.intel.intel import BaseIntel
from dandy.infrastructure.cache.cache import BaseCache
from dandy.infrastructure.cache.key import generate_cache_key
from dandy.infrastructure.recorder.events import Event, EventAttribute, EventType
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.infrastructure.recorder.utils import generate_recorder_event_id
from dandy.shared.utils import pascal_to_title_case


def cache_decorator_function(
    cache: BaseCache, decorated_function: Callable, *args, **kwargs
) -> Any:
    cache_key = generate_cache_key(decorated_function, *args, **kwargs)

    cached_value = cache.get(cache_key)

    # `is not None` because a cached falsy value ('', 0, False, an empty
    # Intel) is still a hit and must be served, not recomputed.
    if cached_value is not None:
        if Recorder.should_capture():
            if isinstance(cached_value, BaseIntel):
                response = cached_value.model_dump_json(indent=4)
            else:
                response = str(cached_value)

            Recorder.add_event(
                Event(
                    id=generate_recorder_event_id(),
                    object_name=pascal_to_title_case(cache.__class__.__qualname__),
                    callable_name='Response',
                    type=EventType.RESPONSE,
                    attributes=[EventAttribute(key='Cached Response', value=response)],
                )
            )

        return cached_value

    value = decorated_function(*args, **kwargs)

    cache.set(cache_key, value)

    return value
