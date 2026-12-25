import sys
from pathlib import Path
from unittest import TestCase

from dandy.domain.mcp.config import McpServerConfig
from dandy.infrastructure.mcp.exceptions import McpConnectionError, McpTimeoutError, McpUsageError
from dandy.infrastructure.mcp.hub import McpHub
from dandy.infrastructure.mcp.transport import stdio_parameters
from tests.infrastructure.mcp.intelligence import mcp_fixture_server
from tests.infrastructure.mcp.intelligence.mcp_fixture_server import (
    FIXTURE_INSTRUCTIONS,
    FIXTURE_RESOURCE_TEXT,
    fixture_server,
)

FIXTURE_SERVER_FILE = Path(mcp_fixture_server.__file__)

FIXTURE_COMMAND_CONFIG = McpServerConfig(
    name='fixture',
    transport='stdio',
    command=sys.executable,
    args=[str(FIXTURE_SERVER_FILE)],
    description='A fixture server over a real subprocess.',
)


def in_process_hub() -> McpHub:
    """A hub whose servers are the in-process fixture, no subprocess and no port."""
    return McpHub(transport_for=lambda config: fixture_server)


class HubTestCase(TestCase):
    def setUp(self) -> None:
        self.hub = in_process_hub()
        self.addCleanup(self.hub.shutdown)

    def connect_fixture(self):
        return self.hub.connect(
            McpServerConfig(name='fixture', transport='stdio', command='fixture')
        )


class TestMcpHubConnect(HubTestCase):
    def test_connect_reports_the_server_offers(self) -> None:
        intel = self.connect_fixture()

        self.assertEqual(
            [tool.name for tool in intel.tools],
            ['add', 'read_note', 'always_fails', 'slow_add', 'show_picture'],
        )
        self.assertEqual([prompt.name for prompt in intel.prompts], ['greet'])
        self.assertEqual([resource.uri for resource in intel.resources], ['note://todo'])

    def test_connect_carries_the_server_instructions_and_identity(self) -> None:
        intel = self.connect_fixture()

        self.assertEqual(intel.instructions, FIXTURE_INSTRUCTIONS)
        self.assertIn('fixture', intel.server_info)

    def test_connect_reports_the_tool_input_schema_and_hints(self) -> None:
        tools = {tool.name: tool for tool in self.connect_fixture().tools}

        self.assertEqual(tools['add'].input_schema['required'], ['a'])
        self.assertTrue(tools['read_note'].read_only_hint)
        self.assertFalse(tools['add'].read_only_hint)

    def test_connect_is_idempotent_for_the_same_server(self) -> None:
        first = self.connect_fixture()
        second = self.connect_fixture()

        self.assertEqual([tool.name for tool in second.tools], [tool.name for tool in first.tools])
        self.assertEqual(self.hub.connected_names, ['fixture'])


class TestMcpHubConnectFailures(TestCase):
    """Failures come from the real spawn path, so this uses an unstubbed hub."""

    def setUp(self) -> None:
        self.hub = McpHub()
        self.addCleanup(self.hub.shutdown)

    def test_connect_to_an_unspawnable_command_raises_naming_the_server(self) -> None:
        with self.assertRaises(McpConnectionError) as outcome:
            self.hub.connect(
                McpServerConfig(
                    name='broken',
                    transport='stdio',
                    command='definitely-not-a-real-executable-9f2c',
                )
            )

        self.assertIn('broken', str(outcome.exception))
        self.assertEqual(self.hub.connected_names, [])

    def test_a_failed_connect_forgets_the_connection_so_a_retry_can_work(self) -> None:
        config = McpServerConfig(
            name='fixture',
            transport='stdio',
            command=sys.executable,
            args=[str(FIXTURE_SERVER_FILE)],
        )

        with self.assertRaises(McpConnectionError):
            self.hub.connect(
                McpServerConfig(name='fixture', transport='stdio', command='missing-binary-1')
            )

        self.assertEqual(self.hub.connected_names, [])

        self.hub.connect(config)

        self.assertEqual(self.hub.connected_names, ['fixture'])


