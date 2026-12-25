from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.application.coding.coding_agent import CodingAgent
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy.application.agent.intelligence.tools import AGENT_TOOLS, WEB_TOOLS, WebFetchTool
from dandy.application.agent.session import session


def _tool_names(tools) -> list[str]:
    names = []

    for tool in tools:
        tool_class = tool if isinstance(tool, type) else type(tool)
        names.append(tool_class.name if hasattr(tool_class, 'name') else '')

    return names


class TestWebFetchToolWiring(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_web_fetch_is_registered_on_the_cli_agent(self) -> None:
        agent = CodingAgent()

        self.assertIn('web_fetch', _tool_names(agent.tools))

    def test_web_fetch_is_not_folded_into_the_plain_agent_toolset(self) -> None:
        self.assertEqual(WEB_TOOLS, [WebFetchTool])
        self.assertNotIn('web_fetch', _tool_names(AGENT_TOOLS))

    def test_the_coding_guidelines_point_web_reads_at_web_fetch(self) -> None:
        guidelines = CodingBot.build_guidelines().to_str()

        self.assertIn('web_fetch', guidelines)
        self.assertIn('never with run_command and curl', guidelines)

    def test_the_tool_names_on_the_cli_agent_do_not_collide(self) -> None:
        names = _tool_names(CodingAgent().tools)

        self.assertEqual(len(names), len(set(names)))
