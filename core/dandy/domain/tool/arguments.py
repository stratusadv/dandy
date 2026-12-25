"""Keep stored tool calls valid on the wire.

Strict chat-completions endpoints (litellm in front of hosted vLLM/sglang, for
one) validate the history they are sent: one assistant tool call whose
``function.arguments`` is not a valid JSON object, or whose ``function.name``
is empty (a stream that never carried the name fragment, or a provider that
sent none), turns the whole request into a 400 that no retry can fix.

The tool loop is deliberately lenient about malformed calls -- it reports the
mistake back as the call's tool result so the model can recover -- so the
leniency has to stop at the conversation boundary: the messages that are
stored and replayed carry canonical calls. An unparsable or non-object
argument blob becomes an empty object, a missing or blank name becomes the
placeholder below (so the loop's "tool does not exist" feedback survives the
next request), and a missing call id is synthesized so the paired ``tool``
results can carry the same id.
"""

import json
import uuid
from typing import Any

EMPTY_ARGUMENTS = '{}'
UNKNOWN_TOOL_NAME = 'unknown_tool'

# Phrasings providers use to reject a stored tool call; matched
# case-insensitively against the response body.
_TOOL_CALL_REJECTIONS = (
    'function.arguments must be valid json',
    'tool call function.arguments must be valid json',
    "'function.name' is required",
    'function.name is required',
)


def generate_tool_call_id() -> str:
    """A provider-shaped id for a tool call the endpoint sent without one."""
    return f'call_{uuid.uuid4().hex}'


def canonical_tool_call_arguments(arguments: Any) -> str:
    """The argument blob as a valid JSON object, changed as little as possible.

    Text that already parses to a JSON object is returned untouched (a provider
    only needs valid JSON, not a particular spacing). Anything unparsable,
    non-object, or missing becomes an empty object, which is what the endpoint
    requires and what the paired tool result already explains.
    """
    if arguments is None or (isinstance(arguments, str) and not arguments.strip()):
        return EMPTY_ARGUMENTS

    if not isinstance(arguments, str):
        if not isinstance(arguments, dict):
            return EMPTY_ARGUMENTS

        return json.dumps(arguments, separators=(',', ':'))

    try:
        parsed = json.loads(arguments)
    except ValueError:
        return EMPTY_ARGUMENTS

    if not isinstance(parsed, dict):
        return EMPTY_ARGUMENTS

    return arguments


def _is_present_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def canonical_tool_calls(tool_calls: list[dict]) -> list[dict]:
    """A copy of the wire tool calls that is safe to store and replay.

    Name, id, and argument text are repaired as described in the module
    docstring. A call that needs no repair is carried over as the very same
    object, so callers can count repairs by identity.
    """
    canonical_calls = []

    for tool_call in tool_calls:
        raw_function = tool_call.get('function')
        function = raw_function if isinstance(raw_function, dict) else {}
        raw_name = function.get('name')
        raw_arguments = function.get('arguments')
        canonical_arguments = canonical_tool_call_arguments(raw_arguments)
        call_id = tool_call.get('id')

        if (
            tool_call.get('type')
            and _is_present_text(raw_name)
            and _is_present_text(call_id)
            and raw_arguments is canonical_arguments
        ):
            canonical_calls.append(tool_call)
            continue

        call = dict(tool_call)
        canonical_function = dict(function)
        canonical_function['name'] = raw_name if _is_present_text(raw_name) else UNKNOWN_TOOL_NAME
        canonical_function['arguments'] = canonical_arguments
        call['function'] = canonical_function

        if not tool_call.get('type'):
            call['type'] = 'function'

        if not _is_present_text(call_id):
            call['id'] = generate_tool_call_id()

        canonical_calls.append(call)

    return canonical_calls


def is_tool_call_rejection(error_text: str) -> bool:
    """Whether a provider error is the stored-tool-call 400."""
    text = error_text.lower()

    return any(rejection in text for rejection in _TOOL_CALL_REJECTIONS)
