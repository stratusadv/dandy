"""The CLI's MCP surface: /mcp dispatch, one-shot flags, the banner, /new, resume."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.application.mcp.tools import MCP_CONTROL_TOOL_NAMES
from dandy.domain.tool.naming import qualified_tool_name
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.commands import resolve
from dandy.interfaces.cli.one_shot import parse_one_shot
from dandy.interfaces.cli.tui.banner import mcp_banner_line
from dandy.interfaces.cli.tui.tui import tui
from tests.application.mcp.intelligence.hub import FakeHub, configured


class CliMcpTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_directory.cleanup)
        self.project_path = Path(self.temp_directory.name)

        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.project_path

        self.hub = FakeHub()
        self.hub_patcher = mock.patch(
            'dandy.application.mcp.service.get_mcp_hub', return_value=self.hub
        )
        self.hub_patcher.start()
        self.addCleanup(self.hub_patcher.stop)

        self.servers_patcher = mock.patch(
            'dandy.application.llm.service.get_mcp_servers', return_value=configured('docs')
        )
        self.servers_patcher.start()
        self.addCleanup(self.servers_patcher.stop)

        self.store_patcher = mock.patch(
            'dandy.interfaces.cli.cli.SessionStore.for_project',
            return_value=SessionStore.for_project(self.project_path),
        )
        self.store_patcher.start()
        self.addCleanup(self.store_patcher.stop)

        notify_patcher = mock.patch(
            'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
        )
        notify_patcher.start()
        self.addCleanup(notify_patcher.stop)

        skills_patcher = mock.patch(
            'dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])
        )
        skills_patcher.start()
        self.addCleanup(skills_patcher.stop)

    def cli(self) -> DandyCli:
        cli = DandyCli()
        self.addCleanup(cli.close)

        return cli


class TestMcpCommandRegistration(unittest.TestCase):
    def test_the_command_resolves_by_name_and_short(self) -> None:
        self.assertEqual(resolve('mcp').name, 'mcp')
        self.assertEqual(resolve('m').name, 'mcp')

    def test_the_flags_and_one_shot_forms_parse(self) -> None:
        self.assertEqual(parse_one_shot(['--mcp']).command, 'mcp')
        self.assertEqual(parse_one_shot(['-m']).command, 'mcp')
        self.assertEqual(parse_one_shot(['-m', 'docs']).command, 'mcp')
        self.assertEqual(parse_one_shot(['-m', 'docs']).name, 'docs')

        plan = parse_one_shot(['-m', 'docs', 'read', 'the', 'intro'])

        self.assertEqual((plan.command, plan.name, plan.request), ('mcp', 'docs', 'read the intro'))


class TestMcpCommandDispatch(CliMcpTestCase):
    def test_bare_mcp_lists_configured_servers_without_connecting(self) -> None:
        cli = self.cli()

        with mock.patch.object(tui.printer, 'output') as output:
            cli.process_user_input('/mcp')

        self.assertIn('docs: configured, not activated', output.call_args[0][0])
        self.assertEqual(self.hub.connect_calls, [])

    def test_mcp_with_a_name_connects_and_reports_what_the_server_offers(self) -> None:
        cli = self.cli()

        with mock.patch.object(tui.printer, 'output') as output:
            cli.process_user_input('/mcp docs')

        self.assertEqual(self.hub.connect_calls, ['docs'])
        reported = output.call_args[0][0]
        self.assertIn(qualified_tool_name('docs', 'add'), reported)
        self.assertIn('summarize', reported)
        self.assertIn('page://intro', reported)

    def test_mcp_on_an_unreachable_server_reports_the_reason(self) -> None:
        self.hub.failure = 'connection refused'
        cli = self.cli()

        with mock.patch.object(tui.printer, 'error') as error:
            cli.run_mcp('docs', '')

        self.assertIn('connection refused', error.call_args[1]['description'])

    def test_the_control_tools_are_exposed_when_servers_are_configured(self) -> None:
        cli = self.cli()

        self.assertEqual(
            {tool.name for tool in cli.agent.bot.llm.mcp.active_tools()},
            set(MCP_CONTROL_TOOL_NAMES),
        )


class TestMcpOneShot(CliMcpTestCase):
    def test_one_shot_mcp_with_a_request_runs_the_turn_after_activating(self) -> None:
        cli = self.cli()

        with (
            mock.patch.object(tui.printer, 'output'),
            mock.patch.object(cli, 'process_user_input', return_value=True) as turn,
        ):
            succeeded = cli.run_mcp('docs', 'what is two plus two?')

        self.assertTrue(succeeded)
        self.assertEqual(self.hub.connect_calls, ['docs'])
        sent = turn.call_args[0][0]
        self.assertIn('what is two plus two?', sent)
        self.assertIn(qualified_tool_name('docs', 'add'), sent)

    def test_one_shot_mcp_without_a_name_only_prints_the_registry(self) -> None:
        cli = self.cli()

        with mock.patch.object(tui.printer, 'output') as output:
            cli.run_mcp(None, '')

        self.assertIn('configured, not activated', output.call_args[0][0])
        self.assertEqual(self.hub.connect_calls, [])


class TestMcpBanner(CliMcpTestCase):
    def test_the_banner_line_names_configured_servers(self) -> None:
        cli = self.cli()
        line = mcp_banner_line(cli.agent.bot.llm.mcp)

        self.assertIn('1 configured (docs)', line)
        self.assertIn('activate with /mcp', line)
        self.assertNotIn('connected', line)

    def test_the_banner_line_counts_connected_servers(self) -> None:
        cli = self.cli()
        cli.agent.bot.llm.mcp.activate('docs')

        self.assertIn('· 1 connected', mcp_banner_line(cli.agent.bot.llm.mcp))

    def test_the_banner_line_is_absent_without_servers(self) -> None:
        self.servers_patcher.stop()
        with mock.patch('dandy.application.llm.service.get_mcp_servers', return_value={}):
            cli = DandyCli()
            self.addCleanup(cli.close)

            self.assertIsNone(mcp_banner_line(cli.agent.bot.llm.mcp))
            self.assertIsNone(mcp_banner_line(None))

    def test_the_welcome_screen_prints_the_line_only_when_servers_exist(self) -> None:
        cli = self.cli()

        with mock.patch('builtins.print') as printed:
            tui.printer.welcome()

        rendered = '\n'.join(
            str(call.args[0]) if call.args else '' for call in printed.call_args_list
        )
        self.assertIn('MCP Servers  : 1 configured (docs)', rendered)
        self.assertIsNotNone(cli)


class TestMcpAcrossConversations(CliMcpTestCase):
    def test_new_closes_the_connections_the_conversation_opened(self) -> None:
        cli = self.cli()
        cli.agent.bot.llm.mcp.activate('docs')

        cli.process_user_input('/new')

        self.assertIn('docs', self.hub.closed)
        self.assertEqual(cli.agent.bot.llm.mcp.activated_names, [])

    def test_a_resumed_session_reconnects_its_activated_servers(self) -> None:
        cli = self.cli()
        store = SessionStore.for_project(self.project_path)

        cli.agent.bot.llm.mcp.activate('docs')
        cli.agent.history.add_message(role='user', text='use the docs server')
        agent_session = cli.agent.save_session()
        store.save('docs-session', agent_session)

        cli.agent.clear()

        self.assertEqual(self.hub.connect_calls, ['docs'])

        self.assertTrue(cli.load_named_session('docs-session'))

        self.assertEqual(self.hub.connect_calls, ['docs', 'docs'])
        self.assertEqual(cli.agent.bot.llm.mcp.activated_names, ['docs'])
        self.assertIn(
            qualified_tool_name('docs', 'add'),
            {tool.name for tool in cli.agent.bot.llm.mcp.active_tools()},
        )

    def test_a_resumed_session_survives_a_server_that_will_not_answer(self) -> None:
        cli = self.cli()
        store = SessionStore.for_project(self.project_path)
        cli.agent.bot.llm.mcp.activate('docs')
        agent_session = cli.agent.save_session()
        store.save('gone-session', agent_session)

        cli.agent.clear()
        self.hub.failure = 'gone'

        self.assertTrue(cli.load_named_session('gone-session'))
        self.assertIn('docs: failed (gone)', cli.agent.bot.llm.mcp.status_lines())


if __name__ == '__main__':
    unittest.main()
