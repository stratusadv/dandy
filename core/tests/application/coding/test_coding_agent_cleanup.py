from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.coding.coding_agent import CodingAgent
from dandy.application.agent.session import session


class TestCodingAgentCleanup(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_clear_kills_background_jobs(self) -> None:
        agent = CodingAgent()

        with mock.patch(
            'dandy.application.coding.coding_agent.job_registry.kill_all'
        ) as mock_kill_all:
            agent.clear()

        mock_kill_all.assert_called_once_with()
