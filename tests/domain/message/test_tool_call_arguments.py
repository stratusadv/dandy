from unittest import TestCase

from dandy.domain.message.message import MessageHistory


class TestCanonicalizeToolCalls(TestCase):
    def add_assistant_call(
        self, history: MessageHistory, arguments: object = '{"path": "a"}', name: object = 'read'
    ) -> None:
        history.add_message(
            role='assistant',
            tool_calls=[
                {
                    'id': 'call_1',
                    'type': 'function',
                    'function': {'name': name, 'arguments': arguments},
                }
            ],
        )

    def test_a_malformed_stored_call_is_repaired(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history, '{"path": "a')

        changed = history.canonicalize_tool_calls()

        self.assertEqual(changed, 1)
        self.assertEqual(history.messages[0].tool_calls[0]['function']['arguments'], '{}')

    def test_an_empty_stored_name_is_repaired(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history, name='')

        changed = history.canonicalize_tool_calls()

        self.assertEqual(changed, 1)
        self.assertEqual(history.messages[0].tool_calls[0]['function']['name'], 'unknown_tool')

    def test_a_valid_stored_call_is_left_alone(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history)

        self.assertEqual(history.canonicalize_tool_calls(), 0)

    def test_messages_without_tool_calls_are_skipped(self) -> None:
        history = MessageHistory()
        history.add_message(role='user', text='hello')

        self.assertEqual(history.canonicalize_tool_calls(), 0)

    def test_a_result_missing_its_id_claims_the_repaired_call_id(self) -> None:
        history = MessageHistory()
        history.add_message(
            role='assistant',
            tool_calls=[
                {'type': 'function', 'function': {'name': '', 'arguments': '{"path": "a"}'}}
            ],
        )
        history.add_message(role='tool', text='Tool "unknown_tool" does not exist.')

        changed = history.canonicalize_tool_calls()

        self.assertEqual(changed, 2)
        repaired_id = history.messages[0].tool_calls[0]['id']
        self.assertTrue(repaired_id)
        self.assertEqual(history.messages[1].tool_call_id, repaired_id)

    def test_results_already_carrying_their_id_are_left_alone(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history, '{"path": "a')
        history.add_message(role='tool', tool_call_id='call_1', text='done')

        history.canonicalize_tool_calls()

        self.assertEqual(history.messages[1].tool_call_id, 'call_1')

    def test_the_wire_shape_carries_the_repaired_arguments(self) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        self.add_assistant_call(history, '')

        history.canonicalize_tool_calls()
        body = [message.model_dump() for message in history.messages]

        self.assertEqual(body[1]['tool_calls'][0]['function']['arguments'], '{}')
