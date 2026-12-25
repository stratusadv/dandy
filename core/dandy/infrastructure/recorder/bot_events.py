from __future__ import annotations

import functools
import json
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Callable

from dandy.infrastructure.recorder.events import Event, EventAttribute, EventType
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.infrastructure.recorder.utils import generate_recorder_event_id, json_default
from dandy.shared.utils import pascal_to_title_case

if TYPE_CHECKING:
    from dandy.application.bot.bot import Bot

# Track active Bot.process() invocations per execution context (thread/task)
# rather than mutating attributes on `self`, so super().process() avoids
# double-recording without concurrent calls on the same bot racing each other.
_active_bot_calls: ContextVar[frozenset[int]] = ContextVar('_active_bot_calls', default=frozenset())


def _record_process_call(self: Bot, method: Callable, args: tuple, kwargs: dict) -> Any:
    # Dynamic seam: the return value is whatever the wrapped bot's process
    # produced, and the recorder passes it through untouched.
    bot_key = id(self)
    active_calls = _active_bot_calls.get()
    should_record = Recorder.should_capture() and bot_key not in active_calls
    event_id = generate_recorder_event_id() if should_record else ''

    token = None
    if should_record:
        Recorder.add_event(
            Event(
                id=event_id,
                object_name=pascal_to_title_case(self.__class__.__qualname__),
                callable_name='Process',
                type=EventType.RUN,
                attributes=[
                    EventAttribute(key='Module', value=self.__class__.__module__),
                    EventAttribute(
                        key='Args',
                        value=json.dumps(args, indent=4, default=json_default),
                        is_card=True,
                    ),
                    EventAttribute(
                        key='Kwargs',
                        value=json.dumps(kwargs, indent=4, default=json_default),
                        is_card=True,
                    ),
                ],
            )
        )

        token = _active_bot_calls.set(active_calls | {bot_key})

    try:
        result = method(*args, **kwargs)
    finally:
        if token is not None:
            _active_bot_calls.reset(token)

    if should_record and Recorder.should_capture():
        Recorder.add_event(
            Event(
                id=event_id,
                object_name=pascal_to_title_case(self.__class__.__qualname__),
                callable_name='Process Returned Result',
                type=EventType.RESULT,
                attributes=[
                    EventAttribute(key='Module', value=self.__class__.__module__),
                    EventAttribute(
                        key='Returned Result',
                        value=json.dumps(result, indent=4, default=json_default),
                        is_card=True,
                    ),
                ],
            )
        )

    return result


def record_process_wrapper(self: Bot, method: Callable) -> Callable:
    @functools.wraps(method)
    def wrapper(*args, **kwargs) -> Any:
        # Dynamic seam: the wrapped bot's return type is only known per subclass.
        return _record_process_call(self, method, args, kwargs)

    return wrapper


def record_process_method(method: Callable) -> Callable:
    @functools.wraps(method)
    def wrapper(self: Bot, *args, **kwargs) -> Any:
        # Dynamic seam: the wrapped bot's return type is only known per subclass.
        return _record_process_call(
            self,
            lambda *call_args, **call_kwargs: method(self, *call_args, **call_kwargs),
            args,
            kwargs,
        )

    wrapper._wrapped = True  # type: ignore[attr-defined]
    return wrapper
