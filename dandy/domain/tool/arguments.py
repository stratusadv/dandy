"""Keep stored tool-call arguments valid JSON objects.

Strict chat-completions endpoints (litellm in front of hosted vLLM, for one)
validate the history they are sent: one assistant tool call whose
``function.arguments`` is not a valid JSON object turns the whole request into
a 400 that no retry can fix. The model produces exactly that when a stream
stops mid argument, and when it sends no arguments at all.

The tool loop is deliberately lenient about malformed arguments -- it reports the
mistake back as the call's tool result so the model can recover -- so the
leniency has to stop at the conversation boundary: the message that is stored and
replayed carries canonical JSON. An unparsable or non-object blob becomes an
empty object, so the call stays in the conversation next to the tool result
explaining it, while the request stays valid on the wire.
"""

import json
from typing import Any

EMPTY_ARGUMENTS = '{}'

# Phrasings providers use to reject a history whose tool-call arguments are not
# JSON; matched case-insensitively against the response body.
_TOOL_ARGUMENT_REJECTIONS = (
    'function.arguments must be valid json',
    'tool call function.arguments must be valid json',
)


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


def canonical_tool_calls(tool_calls: list[dict]) -> list[dict]:
    """A copy of the wire tool calls whose ``function.arguments`` are valid JSON."""
    canonical_calls = []

    for tool_call in tool_calls:
        raw_function = tool_call.get('function')
        raw_arguments = raw_function.get('arguments') if isinstance(raw_function, dict) else None
        canonical_arguments = canonical_tool_call_arguments(raw_arguments)

        if (
            isinstance(raw_function, dict)
            and 'arguments' in raw_function
            and raw_arguments is canonical_arguments
        ):
            canonical_calls.append(tool_call)
            continue

        call = dict(tool_call)
        function = dict(raw_function or {})
        function['arguments'] = canonical_arguments
        call['function'] = function
        canonical_calls.append(call)

    return canonical_calls


def is_tool_arguments_rejection(error_text: str) -> bool:
    """Whether a provider error is the malformed-tool-arguments 400."""
    text = error_text.lower()

    return any(rejection in text for rejection in _TOOL_ARGUMENT_REJECTIONS)
