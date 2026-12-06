"""Reading the completion: the first choice, tool calls, and text-vs-JSON validation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import ValidationError

from dandy.domain.intel.factory import IntelFactory
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.request.exceptions import LlmExternalError
from dandy.domain.tool.intel import ToolCallIntel, ToolCallsIntel
from dandy.infrastructure.llm.fenced_json import extract_single_code_fence_body

if TYPE_CHECKING:
    from dandy.domain.intel.typing import IntelType


def first_choice(json_data: dict | list | None) -> dict:
    """The first completion choice, or a clear error naming what came back.

    A gateway can answer 200 with a body that carries no choices or a choice
    without a message object (an error payload, an overloaded reply), which
    would otherwise surface as a bare ``KeyError`` or ``AttributeError`` with
    nothing to tell the user which response shape broke.
    """
    choices = json_data.get('choices') if isinstance(json_data, dict) else None

    if (
        not choices
        or not isinstance(choices[0], dict)
        or not isinstance(choices[0].get('message'), dict)
    ):
        message = f'The LLM response carried no completion choice. Received: {str(json_data)[:500]}'
        raise LlmExternalError(message)

    return choices[0]


def parse_tool_calls(
    raw_calls: list[dict], canonical_calls: list[dict], summary: str
) -> ToolCallsIntel:
    """The loop's view of the calls: canonical name and id, raw argument text.

    The name and id come from the canonical copy so the tool results the
    loop stores carry the same ids the history replays; the arguments stay
    raw so invalid-argument feedback tells the model what it actually sent.
    """
    tool_calls_intel = ToolCallsIntel(summary=summary.strip())

    for raw_call, canonical_call in zip(raw_calls, canonical_calls, strict=True):
        raw_function = raw_call.get('function') or {}
        tool_calls_intel.append(
            ToolCallIntel(
                id=canonical_call.get('id'),
                name=canonical_call['function']['name'],
                arguments=raw_function.get('arguments') or '',
            )
        )

    return tool_calls_intel


def validate_response_to_intel(json_str: str, intel: IntelType) -> IntelType | None:
    return IntelFactory.json_str_to_intel_object(json_str=json_str, intel=intel)


def should_fallback_to_default_text(response_str: str, intel: IntelType, error: ValueError) -> bool:
    if not response_str:
        return False

    if not isinstance(intel, DefaultIntel) and intel is not DefaultIntel:
        return False

    if isinstance(error, ValidationError):
        return {entry['type'] for entry in error.errors()} == {'json_invalid'}

    return True


def validate_fenced_json_response(
    response_str: str, intel: IntelType
) -> tuple[IntelType, str] | None:
    """Validate a JSON answer the model wrapped in a markdown code fence.

    Live models sometimes wrap the required JSON (with or without a short
    narration line before it) in a fenced block such as ```javascript```.
    That normally fails ``json_invalid`` and, for ``DefaultIntel``, the raw
    fenced text is stored -- so the CLI would show the raw block instead of
    the answer rendered as markdown. Validating the block body here avoids
    that. Returns the validated object with the fence body the history should
    store, or ``None`` when there is no single fenced JSON block or the body
    does not validate, so the caller falls through to the existing
    fallback/retry handling.
    """
    fenced_json = extract_single_code_fence_body(response_str)

    if fenced_json is None:
        return None

    try:
        intel_object = IntelFactory.json_str_to_intel_object(json_str=fenced_json, intel=intel)
    except ValueError:
        return None

    if intel_object is None:
        return None

    return intel_object, fenced_json
