import json

from pydantic import BaseModel, ValidationError

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.request.request import LlmRequestBody
from dandy.domain.tokens.estimate import get_estimated_token_count_for_string
from dandy.infrastructure.recorder.events import Event, EventAttribute, EventType
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.utils import pascal_to_title_case, pydantic_validation_error_to_str

_EVENT_OBJECT_NAME = 'LLM Service'
_SKIP_REQUEST_ATTRIBUTES: set[str] = {'stream', 'response_format', 'messages'}
# Avoid retaining megabytes of redundant full history inside every flight event.
_RECORDED_MESSAGE_CHARACTER_LIMIT = 4000
_RECORDED_TOOLS_CHARACTER_LIMIT = 2000


def recorder_add_llm_failure_event(error: Exception, event_id: str) -> None:
    if not Recorder.should_capture():
        return

    Recorder.add_event(
        Event(
            id=event_id,
            object_name=_EVENT_OBJECT_NAME,
            callable_name=pascal_to_title_case(error.__class__.__name__),
            type=EventType.FAILURE,
            attributes=[
                EventAttribute(
                    key='Error',
                    value=(
                        pydantic_validation_error_to_str(error)
                        if isinstance(error, ValidationError)
                        else str(error)
                    ),
                )
            ],
        )
    )


def recorder_add_llm_retry_event(
    description: str, event_id: str, remaining_attempts: int | None = None
) -> None:
    if not Recorder.should_capture():
        return

    Recorder.add_event(
        Event(
            id=event_id,
            object_name=_EVENT_OBJECT_NAME,
            callable_name='Retry',
            type=EventType.RETRY,
            attributes=[
                EventAttribute(
                    key='Reason',
                    value=f'{description}\nRemaining Attempts: {remaining_attempts}'
                    if remaining_attempts is not None
                    else description,
                )
            ],
        )
    )


def _clip_recorded_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f'{text[:limit]}... ({len(text) - limit} chars omitted)'


def recorder_add_llm_request_event(request_body: LlmRequestBody, event_id: str) -> None:
    if not Recorder.should_capture():
        return

    event_attributes = []

    metadata_dict = BaseModel.model_dump(
        request_body, exclude=_SKIP_REQUEST_ATTRIBUTES, exclude_none=True
    )

    for key, value in metadata_dict.items():
        if key == 'tools' and isinstance(value, list):
            tool_names = [
                (tool.get('function') or {}).get('name', '')
                for tool in value
                if isinstance(tool, dict)
            ]
            rendered = _clip_recorded_text(', '.join(tool_names), _RECORDED_TOOLS_CHARACTER_LIMIT)
        else:
            rendered = str(value)

        event_attributes.append(EventAttribute(key=key, value=rendered))

    llm_request_event = Event(
        id=event_id,
        object_name=_EVENT_OBJECT_NAME,
        callable_name='Request',
        type=EventType.REQUEST,
        token_usage=request_body.estimated_token_count,
        attributes=[
            *event_attributes,
            EventAttribute(
                key='JSON Schema',
                value=json.dumps(request_body.json_schema, indent=4)
                if request_body.response_format is not None
                else 'None',
                is_dropdown=True,
            ),
        ],
    )

    for message in request_body.messages:
        for message_content in message.content:
            llm_request_event.add_attribute(
                key=message.role,
                value=_clip_recorded_text(
                    str(message_content.text), _RECORDED_MESSAGE_CHARACTER_LIMIT
                ),
                is_card=True,
            )

    Recorder.add_event(llm_request_event)


def recorder_add_llm_response_event(message_content: str, event_id: str) -> None:
    if not Recorder.should_capture():
        return

    Recorder.add_event(
        Event(
            id=event_id,
            object_name=_EVENT_OBJECT_NAME,
            callable_name='Response',
            type=EventType.RESPONSE,
            token_usage=get_estimated_token_count_for_string(message_content),
            attributes=[EventAttribute(key='LLM Response', value=message_content, is_card=True)],
        )
    )


def recorder_add_llm_success_event(
    description: str, event_id: str, intel: BaseIntel | None = None
) -> None:
    if not Recorder.should_capture():
        return

    intel_json = None

    if intel:
        intel_json = intel.model_dump_json(indent=4)

    Recorder.add_event(
        Event(
            id=event_id,
            object_name=_EVENT_OBJECT_NAME,
            callable_name='Success',
            type=EventType.SUCCESS,
            attributes=[
                EventAttribute(key='Status', value=description),
                EventAttribute(
                    key=intel.__class__.__name__ if intel_json else 'Result',
                    value=intel_json or 'None',
                    is_card=True,
                ),
            ],
        )
    )
