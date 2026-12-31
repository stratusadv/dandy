import json
from unittest import TestCase, mock

from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.http.streaming import assemble_streamed_completion_body
from dandy.shared.exceptions import RunStoppedError


def content_chunk(text: str, index: int = 0) -> dict:
    return {'choices': [{'index': index, 'delta': {'content': text}}]}


def tool_chunk(
    tool_index: int, name: str = '', arguments: str = '', call_id: str | None = None
) -> dict:
    fragment = {'index': tool_index, 'function': {'name': name, 'arguments': arguments}}

    if call_id is not None:
        fragment['id'] = call_id
        fragment['type'] = 'function'

    return {'choices': [{'index': 0, 'delta': {'tool_calls': [fragment]}}]}


def sse(*chunks: dict) -> list[str]:
    lines = []

    for chunk in chunks:
        lines.extend([f'data: {json.dumps(chunk)}', ''])

    lines.append('data: [DONE]')

    return lines


class TestAssembleStreamedCompletionBody(TestCase):
    def test_content_fragments_rebuild_the_non_streamed_body(self) -> None:
        chunks = sse(
            {
                'id': 'chat-1',
                'model': 'stratus.turbo',
                'created': 1700000000,
                'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'Hel'}}],
            },
            content_chunk('lo '),
            {'choices': [{'index': 0, 'delta': {'content': 'world'}, 'finish_reason': 'stop'}]},
            {'choices': [], 'usage': {'prompt_tokens': 10, 'completion_tokens': 3}},
        )

        body = assemble_streamed_completion_body(chunks)

        self.assertEqual(
            body,
            {
                'choices': [
                    {
                        'index': 0,
                        'message': {'role': 'assistant', 'content': 'Hello world'},
                        'finish_reason': 'stop',
                    }
                ],
                'id': 'chat-1',
                'model': 'stratus.turbo',
                'created': 1700000000,
                'usage': {'prompt_tokens': 10, 'completion_tokens': 3},
            },
        )

    def test_one_tool_call_split_over_chunks_is_merged_by_index(self) -> None:
        chunks = sse(
            tool_chunk(0, name='run_command', call_id='call_a'),
            tool_chunk(0, arguments='{"command"'),
            tool_chunk(0, arguments=': "date"}'),
            {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]},
        )

        body = assemble_streamed_completion_body(chunks)
        message = body['choices'][0]['message']

        self.assertEqual(message['content'], '')
        self.assertEqual(body['choices'][0]['finish_reason'], 'tool_calls')
        self.assertEqual(
            message['tool_calls'],
            [
                {
                    'id': 'call_a',
                    'type': 'function',
                    'function': {'name': 'run_command', 'arguments': '{"command": "date"}'},
                }
            ],
        )
        self.assertEqual(
            json.loads(message['tool_calls'][0]['function']['arguments']), {'command': 'date'}
        )

    def test_two_tool_calls_whose_fragments_interleave_stay_separate(self) -> None:
        chunks = sse(
            tool_chunk(0, name='read_file', call_id='call_a'),
            tool_chunk(1, name='get_time', call_id='call_b'),
            tool_chunk(0, arguments='{"file_path"'),
            tool_chunk(1, arguments='{"timezone":'),
            tool_chunk(0, arguments=': "a.py"}'),
            tool_chunk(1, arguments=' "UTC"}'),
        )

        body = assemble_streamed_completion_body(chunks)
        tool_calls = body['choices'][0]['message']['tool_calls']

        self.assertEqual([call['id'] for call in tool_calls], ['call_a', 'call_b'])
        self.assertEqual(
            [json.loads(call['function']['arguments']) for call in tool_calls],
            [{'file_path': 'a.py'}, {'timezone': 'UTC'}],
        )

    def test_keep_alives_comments_and_lines_after_done_are_ignored(self) -> None:
        chunks = [
            ': ping',
            '',
            'event: message',
            'id: 42',
            'retry: 3000',
            *sse(content_chunk('Hello')),
            'data: ' + json.dumps(content_chunk(' ignored')),
        ]

        body = assemble_streamed_completion_body(chunks)

        self.assertEqual(body['choices'][0]['message']['content'], 'Hello')

    def test_byte_lines_are_decoded(self) -> None:
        chunks = [line.encode('utf-8') for line in sse(content_chunk('Hello'))]

        body = assemble_streamed_completion_body(chunks)

        self.assertEqual(body['choices'][0]['message']['content'], 'Hello')

    def test_reasoning_deltas_never_reach_content(self) -> None:
        chunks = sse(
            {'choices': [{'index': 0, 'delta': {'reasoning_content': 'thinking...'}}]},
            {'choices': [{'index': 0, 'delta': {'reasoning': 'more thinking'}}]},
            content_chunk('answer'),
        )

        body = assemble_streamed_completion_body(chunks)

        self.assertEqual(body['choices'][0]['message']['content'], 'answer')

    def test_an_error_payload_raises(self) -> None:
        chunks = sse({'error': {'message': 'model overloaded', 'type': 'server_error'}})

        with self.assertRaises(HttpConnectorError) as caught:
            assemble_streamed_completion_body(chunks)

        self.assertIn('model overloaded', str(caught.exception))

    def test_a_stream_with_no_chunks_raises(self) -> None:
        with self.assertRaises(HttpConnectorError):
            assemble_streamed_completion_body([])

        with self.assertRaises(HttpConnectorError):
            assemble_streamed_completion_body(['data: [DONE]', ''])

    def test_a_chunk_with_no_choices_raises(self) -> None:
        with self.assertRaises(HttpConnectorError):
            assemble_streamed_completion_body(sse({'choices': [], 'usage': {'total_tokens': 1}}))

    def test_a_malformed_chunk_raises(self) -> None:
        with self.assertRaises(HttpConnectorError):
            assemble_streamed_completion_body(['data: {"choices": [', 'data: [DONE]'])

    @mock.patch('dandy.shared.cancellation.stop_signal.is_set', side_effect=[False, True])
    def test_a_stop_between_chunks_ends_the_stream(self, _mock_is_set: mock.MagicMock) -> None:
        with self.assertRaises(RunStoppedError):
            assemble_streamed_completion_body(sse(content_chunk('a'), content_chunk('b')))

    def test_each_choice_keeps_its_own_content_and_finish_reason(self) -> None:
        chunks = sse(
            content_chunk('first', index=0),
            content_chunk('second', index=1),
            content_chunk(' answer', index=0),
            {'choices': [{'index': 1, 'delta': {}, 'finish_reason': 'length'}]},
            {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]},
        )

        choices = assemble_streamed_completion_body(chunks)['choices']

        self.assertEqual([choice['index'] for choice in choices], [0, 1])
        self.assertEqual(choices[0]['message']['content'], 'first answer')
        self.assertEqual(choices[0]['finish_reason'], 'stop')
        self.assertEqual(choices[1]['message']['content'], 'second')
        self.assertEqual(choices[1]['finish_reason'], 'length')

    def test_the_last_envelope_values_win(self) -> None:
        chunks = sse(
            {'id': 'first', 'model': 'old', 'choices': [{'index': 0, 'delta': {'content': 'a'}}]},
            {
                'id': 'last',
                'model': 'new',
                'created': 99,
                'usage': {'total_tokens': 7},
                'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}],
            },
        )

        body = assemble_streamed_completion_body(chunks)

        self.assertEqual(body['id'], 'last')
        self.assertEqual(body['model'], 'new')
        self.assertEqual(body['created'], 99)
        self.assertEqual(body['usage'], {'total_tokens': 7})

    def test_stream_exceeding_max_characters_raises(self) -> None:
        chunks = sse(content_chunk('a' * 60), content_chunk('b' * 60))

        with self.assertRaises(HttpConnectorError) as caught:
            assemble_streamed_completion_body(chunks, max_characters=100)

        self.assertIn('exceeded the maximum size', str(caught.exception))

    def test_long_healthy_stream_resets_ignored_line_counter_between_data_frames(self) -> None:
        from dandy.infrastructure.http.streaming import _MAX_IGNORED_SSE_LINES

        chunk_count = _MAX_IGNORED_SSE_LINES + 50
        chunk_line = f'data: {json.dumps(content_chunk("a"))}'

        def _long_stream():
            for _ in range(chunk_count):
                yield chunk_line
                yield ''
            yield 'data: [DONE]'
            yield ''

        body = assemble_streamed_completion_body(_long_stream())

        self.assertEqual(len(body['choices'][0]['message']['content']), chunk_count)

    def test_too_many_consecutive_ignored_lines_raises(self) -> None:
        from dandy.infrastructure.http.streaming import _MAX_IGNORED_SSE_LINES

        def _flood_stream():
            for _ in range(_MAX_IGNORED_SSE_LINES + 1):
                yield ': keep-alive'
            yield f'data: {json.dumps(content_chunk("late"))}'
            yield 'data: [DONE]'

        with self.assertRaises(HttpConnectorError) as caught:
            assemble_streamed_completion_body(_flood_stream())

        self.assertIn('empty or keep-alive frames', str(caught.exception))