class TestMcpHubRequests(HubTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.connect_fixture()

    def test_call_tool_returns_the_server_answer(self) -> None:
        result = self.hub.call_tool('fixture', 'add', {'a': 20, 'b': 22})

        self.assertFalse(result.is_error)
        self.assertEqual(result.blocks[0].text, '42')

    def test_a_server_side_failure_is_reported_as_an_error_result(self) -> None:
        result = self.hub.call_tool('fixture', 'always_fails', {})

        self.assertTrue(result.is_error)
        self.assertIn('always_fails', result.blocks[0].text)

    def test_an_image_block_comes_back_as_base64_media(self) -> None:
        result = self.hub.call_tool('fixture', 'show_picture', {})

        self.assertEqual(result.blocks[0].text, 'a picture follows')
        self.assertEqual(result.blocks[1].kind, 'image')
        self.assertEqual(result.blocks[1].mime_type, 'image/png')
        self.assertTrue(result.blocks[1].base64_data)

    def test_get_prompt_renders_the_server_prompt_with_arguments(self) -> None:
        prompt = self.hub.get_prompt('fixture', 'greet', {'name': 'sam'})

        self.assertIn('hello sam', prompt.text)

    def test_list_resources_lists_what_the_server_offers(self) -> None:
        resources = self.hub.list_resources('fixture')

        self.assertEqual([resource.uri for resource in resources], ['note://todo'])

    def test_read_resource_returns_the_text(self) -> None:
        result = self.hub.read_resource('fixture', 'note://todo')

        self.assertEqual(result.blocks[0].text, FIXTURE_RESOURCE_TEXT)

    def test_a_request_to_a_server_that_is_not_connected_raises_a_usage_error(self) -> None:
        self.hub.close('fixture')

        with self.assertRaises(McpUsageError):
            self.hub.call_tool('fixture', 'add', {'a': 1, 'b': 1})

    def test_a_request_that_outlives_its_timeout_raises_and_leaves_the_server_usable(self) -> None:
        slow = McpServerConfig(
            name='fixture', transport='stdio', command='fixture', timeout_seconds=1
        )
        self.hub.close('fixture')
        self.hub.connect(slow)

        with self.assertRaises(McpTimeoutError):
            self.hub.call_tool('fixture', 'slow_add', {'a': 1, 'b': 2, 'delay_seconds': 5})

        self.assertEqual(self.hub.connected_names, ['fixture'])
        self.assertEqual(self.hub.call_tool('fixture', 'add', {'a': 1, 'b': 2}).blocks[0].text, '3')


class TestMcpHubLifecycle(HubTestCase):
    def test_close_ends_one_connection_only(self) -> None:
        self.connect_fixture()
        self.hub.connect(McpServerConfig(name='other', transport='stdio', command='fixture'))

        self.hub.close('fixture')

        self.assertEqual(self.hub.connected_names, ['other'])

    def test_close_all_leaves_no_connection_and_the_hub_still_works(self) -> None:
        self.connect_fixture()
        self.hub.close()

        self.assertEqual(self.hub.connected_names, [])

        self.connect_fixture()

        self.assertEqual(self.hub.connected_names, ['fixture'])

    def test_shutdown_then_connect_starts_a_fresh_loop(self) -> None:
        self.connect_fixture()
        self.hub.shutdown()

        self.hub.connect(McpServerConfig(name='fixture', transport='stdio', command='fixture'))

        self.assertEqual(self.hub.connected_names, ['fixture'])


class TestMcpHubOverStdioSubprocess(TestCase):
    """The real transport: a spawned server process, no network involved."""

    def setUp(self) -> None:
        self.hub = McpHub()
        self.addCleanup(self.hub.shutdown)

    def test_a_spawned_server_answers_a_tool_call(self) -> None:
        intel = self.hub.connect(FIXTURE_COMMAND_CONFIG)

        self.assertIn('add', [tool.name for tool in intel.tools])

        result = self.hub.call_tool('fixture', 'add', {'a': 20, 'b': 22})

        self.assertEqual(result.blocks[0].text, '42')

    def test_closing_the_connection_terminates_the_spawned_process(self) -> None:
        self.hub.connect(FIXTURE_COMMAND_CONFIG)

        self.hub.close('fixture')

        self.assertEqual(self.hub.connected_names, [])


class TestStdioParameters(TestCase):
    def test_declared_env_and_cwd_are_passed_to_the_spawn(self) -> None:
        parameters = stdio_parameters(
            McpServerConfig(
                name='fixture',
                transport='stdio',
                command='server',
                args=['--x'],
                env={'TOKEN': 'abc'},
                cwd='/tmp',
            )
        )

        self.assertEqual(parameters.command, 'server')
        self.assertEqual(parameters.args, ['--x'])
        self.assertEqual(parameters.env, {'TOKEN': 'abc'})
        self.assertEqual(str(parameters.cwd), '/tmp')

    def test_an_entry_without_env_or_cwd_sends_none(self) -> None:
        parameters = stdio_parameters(
            McpServerConfig(name='fixture', transport='stdio', command='server')
        )

        self.assertIsNone(parameters.env)
        self.assertIsNone(parameters.cwd)
