import json
from collections.abc import Iterable

from dandy.shared.cancellation import stop_signal
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.infrastructure.http.exceptions import HttpConnectorError

DONE_MARKER = '[DONE]'

_ENVELOPE_KEYS = ('id', 'model', 'created', 'usage')


def assemble_streamed_completion_body(lines: Iterable[str | bytes]) -> dict:
    """Rebuild the completion body a non-streamed request would have returned.

    The lines are the raw SSE frames of a streamed chat completion: content
    fragments are joined per choice and tool-call fragments are merged by index
    so `function.arguments` arrives as one complete JSON string. Only `content`
    deltas are read, so a reasoning model's chain of thought cannot leak into
    the answer the Intel layer parses.
    """
    envelope = {}
    choices = {}

    for line in lines:
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        data = _sse_data(line)

        if data is None:
            continue

        if data == DONE_MARKER:
            break

        chunk = _parse_chunk(data)

        _merge_envelope(envelope, chunk)
        _merge_choices(choices, chunk)

    if not choices:
        message = 'The streamed LLM response contained no completion choices.'
        raise HttpConnectorError(message)

    return {'choices': [_choice_to_body(choices[index]) for index in sorted(choices)], **envelope}


def _sse_data(line: str | bytes) -> str | None:
    """The payload of one SSE `data:` frame, or None for a line carrying none.

    Blank separators, keep-alive comments (`: ping`), and the other SSE fields
    (`event:`, `id:`) hold no payload, so they are skipped here.
    """
    text = line.decode('utf-8') if isinstance(line, bytes) else line
    text = text.strip()

    if not text.startswith('data:'):
        return None

    return text.removeprefix('data:').strip()


def _parse_chunk(data: str) -> dict:
    try:
        chunk = json.loads(data)
    except ValueError as error:
        message = f'The streamed LLM response sent a malformed chunk: {data[:200]}'
        raise HttpConnectorError(message) from error

    if not isinstance(chunk, dict):
        message = f'The streamed LLM response sent an unexpected chunk: {data[:200]}'
        raise HttpConnectorError(message)

    if chunk.get('error'):
        message = f'The streamed LLM response failed: {chunk["error"]}'
        raise HttpConnectorError(message)

    return chunk


def _merge_envelope(envelope: dict, chunk: dict) -> None:
    for key in _ENVELOPE_KEYS:
        value = chunk.get(key)

        if value is not None:
            envelope[key] = value


def _new_choice(index: int) -> dict:
    return {
        'index': index,
        'role': 'assistant',
        'content': '',
        'tool_calls': {},
        'finish_reason': None,
    }


def _merge_choices(choices: dict[int, dict], chunk: dict) -> None:
    for streamed_choice in chunk.get('choices') or []:
        index = streamed_choice.get('index') or 0
        choice = choices.setdefault(index, _new_choice(index))
        finish_reason = streamed_choice.get('finish_reason')

        if finish_reason:
            choice['finish_reason'] = finish_reason

        _merge_delta(choice, streamed_choice.get('delta') or {})


def _merge_delta(choice: dict, delta: dict) -> None:
    if delta.get('role'):
        choice['role'] = delta['role']

    if delta.get('content'):
        choice['content'] += delta['content']

    for fragment in delta.get('tool_calls') or []:
        _merge_tool_call_fragment(choice, fragment)


def _merge_tool_call_fragment(choice: dict, fragment: dict) -> None:
    index = fragment.get('index') or 0
    tool_call = choice['tool_calls'].setdefault(index, _new_tool_call())
    function = tool_call['function']
    streamed_function = fragment.get('function') or {}

    if fragment.get('id'):
        tool_call['id'] = fragment['id']

    function['name'] += streamed_function.get('name') or ''
    function['arguments'] += streamed_function.get('arguments') or ''


def _new_tool_call() -> dict:
    return {'type': 'function', 'function': {'name': '', 'arguments': ''}}


def _choice_to_body(choice: dict) -> dict:
    message = {'role': choice['role'], 'content': choice['content']}
    tool_calls = choice['tool_calls']

    if tool_calls:
        message['tool_calls'] = [tool_calls[index] for index in sorted(tool_calls)]

    return {'index': choice['index'], 'message': message, 'finish_reason': choice['finish_reason']}
