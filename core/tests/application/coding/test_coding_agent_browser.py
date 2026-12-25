from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.coding.coding_agent import CodingAgent
from dandy.application.agent.intelligence.tools import BROWSER_TOOLS, BrowserTool
from dandy.application.agent.session import session

_BROWSER_SESSION = 'dandy.application.coding.coding_agent.browser_session'


def _tool_names(tools) -> list[str]:
    names = []

    for tool in tools:
        tool_class = tool if isinstance(tool, type) else type(tool)
        names.append(tool_class.name if hasattr(tool_class, 'name') else '')

    return names


class TestBrowserToolWiring(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_browser_tool_is_registered_on_the_cli_agent(self) -> None:
        agent = CodingAgent()

        self.assertIn('browser', _tool_names(agent.tools))

    def test_browser_tool_is_not_folded_into_the_plain_agent_toolset(self) -> None:
        from dandy.application.agent.intelligence.tools import AGENT_TOOLS

        self.assertNotIn('browser', _tool_names(AGENT_TOOLS))
        self.assertEqual(BROWSER_TOOLS, [BrowserTool])

    def test_clearing_the_agent_closes_the_browser_session(self) -> None:
        agent = CodingAgent()

        with mock.patch(f'{_BROWSER_SESSION}.close') as close:
            agent.clear()

        close.assert_called_once()

    def test_the_init_pass_toolset_has_no_browser(self) -> None:
        from dandy.application.agent.intelligence.tools import AGENT_TOOLS

        self.assertNotIn('browser', _tool_names(AGENT_TOOLS))
