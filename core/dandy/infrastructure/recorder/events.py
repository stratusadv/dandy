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
    # Dynamic seam: an event attribute carries any value a recorder event builder
    # hands over (request bodies, responses, errors), rendered on demand.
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
            # verified-live: DEBUG is an opt-in tracing mode with no logging
            # hierarchy, so the event itself is the debug record.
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
        # Dynamic seam: the attribute value is whatever the event builder records,
        # serialized only when a renderer asks for it.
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
