import json
from collections.abc import Iterable

from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.shared.cancellation import check_cancelled

DONE_MARKER = '[DONE]'

_ENVELOPE_KEYS = ('id', 'model', 'created', 'usage')

# Cap accumulated streamed content/arguments so a runaway stream cannot OOM
# the process (32 MB of text is well beyond any real completion window).
MAX_STREAMED_CHARACTERS = 32 * 1024 * 1024
_MAX_SSE_LINE_LENGTH = 2 * 1024 * 1024
_MAX_IGNORED_SSE_LINES = 10_000
_MAX_STREAMED_CHOICES = 64
_MAX_STREAMED_TOOL_CALLS = 256


def assemble_streamed_completion_body(
    lines: Iterable[str | bytes], max_characters: int = MAX_STREAMED_CHARACTERS
) -> dict:
    """Rebuild the completion body a non-streamed request would have returned.

    The lines are the raw SSE frames of a streamed chat completion: content
    fragments are joined per choice and tool-call fragments are merged by index
    so `function.arguments` arrives as one complete JSON string. Only `content`
    deltas are read, so a reasoning model's chain of thought cannot leak into
    the answer the Intel layer parses.
    """
    envelope = {}
    choices = {}
    accumulated_characters = 0
    consecutive_ignored_lines = 0

    for line in lines:
        check_cancelled()

        if len(line) > _MAX_SSE_LINE_LENGTH:
            message = (
                f'The streamed LLM response line exceeded the maximum size of '
                f'{_MAX_SSE_LINE_LENGTH} bytes.'
            )
            raise HttpConnectorError(message)

        data = _sse_data(line)

        if data is None:
            consecutive_ignored_lines += 1
            if consecutive_ignored_lines > _MAX_IGNORED_SSE_LINES:
                message = 'The streamed LLM response sent too many empty or keep-alive frames.'
                raise HttpConnectorError(message)
            continue

        consecutive_ignored_lines = 0

        if data == DONE_MARKER:
            break

        chunk = _parse_chunk(data)

        _merge_envelope(envelope, chunk)
        accumulated_characters += _merge_choices(choices, chunk)

        if accumulated_characters > max_characters:
            message = (
                f'The streamed LLM response exceeded the maximum size of '
                f'{max_characters} characters.'
            )
            raise HttpConnectorError(message)

    if not choices:
        message = 'The streamed LLM response contained no completion choices.'
        raise HttpConnectorError(message)

    return {'choices': [_choice_to_body(choices[index]) for index in sorted(choices)], **envelope}


def _sse_data(line: str | bytes) -> str | None:
    """The payload of one SSE `data:` frame, or None for a line carrying none.

    Blank separators, keep-alive comments (`: ping`), and the other SSE fields
    (`event:`, `id:`) hold no payload, so they are skipped here.
    """
    try:
        text = line.decode('utf-8') if isinstance(line, bytes) else line
    except UnicodeDecodeError as error:
        message = 'The streamed LLM response contained invalid UTF-8 bytes.'
        raise HttpConnectorError(message) from error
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
        'content_parts': [],
        'tool_calls': {},
        'finish_reason': None,
    }


def _merge_choices(choices: dict[int, dict], chunk: dict) -> int:
    added = 0

    for streamed_choice in chunk.get('choices') or []:
        index = streamed_choice.get('index') or 0
        if index not in choices and len(choices) >= _MAX_STREAMED_CHOICES:
            message = f'The streamed LLM response exceeded {_MAX_STREAMED_CHOICES} choices.'
            raise HttpConnectorError(message)
        choice = choices.setdefault(index, _new_choice(index))
        finish_reason = streamed_choice.get('finish_reason')

        if finish_reason:
            choice['finish_reason'] = finish_reason

        added += _merge_delta(choice, streamed_choice.get('delta') or {})

    return added


def _merge_delta(choice: dict, delta: dict) -> int:
    added = 0

    if delta.get('role'):
        choice['role'] = delta['role']

    content = delta.get('content')
    if content:
        choice['content_parts'].append(content)
        added += len(content)

    for fragment in delta.get('tool_calls') or []:
        added += _merge_tool_call_fragment(choice, fragment)

    return added


def _merge_tool_call_fragment(choice: dict, fragment: dict) -> int:
    index = fragment.get('index') or 0
    if index not in choice['tool_calls'] and len(choice['tool_calls']) >= _MAX_STREAMED_TOOL_CALLS:
        message = f'The streamed LLM response exceeded {_MAX_STREAMED_TOOL_CALLS} tool calls.'
        raise HttpConnectorError(message)
    tool_call = choice['tool_calls'].setdefault(index, _new_tool_call())
    streamed_function = fragment.get('function') or {}

    if fragment.get('id'):
        tool_call['id'] = fragment['id']

    added = 0

    name_part = streamed_function.get('name')
    if name_part:
        tool_call['name_parts'].append(name_part)
        added += len(name_part)

    arguments_part = streamed_function.get('arguments')
    if arguments_part:
        tool_call['arguments_parts'].append(arguments_part)
        added += len(arguments_part)

    return added


def _new_tool_call() -> dict:
    return {'type': 'function', 'name_parts': [], 'arguments_parts': []}


def _tool_call_to_body(tool_call: dict) -> dict:
    body: dict = {
        'type': tool_call['type'],
        'function': {
            'name': ''.join(tool_call['name_parts']),
            'arguments': ''.join(tool_call['arguments_parts']),
        },
    }

    if 'id' in tool_call:
        body['id'] = tool_call['id']

    return body


def _choice_to_body(choice: dict) -> dict:
    message: dict = {'role': choice['role'], 'content': ''.join(choice['content_parts'])}
    tool_calls = choice['tool_calls']

    if tool_calls:
        message['tool_calls'] = [
            _tool_call_to_body(tool_calls[index]) for index in sorted(tool_calls)
        ]

    return {'index': choice['index'], 'message': message, 'finish_reason': choice['finish_reason']}
