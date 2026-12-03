from unittest import TestCase

from dandy.domain.tool.arguments import (
    canonical_tool_call_arguments,
    canonical_tool_calls,
    is_tool_arguments_rejection,
)

LITELLM_REJECTION = (
    'HttpConnector request rejected: status code 400 with the following message '
    "'Bad Request' and body text \"{'message': 'litellm.BadRequestError: "
    'Assistant tool call function.arguments must be valid JSON.\'}"'
)


class TestCanonicalToolCallArguments(TestCase):
    def test_valid_json_is_returned_untouched(self) -> None:
        arguments = '{ "file_path" : "src/a.py" }'

        self.assertEqual(canonical_tool_call_arguments(arguments), arguments)

    def test_truncated_json_becomes_an_empty_object(self) -> None:
        self.assertEqual(canonical_tool_call_arguments('{"file_path": "src/a'), '{}')

    def test_missing_arguments_become_an_empty_object(self) -> None:
        for arguments in (None, '', '   '):
            self.assertEqual(canonical_tool_call_arguments(arguments), '{}')

    def test_a_parsed_mapping_is_dumped_directly(self) -> None:
        self.assertEqual(canonical_tool_call_arguments({'a': 1}), '{"a":1}')

    def test_a_non_object_json_value_becomes_an_empty_object(self) -> None:
        for arguments in ('[1, 2]', 'null', '123', '"text"', [1, 2]):
            self.assertEqual(canonical_tool_call_arguments(arguments), '{}')


class TestCanonicalToolCalls(TestCase):
    def make_call(self, arguments: object) -> dict:
        return {
            'id': 'call_1',
            'type': 'function',
            'function': {'name': 'read', 'arguments': arguments},
        }

    def test_valid_arguments_are_carried_over_without_copying(self) -> None:
        tool_call = self.make_call('{"path": "a"}')
        canonical = canonical_tool_calls([tool_call])

        self.assertEqual(canonical[0]['function']['arguments'], '{"path": "a"}')
        self.assertIs(canonical[0], tool_call)

    def test_malformed_arguments_are_replaced(self) -> None:
        canonical = canonical_tool_calls([self.make_call('{"path": "a')])

        self.assertEqual(canonical[0]['function']['arguments'], '{}')
        self.assertEqual(canonical[0]['function']['name'], 'read')
        self.assertEqual(canonical[0]['id'], 'call_1')

    def test_the_input_calls_are_not_mutated(self) -> None:
        tool_call = self.make_call('{"path": "a')

        canonical_tool_calls([tool_call])

        self.assertEqual(tool_call['function']['arguments'], '{"path": "a')


class TestIsToolArgumentsRejection(TestCase):
    def test_the_provider_rejection_is_recognized(self) -> None:
        self.assertTrue(is_tool_arguments_rejection(LITELLM_REJECTION))

    def test_other_client_errors_are_not(self) -> None:
        self.assertFalse(is_tool_arguments_rejection('status code 400 context length exceeded'))
