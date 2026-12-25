from unittest import TestCase
from unittest.mock import patch

from pydantic import BaseModel

from dandy.domain.message.compaction import compact_message_history
from dandy.domain.message.message import Message
from dandy.domain.message.content import MessageContent
from dandy.domain.message.history import MessageHistory


class TestMessageTokenCountCache(TestCase):
    def test_repeated_access_reuses_cached_count(self) -> None:
        message = Message(role='user')
        message.add_content_from_text('hello world ' * 100)

        first_count = message.estimated_token_count

        with patch(
            'dandy.domain.message.message.get_estimated_token_count_for_string',
            side_effect=AssertionError('token count recomputed on a cache hit'),
        ):
            self.assertEqual(message.estimated_token_count, first_count)

    def test_direct_content_append_invalidates(self) -> None:
        message = Message(role='user')
        message.add_content_from_text('hello')
        before_count = message.estimated_token_count

        message.content.append(MessageContent(type='text', text='more text here'))

        self.assertGreater(message.estimated_token_count, before_count)

    def test_content_reassignment_invalidates(self) -> None:
        message = Message(role='system')
        message.add_content_from_text('original system prompt')
        before_count = message.estimated_token_count

        message.content = [
            MessageContent(type='text', text='a much longer replacement system prompt text')
        ]

        self.assertNotEqual(message.estimated_token_count, before_count)

    def test_in_place_text_edit_invalidates(self) -> None:
        message = Message(role='assistant')
        message.add_content_from_text('hello world')
        before_count = message.estimated_token_count

        message.content[0].text = 'goodbye world, a different length'

        self.assertNotEqual(message.estimated_token_count, before_count)

    def test_tool_calls_assignment_invalidates(self) -> None:
        message = Message(role='assistant')
        before_count = message.estimated_token_count

        message.tool_calls = [
            {
                'id': 'call_1',
                'type': 'function',
                'function': {'name': 'read_file', 'arguments': '{"path": "a.py"}'},
            }
        ]

        self.assertGreater(message.estimated_token_count, before_count)

    def test_cache_is_excluded_from_wire_dump(self) -> None:
        message = Message(role='user')
        message.add_content_from_text('hello')
        self.assertGreater(message.estimated_token_count, 0)

        self.assertNotIn('_token_count_cache', message.model_dump())

    def test_tool_message_model_dump_skips_pydantic_content_dump(self) -> None:
        message = Message(role='tool', tool_call_id='call_1')
        message.add_content_from_text('tool result body')

        seen_excludes = []
        original_dump = BaseModel.model_dump

        def _spy_dump(self_model, *args, **kwargs):
            if self_model is message:
                seen_excludes.append(kwargs.get('exclude'))
            return original_dump(self_model, *args, **kwargs)

        with patch.object(BaseModel, 'model_dump', _spy_dump):
            dumped = message.model_dump()

        self.assertEqual(dumped['content'], 'tool result body')
        self.assertEqual(len(seen_excludes), 1)
        self.assertIn('content', seen_excludes[0])

    def test_history_total_tracks_appends_and_deletes(self) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        history.add_message(role='user', text='hello')
        before_count = history.estimated_token_count

        history.add_message(role='assistant', text='a new reply with some length')
        self.assertGreater(history.estimated_token_count, before_count)

        del history.messages[-1]
        self.assertEqual(history.estimated_token_count, before_count)

    def test_compact_message_history_handles_many_rounds_in_linear_time(self) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        history.add_message(role='user', text='initial goal')

        for index in range(300):
            call_id = f'call_{index}'
            history.add_message(
                role='assistant',
                tool_calls=[
                    {
                        'id': call_id,
                        'type': 'function',
                        'function': {'name': 'read_file', 'arguments': f'{{"n": {index}}}'},
                    }
                ],
            )
            history.add_message(role='tool', tool_call_id=call_id, text=f'payload {index} ' * 20)

        history.add_message(role='assistant', text='final answer')

        compact_message_history(history, max_context_tokens=3000)

        self.assertLessEqual(history.estimated_token_count, 3000)
        self.assertEqual(history.messages[0].role, 'system')
        self.assertEqual(history.messages[1].text_content, 'initial goal')
        self.assertEqual(history.messages[-1].text_content, 'final answer')
