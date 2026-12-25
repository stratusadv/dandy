from unittest import TestCase

from dandy.domain.tool.arguments import (
    UNKNOWN_TOOL_NAME,
    canonical_tool_call_arguments,
    canonical_tool_calls,
    is_tool_call_rejection,
)

LITELLM_REJECTION = (
    'HttpConnector request rejected: status code 400 with the following message '
    "'Bad Request' and body text \"{'message': 'litellm.BadRequestError: "
    'Assistant tool call function.arguments must be valid JSON.\'}"'
)

SGLANG_NAME_REJECTION = (
    'HttpConnector request rejected: status code 400 with the following message '
    '\'Bad Request\' and body text \'{"error": {"message": "litellm.BadRequestError: '
    "Hosted_vllmException - {'msg': 'Value error, tool_calls[0]: 'function.name' "
    "is required', 'type': 'value_error'}\"}}' "
    '(the endpoint rejected the request itself, so repeating it cannot help)'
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
    def make_call(
        self, arguments: object = '{"path": "a"}', name: object = 'read', call_id: object = 'call_1'
    ) -> dict:
        return {
            'id': call_id,
            'type': 'function',
            'function': {'name': name, 'arguments': arguments},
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

    def test_an_empty_name_gets_the_placeholder(self) -> None:
        for name in ('', '   ', None):
            canonical = canonical_tool_calls([self.make_call(name=name)])

            self.assertEqual(canonical[0]['function']['name'], UNKNOWN_TOOL_NAME)

    def test_a_padded_name_is_kept_verbatim(self) -> None:
        canonical = canonical_tool_calls([self.make_call(name=' read ')])

        self.assertEqual(canonical[0]['function']['name'], ' read ')

    def test_a_missing_id_is_synthesized(self) -> None:
        for call_id in (None, '', '  '):
            canonical = canonical_tool_calls([self.make_call(call_id=call_id)])

            self.assertIsInstance(canonical[0]['id'], str)
            self.assertTrue(canonical[0]['id'].strip())

    def test_synthesized_ids_are_unique_per_call(self) -> None:
        canonical = canonical_tool_calls(
            [self.make_call(call_id=None), self.make_call(name='write', call_id=None)]
        )

        self.assertNotEqual(canonical[0]['id'], canonical[1]['id'])

    def test_a_nameless_and_idless_call_becomes_wire_safe(self) -> None:
        canonical = canonical_tool_calls([self.make_call(name='', call_id=None)])

        self.assertEqual(canonical[0]['function']['name'], UNKNOWN_TOOL_NAME)
        self.assertTrue(canonical[0]['id'])
        self.assertEqual(canonical[0]['type'], 'function')
        self.assertEqual(canonical[0]['function']['arguments'], '{"path": "a"}')

    def test_a_call_without_type_gets_function(self) -> None:
        tool_call = {'id': 'call_1', 'function': {'name': 'read', 'arguments': '{}'}}

        canonical = canonical_tool_calls([tool_call])

        self.assertEqual(canonical[0]['type'], 'function')
        self.assertIsNot(canonical[0], tool_call)


class TestIsToolCallRejection(TestCase):
    def test_the_provider_arguments_rejection_is_recognized(self) -> None:
        self.assertTrue(is_tool_call_rejection(LITELLM_REJECTION))

    def test_the_provider_name_rejection_is_recognized(self) -> None:
        self.assertTrue(is_tool_call_rejection(SGLANG_NAME_REJECTION))

    def test_other_client_errors_are_not(self) -> None:
        self.assertFalse(is_tool_call_rejection('status code 400 context length exceeded'))
