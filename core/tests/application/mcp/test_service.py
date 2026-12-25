import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dandy.application.mcp.tools import (
    ACTIVATE_MCP_SERVER_TOOL_NAME,
    MCP_GET_PROMPT_TOOL_NAME,
    MCP_LIST_RESOURCES_TOOL_NAME,
    MCP_READ_RESOURCE_TOOL_NAME,
)
from dandy.domain.tool.tool import ToolResult
from tests.application.mcp.intelligence.bots import mcp_bot
from tests.application.mcp.intelligence.hub import (
    ONE_PIXEL_PNG,
    FakeHub,
    McpCallIntel,
    McpContentIntel,
    configured,
)

CONTROL_TOOL_NAMES = {
    ACTIVATE_MCP_SERVER_TOOL_NAME,
    MCP_GET_PROMPT_TOOL_NAME,
    MCP_LIST_RESOURCES_TOOL_NAME,
    MCP_READ_RESOURCE_TOOL_NAME,
}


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

    def service_with(self, hub: FakeHub, servers: dict | None = None):
        return mcp_bot(self, hub, servers).llm.mcp


class TestMcpServiceRegistration(McpTestCase):
    def test_register_reports_a_malformed_entry_instead_of_raising(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub, {'broken': {'description': 'neither command nor url'}})

        self.assertEqual(service.configured_names, [])
        self.assertIn('"broken" was skipped', service.issues[0])
        self.assertEqual(hub.connect_calls, [])

    def test_registration_connects_nothing(self) -> None:
        hub = FakeHub()
        self.service_with(hub, configured('docs'))

        self.assertEqual(hub.connect_calls, [])

    def test_an_active_entry_connects_when_it_is_registered(self) -> None:
        hub = FakeHub()
        self.service_with(hub, configured('docs', active=True))

        self.assertEqual(hub.connect_calls, ['docs'])

    def test_the_system_prompt_section_lists_servers_without_tool_schemas(self) -> None:
        service = self.service_with(FakeHub(), configured('docs'))
        section = service.system_prompt_section()

        self.assertIn('docs: Documentation lookup.', section)
        self.assertIn(ACTIVATE_MCP_SERVER_TOOL_NAME, section)
        self.assertNotIn('Add two numbers', section)

    def test_no_servers_configured_contributes_nothing(self) -> None:
        service = self.service_with(FakeHub(), {})

        self.assertEqual(service.system_prompt_section(), '')
        self.assertEqual(service.active_tools(), [])
        self.assertEqual(service.all_tool_names(), set())


