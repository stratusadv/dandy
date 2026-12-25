from __future__ import annotations

from dataclasses import dataclass

from dandy.domain.tokens.estimate import get_estimated_token_count_for_string
from dandy.infrastructure.recorder.events import Event, EventType
from dandy.infrastructure.recorder.llm_events import _EVENT_OBJECT_NAME as _LLM_OBJECT_NAME
from dandy.infrastructure.recorder.tool_events import _EVENT_OBJECT_NAME as _TOOL_OBJECT_NAME

_TOOL_CALL_NAME = 'Tool Call'
_TOOL_TOKEN_ATTRIBUTE_KEYS = frozenset({'Name', 'Arguments'})


@dataclass(frozen=True)
class EventUsage:
    """Incremental LLM turn and token usage contributed by a single Recorder event."""

    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def is_empty(self) -> bool:
        return self.turns == 0 and self.input_tokens == 0 and self.output_tokens == 0


def _estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    try:
        return max(0, int(get_estimated_token_count_for_string(text)))
    except (ValueError, TypeError):
        return max(1, (len(text) + 3) // 4)


def _tool_call_tokens(event: Event) -> int:
    if (
        isinstance(event.token_usage, int)
        and not isinstance(event.token_usage, bool)
        and event.token_usage > 0
    ):
        return event.token_usage
    total = 0
    for attribute in event.attributes:
        if attribute.key in _TOOL_TOKEN_ATTRIBUTE_KEYS and attribute.value:
            total += _estimate_text_tokens(str(attribute.value))
    return total


def _extract_duck_event_usage(event: object) -> EventUsage:
    object_name = str(getattr(event, 'object_name', '') or '')
    raw_type = getattr(event, 'type', '')
    event_type = str(getattr(raw_type, 'value', raw_type)).lower()
    raw_tokens = getattr(event, 'token_usage', 0)
    event_tokens = (
        max(0, raw_tokens)
        if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool)
        else 0
    )
    if object_name == _LLM_OBJECT_NAME:
        if event_type == EventType.REQUEST.value:
            return EventUsage(input_tokens=event_tokens)
        if event_type == EventType.RESPONSE.value:
            return EventUsage(turns=1, output_tokens=event_tokens)
    elif (
        object_name == _TOOL_OBJECT_NAME
        and event_type == EventType.RESPONSE.value
        and str(getattr(event, 'callable_name', '') or '') == _TOOL_CALL_NAME
    ):
        if event_tokens > 0:
            return EventUsage(output_tokens=event_tokens)
        attributes = getattr(event, 'attributes', ()) or ()
        total = sum(
            _estimate_text_tokens(str(getattr(attribute, 'value', '')))
            for attribute in attributes
            if str(getattr(attribute, 'key', '') or '') in _TOOL_TOKEN_ATTRIBUTE_KEYS
            and getattr(attribute, 'value', '')
        )
        return EventUsage(output_tokens=total)
    return EventUsage()


def extract_event_usage(event: object) -> EventUsage:
    """Extract typed turn and token counts from a ``Recorder`` ``Event``."""
    if not isinstance(event, Event):
        return _extract_duck_event_usage(event)

    event_tokens = max(0, event.token_usage) if isinstance(event.token_usage, int) else 0
    if event.object_name == _LLM_OBJECT_NAME:
        if event.type is EventType.REQUEST:
            return EventUsage(input_tokens=event_tokens)
        if event.type is EventType.RESPONSE:
            return EventUsage(turns=1, output_tokens=event_tokens)
    elif (
        event.object_name == _TOOL_OBJECT_NAME
        and event.type is EventType.RESPONSE
        and event.callable_name == _TOOL_CALL_NAME
    ):
        return EventUsage(output_tokens=_tool_call_tokens(event))
    return EventUsage()
