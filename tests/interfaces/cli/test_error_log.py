import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.session import session
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.error_log import ERROR_LOG_MAX_BYTES, error_log_path, log_cli_error
from dandy.interfaces.cli.tui.tui import tui


def _raise_and_log(
    project_base_path: Path,
    context: str,
    session_name: str | None = None,
    turn_number: int | None = None,
) -> Path | None:
    def raise_error() -> None:
        message = 'boom'

        raise ValueError(message)

    try:
        raise_error()
    except ValueError as error:
        return log_cli_error(project_base_path, context, error, session_name, turn_number)


def _log_entries(log_path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in log_path.read_text(encoding='utf-8').splitlines()
        if line.strip()
    ]


class TestErrorLogPath(TestCase):
    def test_error_log_path_lives_under_the_project_dandy_directory(self) -> None:
        project_base_path = Path('project')

        self.assertEqual(error_log_path(project_base_path), Path('project/.dandy/logs/errors.log'))


class TestLogCliError(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_logs_one_json_line_with_context_exception_and_traceback(self) -> None:
        log_path = _raise_and_log(self.project_base_path, 'agent turn')

        self.assertEqual(log_path, error_log_path(self.project_base_path))

        entries = _log_entries(log_path)

        self.assertEqual(len(entries), 1)
        entry = entries[0]

        self.assertEqual(entry['context'], 'agent turn')
        self.assertEqual(entry['error_type'], 'ValueError')
        self.assertEqual(entry['message'], 'boom')
        self.assertIn('Traceback (most recent call last):', entry['traceback'])
        self.assertIn('_raise_and_log', entry['traceback'])
        self.assertIn('timestamp', entry)

    def test_new_errors_are_appended_after_existing_entries(self) -> None:
        _raise_and_log(self.project_base_path, 'first context')
        _raise_and_log(self.project_base_path, 'second context')

        entries = _log_entries(error_log_path(self.project_base_path))

        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]['context'], 'first context')
        self.assertEqual(entries[1]['context'], 'second context')

    def test_correlates_the_entry_with_a_session_and_turn(self) -> None:
        _raise_and_log(self.project_base_path, 'agent turn', 'my-session', 4)

        entry = _log_entries(error_log_path(self.project_base_path))[0]

        self.assertEqual(entry['session'], 'my-session')
        self.assertEqual(entry['turn'], 4)

    def test_rotates_to_one_kept_generation_when_the_size_cap_is_passed(self) -> None:
        log_path = error_log_path(self.project_base_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text('x' * ERROR_LOG_MAX_BYTES, encoding='utf-8')

        _raise_and_log(self.project_base_path, 'agent turn')

        rotated_path = log_path.with_name('errors.log.1')

        self.assertTrue(rotated_path.is_file())
        self.assertEqual(rotated_path.stat().st_size, ERROR_LOG_MAX_BYTES)

        entries = _log_entries(log_path)

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['context'], 'agent turn')

    def test_write_failure_returns_none_without_raising(self) -> None:
        blocker_path = Path(self.project_base_path, '.dandy', 'logs')
        blocker_path.parent.mkdir(parents=True, exist_ok=True)
        blocker_path.write_text('a file, not a directory', encoding='utf-8')

        log_path = _raise_and_log(self.project_base_path, 'agent turn')

        self.assertIsNone(log_path)


class TestCliErrorLogIntegration(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

        with (
            mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])),
            mock.patch.object(tui.printer, 'welcome'),
        ):
            self.cli = DandyCli()

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch(
        'dandy.application.agent.cli.cli_agent.CliAgent.turn', side_effect=RuntimeError('turn boom')
    )
    @mock.patch.object(tui.printer, 'error')
    def test_failed_agent_turn_writes_to_the_error_log(
        self, _mock_error: mock.MagicMock, _mock_turn: mock.MagicMock
    ) -> None:
        self.cli.process_user_input('do something')

        log_path = error_log_path(self.temp_directory_path)

        self.assertTrue(log_path.is_file())

        entry = _log_entries(log_path)[0]

        self.assertEqual(entry['context'], 'agent turn')
        self.assertEqual(entry['error_type'], 'RuntimeError')
        self.assertEqual(entry['message'], 'turn boom')

    @mock.patch(
        'dandy.application.agent.cli.cli_agent.CliAgent.run_init_pass',
        side_effect=RuntimeError('init boom'),
    )
    @mock.patch.object(tui.printer, 'error')
    def test_failed_init_pass_writes_to_the_error_log(
        self, _mock_error: mock.MagicMock, _mock_run_init_pass: mock.MagicMock
    ) -> None:
        self.cli.run_init()

        log_path = error_log_path(self.temp_directory_path)

        self.assertTrue(log_path.is_file())

        entry = _log_entries(log_path)[0]

        self.assertEqual(entry['context'], 'init')
        self.assertEqual(entry['error_type'], 'RuntimeError')
        self.assertEqual(entry['message'], 'init boom')
