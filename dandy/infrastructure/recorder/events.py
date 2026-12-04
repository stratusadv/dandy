import logging
from enum import StrEnum
from time import perf_counter
from typing import Any, Self

from pydantic import BaseModel, Field

from dandy.shared.settings import settings


class EventType(StrEnum):
    RUN = 'run'
    RETRY = 'retry'
    REQUEST = 'request'
    RESPONSE = 'response'
    RESULT = 'result'
    SUCCESS = 'success'
    WARNING = 'warning'
    FAILURE = 'failure'
    OTHER = 'other'


class EventAttribute(BaseModel):
    key: str
    value: Any
    is_dropdown: bool = False
    is_card: bool = False
    is_base64_image: bool = False


class Event(BaseModel):
    id: str
    object_name: str
    callable_name: str
    type: EventType
    attributes: list[EventAttribute] = Field(default_factory=list)
    start_time: float = Field(default_factory=perf_counter)
    token_usage: int = 0
    run_time_seconds: float = 0.0
    complete_run_time_seconds: float = 0.0

    def model_post_init(self, __context: Any, /) -> None:
        if settings.DEBUG:
            # DEBUG is an opt-in tracing mode with no logging hierarchy.
            logging.debug(str(self))  # noqa: LOG015

    def calculate_run_time(self, pre_event: Self) -> None:
        self.run_time_seconds = self.start_time - pre_event.start_time
        self.complete_run_time_seconds = pre_event.complete_run_time_seconds + self.run_time_seconds

    def add_attribute(
        self,
        key: str,
        value: Any,
        is_dropdown: bool = False,
        is_card: bool = False,
        is_base64_image: bool = False,
    ) -> Self:
        self.attributes.append(
            EventAttribute(
                key=key,
                value=value,
                is_dropdown=is_dropdown,
                is_card=is_card,
                is_base64_image=is_base64_image,
            )
        )

        return self


# A recording is an unbounded list by nature, so a long-lived process holding a
# running recording would grow one event at a time for its whole lifetime. The
# store keeps the newest events only; run times stay exact because they are
# computed against the previously stored event, and the renderer's totals then
# cover the retained window.
EVENT_STORE_LIMIT = 5_000


class EventStore(BaseModel):
    events: list[Event] = Field(default_factory=list)
    event_limit: int = EVENT_STORE_LIMIT

    def add_event(self, event: Event) -> Event:
        if not self.events:
            event.run_time_seconds = 0.0
            event.complete_run_time_seconds = 0.0
        else:
            event.calculate_run_time(self.events[-1])

        self.events.append(event)

        while self.event_limit > 0 and len(self.events) > self.event_limit:
            self.events.pop(0)

        return event

    def _calculate_event_run_times(self) -> None:
        if len(self.events) > 0:
            self.events[0].run_time_seconds = 0.0
            self.events[0].complete_run_time_seconds = 0.0
            for i in range(1, len(self.events)):
                self.events[i].calculate_run_time(self.events[i - 1])

    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def events_total_run_time(self) -> float:
        return sum(event.run_time_seconds for event in self.events)

    @property
    def events_total_token_usage(self) -> int:
        return sum(event.token_usage for event in self.events)
