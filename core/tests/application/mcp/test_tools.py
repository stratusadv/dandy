import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dandy.application.mcp.tools import McpTool, call_intel_to_result, wire_parameters_schema
from dandy.domain.mcp.intel import McpCallIntel, McpContentIntel, McpToolIntel
from dandy.domain.request.exceptions import LlmUsageError
from dandy.domain.tool.tool import ToolResult
from tests.application.mcp.intelligence.bots import mcp_bot
from tests.application.mcp.intelligence.hub import ONE_PIXEL_PNG, FakeHub

ADD_TOOL = McpToolIntel(
    name='add',
    description='Add two numbers.',
    input_schema={
        'type': 'object',
        'properties': {
            'a': {'type': 'integer', 'description': 'the first number'},
            'b': {'type': 'integer', 'default': 0},
        },
        'required': ['a'],
    },
)


class McpTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)
        self.project_path = Path(self.temp_directory.name)
        patcher = mock.patch(
            'dandy.application.mcp.store.session.project_base_path', self.project_path
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def mcp_tool(self, tool: McpToolIntel | None = None) -> McpTool:
        service = mcp_bot(self, FakeHub()).llm.mcp

        return McpTool(service=service, server_name='docs', tool=tool or ADD_TOOL)


class TestMcpToolSchema(McpTestCase):
    def test_the_server_schema_is_the_wire_schema_verbatim(self) -> None:
        function = self.mcp_tool().to_function_dict()['function']

        self.assertEqual(function['name'], 'docs_add')
        self.assertEqual(function['description'], 'Add two numbers.')
        self.assertEqual(
            function['parameters']['properties']['a'],
            {'type': 'integer', 'description': 'the first number'},
        )
        self.assertEqual(function['parameters']['required'], ['a'])

    def test_a_schema_without_properties_becomes_a_no_argument_tool(self) -> None:
        function = self.mcp_tool(McpToolIntel(name='ping')).to_function_dict()['function']

        self.assertEqual(function['parameters'], {'type': 'object', 'properties': {}})

    def test_the_arguments_are_validated_against_the_server_schema(self) -> None:
        tool = self.mcp_tool()
        arguments = tool.get_parameters_intel_class().model_validate_json('{"a": "7"}')

        self.assertEqual(arguments.a, 7)

    def test_a_server_name_that_is_not_provider_safe_is_sanitized(self) -> None:
        service = mcp_bot(self, FakeHub()).llm.mcp
        tool = McpTool(
            service=service, server_name='context 7', tool=McpToolIntel(name='resolve.library/id')
        )

        self.assertEqual(tool.name, 'context_7_resolve_library_id')

    def test_a_user_tool_named_like_a_server_tool_is_refused(self) -> None:
        from dandy.domain.tool.tool import BaseTool

        bot = mcp_bot(self, FakeHub())

        class CollidingTool(BaseTool):
            name = 'docs_add'
            description = 'A user tool that squats a server tool name.'

            def handle(self, a: int = 0) -> int:
                return a

        bot.llm.mcp.activate('docs')

        with (
            mock.patch.object(bot.llm, 'prompt_to_intel') as request,
            self.assertRaises(LlmUsageError) as outcome,
        ):
            bot.llm.tools.prompt_to_intel(prompt='Hi.', tools=[CollidingTool()])

        self.assertIn('docs_add', str(outcome.exception))
        request.assert_not_called()


class TestMcpToolBeats(McpTestCase):
    def test_the_read_only_hint_decides_whether_the_beat_can_mutate_state(self) -> None:
        read_only = self.mcp_tool(McpToolIntel(name='read', read_only_hint=True))
        writer = self.mcp_tool(McpToolIntel(name='write'))

        self.assertFalse(read_only.can_mutate_state)
        self.assertTrue(writer.can_mutate_state)

    def test_the_destructive_hint_marks_the_beat_dangerous(self) -> None:
        tool = self.mcp_tool(McpToolIntel(name='destroy', destructive_hint=True))

        self.assertTrue(tool.is_dangerous)
        self.assertTrue(tool.can_affect_system)

    def test_the_beat_labels_the_server_and_names_the_call(self) -> None:
        tool = self.mcp_tool()

        self.assertEqual(tool.action_label, 'Calling docs')
        self.assertEqual(tool.action_output(a=20, b=22), 'a=20, b=22')
        self.assertEqual(tool.action_output(), '')


class TestCallIntelToResult(McpTestCase):
    def test_text_blocks_read_in_order(self) -> None:
        intel = McpCallIntel(
            blocks=[
                McpContentIntel(kind='text', text='first'),
                McpContentIntel(kind='text', text='second'),
            ]
        )

        self.assertEqual(call_intel_to_result(intel), 'first\nsecond')

    def test_structured_content_rides_along_as_json(self) -> None:
        intel = McpCallIntel(
            blocks=[McpContentIntel(kind='text', text='total 42')], structured_text='{"sum": 42}'
        )

        self.assertEqual(call_intel_to_result(intel), 'total 42\n{"sum": 42}')

    def test_a_server_reported_error_is_returned_as_the_error_text(self) -> None:
        intel = McpCallIntel(
            blocks=[McpContentIntel(kind='text', text='no such page')], is_error=True
        )

        self.assertIn('reported an error: no such page', call_intel_to_result(intel))

    def test_an_image_block_is_saved_and_returned_as_media(self) -> None:
        intel = McpCallIntel(
            blocks=[
                McpContentIntel(kind='text', text='a picture follows'),
                McpContentIntel(kind='image', base64_data=ONE_PIXEL_PNG, mime_type='image/png'),
            ]
        )

        result = call_intel_to_result(intel)

        self.assertIsInstance(result, ToolResult)
        self.assertEqual(len(result.image_file_paths), 1)
        self.assertEqual(result.image_file_paths[0].read_bytes()[:4], b'\x89PNG')
        self.assertTrue(str(result.image_file_paths[0]).startswith(str(self.project_path)))

    def test_a_binary_block_is_saved_and_named_without_being_media(self) -> None:
        intel = McpCallIntel(
            blocks=[
                McpContentIntel(
                    kind='blob',
                    base64_data=base64.b64encode(b'raw payload').decode(),
                    mime_type='application/octet-stream',
                )
            ]
        )

        result = call_intel_to_result(intel)

        self.assertIsInstance(result, str)
        self.assertIn('saved to', result)
        self.assertEqual(
            [path.suffix for path in Path(self.project_path, '.dandy/mcp/resources').iterdir()],
            ['.bin'],
        )

    def test_unreadable_base64_is_reported_not_raised(self) -> None:
        intel = McpCallIntel(
            blocks=[McpContentIntel(kind='image', base64_data='!!!', mime_type='image/png')]
        )

        self.assertIn('could not be read', call_intel_to_result(intel))

    def test_an_empty_result_says_the_server_returned_nothing(self) -> None:
        self.assertIn('no content', call_intel_to_result(McpCallIntel()))


class TestWireParametersSchema(unittest.TestCase):
    def test_a_declared_object_schema_travels_as_written(self) -> None:
        schema = {
            'type': 'object',
            'properties': {'a': {'type': 'string'}},
            'required': ['a'],
            'additionalProperties': False,
        }

        self.assertEqual(wire_parameters_schema(schema), schema)

    def test_a_schema_missing_its_type_and_properties_becomes_the_empty_shape(self) -> None:
        self.assertEqual(wire_parameters_schema({}), {'type': 'object', 'properties': {}})
        self.assertEqual(
            wire_parameters_schema({'properties': 'nonsense'}), {'type': 'object', 'properties': {}}
        )


if __name__ == '__main__':
    unittest.main()
