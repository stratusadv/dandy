import json
from copy import deepcopy
from typing import Callable

from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.http.intel import HttpResponseIntel


def tool_call_response(
    tool_name: str, arguments: str, tool_call_id: str = 'call_1'
) -> HttpResponseIntel:
    return tool_calls_response([(tool_name, arguments, tool_call_id)])


def tool_calls_response(calls: list[tuple[str, str, str]]) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {
                                'id': call_id,
                                'type': 'function',
                                'function': {'name': name, 'arguments': arguments},
                            }
                            for name, arguments, call_id in calls
                        ],
                    }
                }
            ]
        },
    )


def content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


def make_fake_request_to_response(
    responses: list[HttpResponseIntel],
) -> tuple[list[dict], Callable[..., HttpResponseIntel]]:
    """Record a deep copy of each request body as the connector mutates one shared."""
    recorded: list[dict] = []
    queue = list(responses)

    def fake_request_to_response(request_intel: LlmRequestBody) -> HttpResponseIntel:
        recorded.append(deepcopy(request_intel.json_data))
        return queue.pop(0)

    return recorded, fake_request_to_response


def wire_json(value: object) -> str:
    """The value rendered exactly as it would sit in the request body's JSON."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def tool_names(body: dict) -> list[str]:
    return [tool['function']['name'] for tool in body.get('tools') or []]


def _assert_tools_prefix(prev: dict, curr: dict, *, index: int, allow_tool_growth: bool) -> None:
    prev_tools = prev.get('tools') or []
    curr_tools = curr.get('tools') or []
    if not allow_tool_growth:
        if wire_json(curr_tools) != wire_json(prev_tools):
            raise AssertionError(
                f'Request {index} changed the tool array: '
                f'prev={tool_names(prev)}, curr={tool_names(curr)}.'
            )
        return

    if len(curr_tools) < len(prev_tools):
        raise AssertionError(
            f'Request {index} shrank tools from {tool_names(prev)} to {tool_names(curr)}.'
        )
    if wire_json(curr_tools[: len(prev_tools)]) != wire_json(prev_tools):
        raise AssertionError(
            f'Request {index} mutated or reordered earlier tools: '
            f'prev={tool_names(prev)}, curr={tool_names(curr)}.'
        )


def _assert_messages_prefix(
    prev: dict, curr: dict, *, index: int, allow_system_change: bool
) -> None:
    prev_messages = prev.get('messages') or []
    curr_messages = curr.get('messages') or []
    if len(curr_messages) <= len(prev_messages):
        raise AssertionError(
            f'Request {index} did not append messages '
            f'(prev={len(prev_messages)}, curr={len(curr_messages)}).'
        )

    start_idx = 1 if allow_system_change else 0
    if not allow_system_change and wire_json(curr_messages[0]) != wire_json(prev_messages[0]):
        raise AssertionError(
            f'Request {index} mutated messages[0] (system prompt), '
            'invalidating the entire conversation KV cache.'
        )

    for msg_idx in range(start_idx, len(prev_messages)):
        if wire_json(curr_messages[msg_idx]) != wire_json(prev_messages[msg_idx]):
            raise AssertionError(
                f'Request {index} mutated earlier message[{msg_idx}] '
                f'(role={prev_messages[msg_idx].get("role")!r}), '
                'invalidating the KV cache from that message onward.'
            )


def assert_kv_cache_integrity(
    recorded: list[dict],
    *,
    require_cache_key: bool = False,
    allow_tool_growth: bool = True,
    allow_system_change_at: set[int] | None = None,
) -> None:
    """Assert wire-level KV-cache prefix invariants across a sequence of LLM requests.

    Providers reuse cached KV state only for a byte-identical prefix rendered in
    order: tools -> system message -> prior messages, routed by prompt_cache_key.
    """
    if len(recorded) < 2:
        raise AssertionError(f'Expected at least 2 recorded requests, got {len(recorded)}.')

    allowed_system_changes = allow_system_change_at or set()
    first_key = recorded[0].get('prompt_cache_key')
    if require_cache_key and (not isinstance(first_key, str) or not first_key.strip()):
        raise AssertionError(
            f'Request 0 is missing a non-empty prompt_cache_key (got {first_key!r}).'
        )

    for index in range(1, len(recorded)):
        prev = recorded[index - 1]
        curr = recorded[index]

        if curr.get('model') != prev.get('model'):
            raise AssertionError(
                f'Request {index} changed model from '
                f'{prev.get("model")!r} to {curr.get("model")!r}.'
            )
        if curr.get('prompt_cache_key') != first_key:
            raise AssertionError(
                f'Request {index} changed prompt_cache_key from {first_key!r} '
                f'to {curr.get("prompt_cache_key")!r}.'
            )

        _assert_tools_prefix(prev, curr, index=index, allow_tool_growth=allow_tool_growth)
        _assert_messages_prefix(
            prev, curr, index=index, allow_system_change=index in allowed_system_changes
        )
