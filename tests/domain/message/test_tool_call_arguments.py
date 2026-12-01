from unittest import TestCase

from dandy.domain.message.message import MessageHistory


class TestCanonicalizeToolCallArguments(TestCase):
    def add_assistant_call(self, history: MessageHistory, arguments: object) -> None:
        history.add_message(
            role='assistant',
            tool_calls=[
                {
                    'id': 'call_1',
                    'type': 'function',
                    'function': {'name': 'read', 'arguments': arguments},
                }
            ],
        )

    def test_a_malformed_stored_call_is_repaired(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history, '{"path": "a')

        changed = history.canonicalize_tool_call_arguments()

        self.assertEqual(changed, 1)
        self.assertEqual(history.messages[0].tool_calls[0]['function']['arguments'], '{}')

    def test_a_valid_stored_call_is_left_alone(self) -> None:
        history = MessageHistory()
        self.add_assistant_call(history, '{"path": "a"}')

        self.assertEqual(history.canonicalize_tool_call_arguments(), 0)

    def test_messages_without_tool_calls_are_skipped(self) -> None:
        history = MessageHistory()
        history.add_message(role='user', text='hello')

        self.assertEqual(history.canonicalize_tool_call_arguments(), 0)

    def test_the_wire_shape_carries_the_repaired_arguments(self) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        self.add_assistant_call(history, '')

        history.canonicalize_tool_call_arguments()
        body = [message.model_dump() for message in history.messages]

        self.assertEqual(body[1]['tool_calls'][0]['function']['arguments'], '{}')