class TestMcpServiceActivation(McpTestCase):
    def test_activation_connects_and_describes_the_server(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        result = service.activate('docs')

        self.assertEqual(hub.connect_calls, ['docs'])
        self.assertIn('Cite the page you read.', result)
        self.assertIn('docs_add', result)
        self.assertIn('page://intro', result)

    def test_activation_names_tools_after_the_server(self) -> None:
        service = self.service_with(FakeHub())
        service.activate('docs')

        self.assertEqual(
            {tool.name for tool in service.active_tools()} - CONTROL_TOOL_NAMES,
            {'docs_add', 'docs_destroy'},
        )

    def test_an_unknown_server_is_reported_not_raised(self) -> None:
        service = self.service_with(FakeHub())
        result = service.activate('nope')

        self.assertIn('No MCP server named "nope"', result)
        self.assertIn('docs', result)

    def test_an_unreachable_server_returns_its_reason_and_keeps_the_loop_alive(self) -> None:
        hub = FakeHub(failure='connection refused')
        service = self.service_with(hub)
        result = service.activate('docs')

        self.assertIn('could not be connected', result)
        self.assertIn('connection refused', result)
        self.assertIn('docs: failed (connection refused)', service.status_lines())

    def test_activation_grows_the_tool_array_and_bumps_its_version(self) -> None:
        service = self.service_with(FakeHub())
        control_names = {tool.name for tool in service.active_tools()}
        version_before = service.active_tools_version

        service.activate('docs')

        self.assertEqual(control_names, CONTROL_TOOL_NAMES)
        self.assertGreater(service.active_tools_version, version_before)
        self.assertIn('docs_add', {tool.name for tool in service.active_tools()})

    def test_activation_is_one_way_until_reset_arms_it_again(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        service.activate('docs')

        service.reset()

        self.assertEqual(service.activated_names, [])
        self.assertEqual({tool.name for tool in service.active_tools()}, CONTROL_TOOL_NAMES)

        service.activate('docs')

        self.assertIn('docs_add', {tool.name for tool in service.active_tools()})
        self.assertEqual(hub.connect_calls, ['docs', 'docs'])

    def test_restore_activated_reconnects_a_server_the_history_says_is_live(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)

        service.restore_activated(['docs'])

        self.assertEqual(hub.connect_calls, ['docs'])
        self.assertIn('docs_add', {tool.name for tool in service.active_tools()})

    def test_restore_activated_forgives_a_server_that_will_not_answer(self) -> None:
        service = self.service_with(FakeHub(failure='gone'))

        service.restore_activated(['docs'])

        self.assertIn('docs: failed (gone)', service.status_lines())
        self.assertEqual(service.activated_names, ['docs'])

    def test_close_disconnects_and_leaves_only_the_control_tools(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        service.activate('docs')

        service.close()

        self.assertEqual({tool.name for tool in service.active_tools()}, CONTROL_TOOL_NAMES)
        self.assertEqual(service.activated_names, [])
        self.assertIn('docs', hub.closed)

    def test_a_bot_reset_reaches_the_registry(self) -> None:
        hub = FakeHub()
        bot = mcp_bot(self, hub)
        bot.llm.mcp.activate('docs')

        bot.reset()

        self.assertEqual(bot.llm.mcp.activated_names, [])
        self.assertIn('docs', hub.closed)


class TestMcpServiceToolSurface(McpTestCase):
    def test_calling_a_server_tool_forwards_arguments_and_returns_text(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        service.activate('docs')
        tool = next(item for item in service.active_tools() if item.name == 'docs_add')

        self.assertEqual(tool.handle(a=20, b=22), '42')
        self.assertEqual(hub.calls, [('docs', 'add', {'a': 20, 'b': 22})])

    def test_arguments_the_model_omitted_are_not_sent_as_null(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        service.activate('docs')
        tool = next(item for item in service.active_tools() if item.name == 'docs_add')

        tool.handle(a=1, b=None)

        self.assertEqual(hub.calls, [('docs', 'add', {'a': 1})])

    def test_a_media_block_comes_back_as_tool_result_media(self) -> None:
        hub = FakeHub(
            call_result=McpCallIntel(
                blocks=[
                    McpContentIntel(kind='text', text='a picture follows'),
                    McpContentIntel(kind='image', base64_data=ONE_PIXEL_PNG, mime_type='image/png'),
                ]
            )
        )
        service = self.service_with(hub)
        service.activate('docs')
        tool = next(item for item in service.active_tools() if item.name == 'docs_add')

        result = tool.handle(a=1)

        self.assertIsInstance(result, ToolResult)
        self.assertIn('a picture follows', result.text)
        self.assertEqual(len(result.image_file_paths), 1)
        self.assertTrue(result.image_file_paths[0].is_file())
        self.assertTrue(str(result.image_file_paths[0]).startswith(str(self.project_path)))

    def test_a_server_reported_error_reads_as_the_error_text(self) -> None:
        hub = FakeHub(
            call_result=McpCallIntel(
                blocks=[McpContentIntel(kind='text', text='no such page')], is_error=True
            )
        )
        service = self.service_with(hub)
        service.activate('docs')
        tool = next(item for item in service.active_tools() if item.name == 'docs_add')

        self.assertIn('reported an error: no such page', tool.handle(a=1))

    def test_get_prompt_and_read_resource_reach_the_hub(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        service.activate('docs')

        self.assertEqual(
            service.get_prompt('docs', 'summarize', {'page': 'intro'}), 'summarize the intro page'
        )
        self.assertEqual(hub.prompts, [('docs', 'summarize', {'page': 'intro'})])
        self.assertEqual(service.read_resource('docs', 'page://intro'), 'the intro page body')
        self.assertEqual(hub.reads, [('docs', 'page://intro')])

    def test_list_resources_names_every_resource(self) -> None:
        service = self.service_with(FakeHub())
        service.activate('docs')

        self.assertIn('page://intro', service.list_resources('docs'))


class TestMcpControlTools(McpTestCase):
    def test_the_control_tools_are_built_once_and_advertised(self) -> None:
        service = self.service_with(FakeHub())
        tools = service.active_tools()

        self.assertEqual({tool.name for tool in tools}, CONTROL_TOOL_NAMES)
        self.assertIs(service.active_tools()[0], tools[0])
        self.assertIn(ACTIVATE_MCP_SERVER_TOOL_NAME, service.all_tool_names())

    def test_the_control_tools_run_through_the_registry(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)
        by_name = {tool.name: tool for tool in service.active_tools()}

        self.assertIn('docs_add', by_name[ACTIVATE_MCP_SERVER_TOOL_NAME].handle(name='docs'))
        self.assertEqual(
            by_name[MCP_GET_PROMPT_TOOL_NAME].handle(
                server='docs', name='summarize', arguments={'page': 'intro'}
            ),
            'summarize the intro page',
        )
        self.assertIn('page://intro', by_name[MCP_LIST_RESOURCES_TOOL_NAME].handle(server='docs'))
        self.assertEqual(
            by_name[MCP_READ_RESOURCE_TOOL_NAME].handle(server='docs', uri='page://intro'),
            'the intro page body',
        )
        self.assertEqual(hub.connect_calls, ['docs'])

    def test_a_control_tool_on_an_unconnected_server_returns_error_text(self) -> None:
        service = self.service_with(FakeHub())
        by_name = {tool.name: tool for tool in service.active_tools()}

        result = by_name[MCP_READ_RESOURCE_TOOL_NAME].handle(server='docs', uri='page://intro')

        self.assertIn('Error reading an MCP resource', result)
        self.assertIn('not connected', result)


class TestMcpServerSummaries(McpTestCase):
    def test_summaries_describe_configuration_without_connecting(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub, configured('docs'))

        self.assertEqual(
            [(item.name, item.description) for item in service.server_summaries()],
            [('docs', 'Documentation lookup.')],
        )
        self.assertEqual(hub.connect_calls, [])

    def test_status_lines_report_a_configured_server_as_not_activated(self) -> None:
        service = self.service_with(FakeHub())

        self.assertEqual(service.status_lines(), ['docs: configured, not activated'])


class TestMcpOptionalDependency(McpTestCase):
    def without_sdk(self) -> None:
        import sys

        patcher = mock.patch.dict(sys.modules, {'dandy.infrastructure.mcp.hub': None})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_get_mcp_hub_names_the_extra_when_the_sdk_cannot_import(self) -> None:
        from dandy.application.mcp.service import get_mcp_hub
        from dandy.shared.exceptions import DandyConfigurationError

        self.without_sdk()

        with self.assertRaises(DandyConfigurationError) as outcome:
            get_mcp_hub()

        self.assertIn('dandy[mcp]', str(outcome.exception))

    def test_a_configured_registry_without_the_extra_reports_the_hint(self) -> None:
        from dandy.application.mcp.service import McpService

        self.without_sdk()
        service = McpService(owner=object())
        service.register(configured('docs'))

        self.assertEqual(service.connected_names, [])
        self.assertIn('dandy[mcp]', ' '.join(service.status_lines()))
        self.assertIn('dandy[mcp]', service.activate('docs'))
        service.close()

    def test_the_registry_works_when_the_hub_factory_is_patched(self) -> None:
        hub = FakeHub()
        service = self.service_with(hub)

        self.assertIs(service.hub, hub)
        service.close()


if __name__ == '__main__':
    unittest.main()
