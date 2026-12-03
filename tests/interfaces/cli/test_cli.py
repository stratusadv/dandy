import contextlib
import io
import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable
from unittest import TestCase, mock

from dandy.application.agent.intel import (
    TURN_OUTCOME_ERROR,
    TURN_OUTCOME_STOPPED,
    AgentSession,
    SessionRecord,
    TurnErrorIntel,
)
from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.application.agent.intelligence.tools.question import QuestionTool
from dandy.infrastructure.recorder.events import Event, EventType
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.error_log import error_log_path
from dandy.interfaces.cli.tui.banner import session_banner_line
from dandy.interfaces.cli.tui.input_history import INPUT_HISTORY_FILE_NAME, InputHistory
from dandy.interfaces.cli.tui.tui import tui
from dandy.domain.skill.skill import BaseSkill
from dandy.domain.tool.beat import StoryBeat
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.files import write_to_file
from dandy.shared.interaction import QuestionGate, question_gate
from dandy.shared.settings import settings


def _make_agent_session(last_request: str) -> AgentSession:
    return AgentSession(last_request=last_request)


def _write_session_record(store: SessionStore, name: str, updated: datetime) -> None:
    record = SessionRecord(
        name=name, created_at=updated, updated_at=updated, session=_make_agent_session(name)
    )
    write_to_file(store._record_path(name), record.model_dump_json())


def _construct_cli() -> DandyCli:
    """Build a DandyCli with skill loading stubbed out for hermeticity."""
    with (
        mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])),
        mock.patch.object(tui.printer, 'welcome'),
    ):
        return DandyCli()


def _isolate_cli_globals(test_case: TestCase) -> None:
    """Save and restore process-wide CLI singletons mutated by DandyCli."""
    stop_signal.clear()
    test_case.addCleanup(stop_signal.clear)

    original_capture = Recorder.capture_flight_events
    original_history_path = tui.history._storage_path
    original_history_entries = list(tui.history._entries)

    def restore() -> None:
        Recorder.capture_flight_events = original_capture
        tui.history._storage_path = original_history_path
        tui.history._entries = original_history_entries
        tui.history.reset()

    test_case.addCleanup(restore)

    notify_patcher = mock.patch(
        'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
    )
    notify_patcher.start()
    test_case.addCleanup(notify_patcher.stop)


class TestDandyCli(TestCase):
    def setUp(self) -> None:
        _isolate_cli_globals(self)
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

        self.banner_loader_patcher = mock.patch(
            'dandy.interfaces.cli.tui.banner.load_cli_skills', return_value=([], [])
        )
        self.banner_loader_patcher.start()

        backoff_patcher = mock.patch.object(
            settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=0
        )
        backoff_patcher.start()
        self.addCleanup(backoff_patcher.stop)

        self.cli = _construct_cli()

    def tearDown(self) -> None:
        self.banner_loader_patcher.stop()
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def _run_turn_with_history(self, user_input: str, mock_turn: mock.MagicMock) -> None:
        self.cli.agent.last_request = user_input
        self.cli.agent.history.add_message(role='user', text=user_input)
        self.cli.agent.history.add_message(role='assistant', text='Done.')

        mock_turn.return_value = mock.MagicMock(text='answer')
        self.cli.process_user_input(user_input)

    @mock.patch.object(tui, 'get_user_input', return_value=None)
    def test_run_exits_when_escape_pressed_twice(self, mock_get_user_input: mock.MagicMock) -> None:
        self.cli.run()

        mock_get_user_input.assert_called_once_with()

    @mock.patch.object(tui, 'get_user_input', return_value='/quit')
    def test_run_exits_on_quit_command(self, mock_get_user_input: mock.MagicMock) -> None:
        self.cli.run()

        mock_get_user_input.assert_called_once_with()

    @mock.patch.object(tui, 'get_user_input', side_effect=KeyboardInterrupt)
    @mock.patch.object(tui.printer, 'output')
    @mock.patch.object(tui.printer, 'blue_divider')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    def test_run_exits_cleanly_on_ctrl_c(
        self,
        mock_green_divider: mock.MagicMock,
        mock_blue_divider: mock.MagicMock,
        mock_output: mock.MagicMock,
        mock_get_user_input: mock.MagicMock,
    ) -> None:
        self.cli.run()

        mock_get_user_input.assert_called_once_with()
        mock_green_divider.assert_not_called()
        mock_blue_divider.assert_called_once_with()
        mock_output.assert_called_once_with('... Bye')

    def test_input_history_persists_under_the_project_dandy_directory(self) -> None:
        tui.history.push('remember this')

        history_path = Path(
            self.temp_directory_path, DANDY_LOCAL_DIRECTORY_NAME, INPUT_HISTORY_FILE_NAME
        )

        self.assertTrue(history_path.exists())

        restored = InputHistory()
        restored.attach_storage(history_path)

        self.assertEqual(restored.entries, ['remember this'])

    @mock.patch.object(tui, 'get_user_input', return_value=None)
    @mock.patch.object(tui.printer, 'output')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    def test_run_says_bye_on_exit(
        self,
        mock_green_divider: mock.MagicMock,
        mock_output: mock.MagicMock,
        mock_get_user_input: mock.MagicMock,
    ) -> None:
        self.cli.run()

        mock_green_divider.assert_not_called()
        mock_output.assert_called_once_with('... Bye')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_process_user_input_sends_plain_text_to_agent(
        self,
        mock_output: mock.MagicMock,
        mock_green_divider: mock.MagicMock,
        mock_turn: mock.MagicMock,
    ) -> None:
        mock_turn.return_value = mock.MagicMock(text='answer')

        should_continue = self.cli.process_user_input('hello there')

        self.assertTrue(should_continue)
        self.assertTrue(self.cli.last_turn_succeeded)
        mock_turn.assert_called_once()
        mock_green_divider.assert_called_once_with()
        mock_output.assert_called_once_with('answer')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_one_shot_slash_path_request_reaches_the_agent(
        self,
        mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_turn: mock.MagicMock,
    ) -> None:
        mock_turn.return_value = mock.MagicMock(text='answer')

        should_continue = self.cli.process_user_input('/src/app.py has a bug', one_shot=True)

        self.assertTrue(should_continue)
        mock_turn.assert_called_once()
        mock_output.assert_called_once_with('answer')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_one_shot_slash_command_still_dispatches(self, mock_turn: mock.MagicMock) -> None:
        should_continue = self.cli.process_user_input('/sessions', one_shot=True)

        self.assertTrue(should_continue)
        mock_turn.assert_not_called()

    @mock.patch.object(tui.printer, 'error')
    def test_repl_reports_unknown_slash_command(self, mock_error: mock.MagicMock) -> None:
        should_continue = self.cli.process_user_input('/frobnicate')

        self.assertTrue(should_continue)
        self.assertIn('Unknown command', mock_error.call_args.kwargs['error'])

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_repl_reports_unknown_slash_command_even_when_one_shot_flag_absent(
        self,
        _mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_turn: mock.MagicMock,
    ) -> None:
        should_continue = self.cli.process_user_input('/sessions-but-wrong')

        self.assertTrue(should_continue)
        mock_turn.assert_not_called()

    @mock.patch(
        'dandy.application.agent.cli.cli_agent.CliAgent.turn', side_effect=RuntimeError('boom')
    )
    @mock.patch.object(tui.printer, 'error')
    def test_process_agent_input_reports_error_on_failure(
        self, mock_error: mock.MagicMock, _mock_turn: mock.MagicMock
    ) -> None:
        should_continue = self.cli.process_user_input('do something')

        self.assertTrue(should_continue)
        self.assertFalse(self.cli.last_turn_succeeded)
        mock_error.assert_called_once_with(error='Dandy ran into an error', description='boom')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    @mock.patch.object(tui.printer, 'error')
    def test_last_turn_succeeded_tracks_the_most_recent_turn(
        self,
        mock_error: mock.MagicMock,
        mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_turn: mock.MagicMock,
    ) -> None:
        mock_turn.side_effect = RuntimeError('boom')

        self.cli.process_user_input('first request')

        self.assertFalse(self.cli.last_turn_succeeded)
        mock_error.assert_called_once_with(error='Dandy ran into an error', description='boom')

        mock_turn.side_effect = None
        mock_turn.return_value = mock.MagicMock(text='answer')

        self.cli.process_user_input('second request')

        self.assertTrue(self.cli.last_turn_succeeded)
        mock_output.assert_called_once_with('answer')

    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_process_user_input_stops_when_run_stopped(
        self, _mock_turn: mock.MagicMock, mock_output: mock.MagicMock
    ) -> None:
        stop_signal.set()
        self.addCleanup(stop_signal.clear)

        with mock.patch.object(
            tui.printer, 'run_timed_task', side_effect=RunStoppedError('Run stopped by user.')
        ):
            should_continue = self.cli.process_user_input('do something')

        self.assertTrue(should_continue)
        mock_output.assert_called_once_with('Run stopped.')
        self.assertFalse(stop_signal.is_set())

    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_process_user_input_passes_stop_signal_to_run_timed_task(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock
    ) -> None:
        mock_turn.return_value = mock.MagicMock(text='answer')

        with mock.patch.object(tui.printer, 'run_timed_task') as mock_run_timed_task:
            mock_run_timed_task.return_value = mock.MagicMock(text='answer')
            self.cli.process_user_input('do something')

        self.assertIs(mock_run_timed_task.call_args.kwargs['stop_signal'], stop_signal)

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_process_agent_input_passes_verbose_callback_when_debug_is_on(
        self,
        _mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_turn: mock.MagicMock,
    ) -> None:
        with mock.patch.object(settings, 'DEBUG', new=True):
            self.cli = _construct_cli()

        self.cli.process_agent_input('do something')

        _, kwargs = mock_turn.call_args
        verbose_callback = kwargs.get('verbose_callback')

        self.assertIsNotNone(verbose_callback)

        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            verbose_callback('Round 1: model requested 1 tool call(s)')

        self.assertIn('Round 1: model requested 1 tool call(s)', buffer.getvalue())

    def test_verbose_callback_is_none_when_debug_is_off(self) -> None:
        with mock.patch.object(settings, 'DEBUG', new=False):
            self.cli = _construct_cli()

        self.assertIsNone(self.cli.verbose_callback)

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    def test_process_agent_input_prints_file_sections_below_the_answer(
        self, _mock_green_divider: mock.MagicMock, mock_turn: mock.MagicMock
    ) -> None:
        def fake_turn(
            message: str,
            progress_callback: Callable[[StoryBeat], None] | None = None,
            verbose_callback: Callable[[str], None] | None = None,
            tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
            attachments: object | None = None,
        ) -> object:
            del message, progress_callback, verbose_callback, attachments

            tool_call_callback('write_file', {'file_path': 'src/foo.py', 'content': 'x'})
            tool_call_callback(
                'edit_file', {'file_path': 'src/foo.py', 'old_string': 'a', 'new_string': 'b'}
            )
            tool_call_callback(
                'edit_file', {'file_path': 'src/bar.py', 'old_string': 'a', 'new_string': 'b'}
            )
            tool_call_callback('delete_file', {'file_path': 'src/gone.py'})
            tool_call_callback('read_file', {'file_path': 'src/baz.py', 'start_line': 1})

            return mock.MagicMock(text='answer')

        mock_turn.side_effect = fake_turn

        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            self.cli.process_user_input('fix the bug')

        printed = buffer.getvalue()

        self.assertLess(printed.index('answer'), printed.index('Modified Files'))
        self.assertLess(printed.index('Modified Files'), printed.index('src/foo.py'))
        self.assertLess(printed.index('src/foo.py'), printed.index('Removed Files'))
        self.assertEqual(printed.count('\x1b\\src/foo.py\x1b]8;;\x1b\\'), 1)
        self.assertNotIn('Added Files', printed)
        self.assertIn('src/bar.py', printed)
        self.assertIn('src/gone.py', printed)
        self.assertNotIn('src/baz.py', printed)
        self.assertIn('\x1b]8;;', printed)

    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_turn_without_history_saves_no_session(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock
    ) -> None:
        mock_turn.return_value = mock.MagicMock(text='answer')

        self.cli.process_user_input('hello there')

        self.assertIsNone(self.cli.active_name)
        self.assertEqual(self.cli.session_store.list_sessions(), [])

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_first_turn_auto_saves_a_named_session(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        self.assertIsNotNone(self.cli.active_name)
        self.assertTrue(self.cli.active_name.startswith('2026-'))
        self.assertTrue(self.cli.session_store._record_path(self.cli.active_name).is_file())

        loaded = self.cli.session_store.load(self.cli.active_name)
        self.assertEqual(loaded.last_request, 'Fix the login bug')
        self.assertEqual(len(loaded.messages), 2)

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_first_turn_names_the_session_from_the_ai_title(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock, mock_naming: mock.MagicMock
    ) -> None:
        mock_naming.return_value = 'Fixing The Broken Login Flow'
        self._run_turn_with_history('Fix the login bug', mock_turn)

        mock_naming.assert_called_once_with(self.cli.session_naming_bot, 'Fix the login bug')
        self.assertTrue(self.cli.active_name.endswith('-fixing-the-broken-login-flow'))
        self.assertTrue(self.cli.session_store._record_path(self.cli.active_name).is_file())

    @mock.patch(
        'dandy.application.agent.cli.intelligence.bots.session_naming_bot.SessionNamingBot.process',
        side_effect=RuntimeError('naming failed'),
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_failed_naming_falls_back_to_the_request_text(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock, _mock_process: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        self.assertIsNotNone(self.cli.active_name)
        self.assertTrue(self.cli.active_name.endswith('-fix-the-login-bug'))
        self.assertTrue(self.cli.session_store._record_path(self.cli.active_name).is_file())

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_later_turns_update_the_same_session(
        self, mock_turn: mock.MagicMock, _mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        first_name = self.cli.active_name

        self._run_turn_with_history('Now fix the tests too', mock_turn)

        self.assertEqual(self.cli.active_name, first_name)
        self.assertEqual(
            self.cli.session_store.load(first_name).last_request, 'Now fix the tests too'
        )

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch(
        'dandy.application.agent.cli.cli_agent.CliAgent.turn', side_effect=RuntimeError('boom')
    )
    @mock.patch.object(tui.printer, 'error')
    def test_crashed_turn_still_saves_a_session(
        self, mock_error: mock.MagicMock, _mock_turn: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self.cli.agent.last_request = 'Fix the login bug'
        self.cli.agent.history.add_message(role='user', text='Fix the login bug')

        should_continue = self.cli.process_user_input('Fix the login bug')

        self.assertTrue(should_continue)
        self.assertFalse(self.cli.last_turn_succeeded)
        mock_error.assert_called_once_with(error='Dandy ran into an error', description='boom')
        self.assertIsNotNone(self.cli.active_name)
        loaded = self.cli.session_store.load(self.cli.active_name)
        self.assertEqual(loaded.last_request, 'Fix the login bug')
        self.assertEqual(len(loaded.messages), 1)

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'output')
    def test_stopped_turn_still_saves_a_session(
        self, mock_output: mock.MagicMock, _mock_turn: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        stop_signal.set()
        self.addCleanup(stop_signal.clear)

        self.cli.agent.last_request = 'Fix the login bug'
        self.cli.agent.history.add_message(role='user', text='Fix the login bug')

        with mock.patch.object(
            tui.printer, 'run_timed_task', side_effect=RunStoppedError('Run stopped by user.')
        ):
            should_continue = self.cli.process_user_input('Fix the login bug')

        self.assertTrue(should_continue)
        self.assertFalse(self.cli.last_turn_succeeded)
        mock_output.assert_called_once_with('Run stopped.')
        self.assertIsNotNone(self.cli.active_name)
        self.assertEqual(
            self.cli.session_store.load(self.cli.active_name).last_request, 'Fix the login bug'
        )

    def test_sessions_table_marks_error_and_stopped_sessions(self) -> None:
        self.cli.session_store.save('bad-turn', AgentSession(last_turn_outcome=TURN_OUTCOME_ERROR))
        self.cli.session_store.save(
            'halted-turn', AgentSession(last_turn_outcome=TURN_OUTCOME_STOPPED)
        )
        self.cli.session_store.save('good-turn', AgentSession())

        with mock.patch.object(tui.printer, 'output') as mock_output:
            self.cli.print_sessions()

        table = mock_output.call_args[0][0]

        self.assertIn('Bad Turn (error)', table)
        self.assertIn('Halted Turn (stopped)', table)
        self.assertIn('Good Turn', table)
        self.assertNotIn('Good Turn (', table)

    def test_resume_prints_the_last_turn_error_notice(self) -> None:
        self.cli.session_store.save(
            'broken',
            AgentSession(
                last_turn_outcome=TURN_OUTCOME_ERROR,
                last_error=TurnErrorIntel(error_type='RuntimeError', message='provider exploded'),
            ),
        )

        with (
            mock.patch.object(tui.printer, 'error') as mock_error,
            mock.patch.object(tui.printer, 'output'),
        ):
            self.cli.load_named_session('broken')

        mock_error.assert_any_call(
            error='Last turn failed', description='RuntimeError: provider exploded'
        )

    def test_resume_notes_a_stopped_last_turn(self) -> None:
        self.cli.session_store.save('halted', AgentSession(last_turn_outcome=TURN_OUTCOME_STOPPED))

        with mock.patch.object(tui.printer, 'output') as mock_output:
            self.cli.load_named_session('halted')

        printed_lines = [call.args[0] for call in mock_output.call_args_list]

        self.assertIn(
            'The last turn in this session was stopped before it finished.', printed_lines
        )

    @mock.patch('dandy.interfaces.cli.cli.session_name_for_request', return_value='Hello')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_save_failure_does_not_crash_the_turn(
        self, mock_turn: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self.cli.agent.history.add_message(role='user', text='hello')
        mock_turn.return_value = mock.MagicMock(text='answer')

        with (
            mock.patch.object(self.cli.session_store, 'save', side_effect=OSError('disk full')),
            mock.patch.object(tui.printer, 'error') as mock_error,
        ):
            succeeded = self.cli.process_agent_input('hello')

        self.assertTrue(succeeded)
        mock_error.assert_any_call(error='Could not save the session', description='disk full')

        log_content = error_log_path(self.temp_directory_path).read_text(encoding='utf-8')

        self.assertIn('session save', log_content)

    @mock.patch('dandy.interfaces.cli.cli.session_name_for_request', return_value='Broken Request')
    def test_errored_empty_history_turn_still_saves(self, _mock_naming: mock.MagicMock) -> None:
        def failing_turn(*_args: object, **_kwargs: object) -> None:
            self.cli.agent.last_turn_outcome = TURN_OUTCOME_ERROR
            message = 'boom before any message'

            raise RuntimeError(message)

        with (
            mock.patch(
                'dandy.application.agent.cli.cli_agent.CliAgent.turn', side_effect=failing_turn
            ),
            mock.patch.object(tui.printer, 'error'),
        ):
            self.cli.process_user_input('broken request')

        self.assertIsNotNone(self.cli.active_name)

        loaded = self.cli.session_store.load(self.cli.active_name)

        self.assertEqual(loaded.last_turn_outcome, TURN_OUTCOME_ERROR)
        self.assertEqual(len(loaded.messages), 0)

    @mock.patch(
        'dandy.application.agent.cli.cli_agent.CliAgent.turn', side_effect=RuntimeError('boom')
    )
    def test_failed_turn_flushes_the_flight_recorder(self, _mock_turn: mock.MagicMock) -> None:
        Recorder.flight_events.clear()
        self.addCleanup(Recorder.flight_events.clear)
        Recorder.add_event(
            Event(id='e1', object_name='Bot', callable_name='Process', type=EventType.FAILURE)
        )

        with mock.patch.object(tui.printer, 'error'):
            self.cli.process_user_input('do something')

        logs_path = Path(self.temp_directory_path, '.dandy', 'logs')
        flight_files = list(logs_path.glob('flight-*.json'))

        self.assertEqual(len(flight_files), 1)

        payload = json.loads(flight_files[0].read_text(encoding='utf-8'))

        self.assertEqual(payload['events'][0]['id'], 'e1')

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_run_in_session_without_name_runs_turn_in_the_latest_and_resaves(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        mock_turn.return_value = mock.MagicMock(text='answer')

        self.cli.run_in_session(None, 'And the database one too')

        self.assertEqual(self.cli.active_name, saved_name)
        self.assertEqual(mock_turn.call_args[0][0], 'And the database one too')
        continued_lines = [call.args[0] for call in mock_output.call_args_list]
        self.assertIn(f'Resumed session "{saved_name}".', continued_lines)
        self.assertFalse(any(line.startswith('Saved session') for line in continued_lines))
        self.assertEqual(self.cli.session_store.load(saved_name).last_request, 'Fix the login bug')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_run_in_session_by_row_number_runs_the_turn_in_that_session(
        self, mock_turn: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )
        _write_session_record(
            self.cli.session_store,
            '2026-11-02-10-00-newest',
            datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        )
        mock_turn.return_value = mock.MagicMock(text='answer')

        succeeded = self.cli.run_in_session('2', 'Keep going')

        self.assertTrue(succeeded)
        self.assertEqual(self.cli.active_name, '2026-11-01-10-00-oldest')
        self.assertEqual(mock_turn.call_args[0][0], 'Keep going')

    @mock.patch.object(tui.printer, 'error')
    def test_run_in_session_by_out_of_range_row_reports_error(
        self, mock_error: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )

        succeeded = self.cli.run_in_session('5', 'Keep going')

        self.assertFalse(succeeded)
        self.assertIn('row 5', mock_error.call_args.kwargs['description'])

    @mock.patch.object(tui.printer, 'error')
    def test_run_in_session_without_name_and_no_sessions_reports_error(
        self, mock_error: mock.MagicMock
    ) -> None:
        self.cli.run_in_session(None, 'Do something')

        mock_error.assert_called_once_with(
            error='No session to resume',
            description='There are no saved sessions for this project yet.',
        )

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.run_init_pass')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_init_command_runs_the_pass_and_reports_the_file(
        self,
        mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_run_init_pass: mock.MagicMock,
    ) -> None:
        (self.temp_directory_path / 'AGENTS.md').write_text('# Project', encoding='utf-8')
        mock_run_init_pass.return_value = 'Covers the project commands.'

        should_continue = self.cli.process_user_input('/init')

        self.assertTrue(should_continue)
        mock_run_init_pass.assert_called_once()
        mock_output.assert_any_call('Covers the project commands.')

        final_line = mock_output.call_args_list[-1][0][0]

        self.assertIn('Wrote AGENTS.md', final_line)
        self.assertIn('now part of the agent system prompt', final_line)

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.run_init_pass')
    @mock.patch.object(tui.printer, 'error')
    def test_init_command_reports_failure_when_no_file_was_written(
        self, mock_error: mock.MagicMock, mock_run_init_pass: mock.MagicMock
    ) -> None:
        mock_run_init_pass.return_value = None

        should_continue = self.cli.process_user_input('/init')

        self.assertTrue(should_continue)
        mock_run_init_pass.assert_called_once()
        mock_error.assert_called_once_with(
            error='Init failed', description='The agent did not write AGENTS.md.'
        )

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_new_command_starts_fresh_conversation(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        should_continue = self.cli.process_user_input('/new')

        self.assertTrue(should_continue)
        self.assertIsNone(self.cli.active_name)
        self.assertEqual(len(self.cli.agent.history), 0)
        self.assertIn('Started a new session!', mock_output.call_args[0][0])

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_new_command_with_name_pre_names_the_session(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self.cli.process_user_input('/new my work')

        self.assertEqual(self.cli.active_name, 'my work')
        self.assertIn('my work', mock_output.call_args[0][0])

        self._run_turn_with_history('Fix the login bug', mock_turn)

        self.assertTrue(self.cli.session_store._record_path('my work').is_file())

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_sessions_command_lists_saved_sessions(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        self.cli.process_user_input('/sessions')

        table = mock_output.call_args[0][0]
        self.assertIn(
            '**' + self.cli.session_store.display_name(self.cli.active_name) + '**', table
        )
        self.assertNotIn(self.cli.active_name, table)
        self.assertIn('| # | Session |', table)

    @mock.patch.object(tui.printer, 'output')
    def test_sessions_command_reports_empty_state(self, mock_output: mock.MagicMock) -> None:
        self.cli.process_user_input('/sessions')

        self.assertIn('No sessions', mock_output.call_args[0][0])

    @mock.patch.object(tui.printer, 'output')
    def test_sessions_table_is_numbered_with_the_newest_on_the_bottom(
        self, mock_output: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )
        _write_session_record(
            self.cli.session_store,
            '2026-11-02-10-00-newest',
            datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        )

        self.cli.process_user_input('/sessions')

        table = mock_output.call_args[0][0]
        self.assertEqual(mock_output.call_args.kwargs, {'expand_table_column': 1})
        self.assertIn('| # | Session | Updated |', table)
        oldest_ts = datetime(2026, 11, 1, 10, 0, tzinfo=UTC).astimezone().strftime('%Y-%m-%d %H:%M')
        newest_ts = datetime(2026, 11, 2, 10, 0, tzinfo=UTC).astimezone().strftime('%Y-%m-%d %H:%M')
        self.assertIn(f'| 2 | Oldest | {oldest_ts} |', table)
        self.assertIn(f'| 1 | Newest | {newest_ts} |', table)
        self.assertNotIn('2026-11-01-10-00-oldest', table)
        self.assertNotIn('2026-11-02-10-00-newest', table)
        self.assertLess(table.index('| 2 |'), table.index('| 1 |'))
        self.assertIn('`#1` (bottom row) is the newest', table)

    @mock.patch.object(tui.printer, 'output')
    def test_sessions_table_shows_only_the_thirty_most_recent(
        self, mock_output: mock.MagicMock
    ) -> None:
        for index in range(35):
            day = 1 + (index // 3)
            hour = 10 + (index % 3)
            _write_session_record(
                self.cli.session_store,
                f'2026-11-{day:02d}-{hour:02d}-00-session-{index:02d}',
                datetime(2026, 11, day, hour, 0, tzinfo=UTC),
            )

        self.cli.process_user_input('/sessions')

        table = mock_output.call_args[0][0]
        self.assertIn('Session 34', table)
        self.assertIn('Session 05', table)
        self.assertNotIn('Session 04', table)
        self.assertNotIn('Session 00', table)
        self.assertIn('30 most recent of 35', table)
        self.assertIn('/session-all', table)

    @mock.patch.object(tui.printer, 'output')
    def test_session_all_lists_every_saved_session(self, mock_output: mock.MagicMock) -> None:
        for index in range(35):
            day = 1 + (index // 3)
            hour = 10 + (index % 3)
            _write_session_record(
                self.cli.session_store,
                f'2026-11-{day:02d}-{hour:02d}-00-session-{index:02d}',
                datetime(2026, 11, day, hour, 0, tzinfo=UTC),
            )

        self.cli.process_user_input('/session-all')

        table = mock_output.call_args[0][0]
        self.assertIn('Session 00', table)
        self.assertIn('Session 34', table)
        self.assertNotIn('most recent of', table)

    @mock.patch.object(tui.printer, 'output')
    def test_session_all_short_form_lists_every_saved_session(
        self, mock_output: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )

        self.cli.process_user_input('/a')

        table = mock_output.call_args[0][0]
        self.assertIn('Oldest', table)

    @mock.patch.object(tui.printer, 'output')
    def test_session_all_with_row_resumes_that_session(self, mock_output: mock.MagicMock) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )
        _write_session_record(
            self.cli.session_store,
            '2026-11-02-10-00-newest',
            datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        )

        with mock.patch.object(self.cli.agent, 'load_session'):
            self.cli.process_user_input('/session-all 2')

        self.assertEqual(self.cli.active_name, '2026-11-01-10-00-oldest')
        self.assertIn('Resumed session', mock_output.call_args[0][0])

    @mock.patch.object(tui.printer, 'output')
    def test_resume_by_row_number_loads_that_session(self, mock_output: mock.MagicMock) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )
        _write_session_record(
            self.cli.session_store,
            '2026-11-02-10-00-newest',
            datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        )

        with mock.patch.object(self.cli.agent, 'load_session'):
            self.cli.process_user_input('/r 1')

        self.assertEqual(self.cli.active_name, '2026-11-02-10-00-newest')

        with mock.patch.object(self.cli.agent, 'load_session'):
            self.cli.process_user_input('/r 2')

        self.assertEqual(self.cli.active_name, '2026-11-01-10-00-oldest')

    @mock.patch.object(tui.printer, 'output')
    def test_sessions_short_form_by_row_number_loads_that_session(
        self, mock_output: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-02-10-00-newest',
            datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        )

        with mock.patch.object(self.cli.agent, 'load_session'):
            self.cli.process_user_input('/s 1')

        self.assertEqual(self.cli.active_name, '2026-11-02-10-00-newest')

    @mock.patch.object(tui.printer, 'error')
    def test_resume_out_of_range_row_reports_error_and_keeps_active_session(
        self, mock_error: mock.MagicMock
    ) -> None:
        _write_session_record(
            self.cli.session_store,
            '2026-11-01-10-00-oldest',
            datetime(2026, 11, 1, 10, 0, tzinfo=UTC),
        )
        self.cli.process_user_input('/r 1')
        active_name = self.cli.active_name

        self.cli.process_user_input('/r 99')

        self.assertEqual(self.cli.active_name, active_name)
        description = mock_error.call_args.kwargs['description']
        self.assertIn('row 99', description)
        self.assertIn(active_name, description)

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_resume_command_loads_the_session(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        self.cli.agent.clear()

        with mock.patch.object(self.cli.agent, 'load_session') as mock_load_session:
            self.cli.process_user_input(f'/resume {saved_name}')

        self.assertEqual(self.cli.active_name, saved_name)

        loaded_session = mock_load_session.call_args[0][0]
        self.assertEqual(loaded_session.last_request, 'Fix the login bug')
        self.assertIn('Resumed session', mock_output.call_args[0][0])

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'error')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_resume_unknown_session_lists_available(
        self, mock_turn: mock.MagicMock, mock_error: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        active_name = self.cli.active_name

        self.cli.process_user_input('/resume does-not-exist')

        self.assertEqual(self.cli.active_name, active_name)
        description = mock_error.call_args.kwargs['description']
        self.assertIn('does-not-exist', description)
        self.assertIn(self.cli.session_store.latest(), description)

    @mock.patch.object(tui.printer, 'error')
    def test_resume_without_name_and_no_sessions_reports_error(
        self, mock_error: mock.MagicMock
    ) -> None:
        self.cli.process_user_input('/resume')

        mock_error.assert_called_once_with(
            error='No session to resume',
            description='There are no saved sessions for this project yet.',
        )

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_resume_without_name_loads_the_latest_session(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        self.cli.agent.clear()

        with mock.patch.object(self.cli.agent, 'load_session') as mock_load_session:
            self.cli.process_user_input('/resume')

        self.assertEqual(self.cli.active_name, saved_name)

        loaded_session = mock_load_session.call_args[0][0]
        self.assertEqual(loaded_session.last_request, 'Fix the login bug')
        self.assertIn(f'Resumed session "{saved_name}"', mock_output.call_args[0][0])

    @mock.patch(
        'dandy.interfaces.cli.cli.session_name_for_request',
        return_value='Fixing The Broken Login Flow',
    )
    @mock.patch.object(tui.printer, 'output')
    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_delete_command_removes_and_unbinds_active_session(
        self, mock_turn: mock.MagicMock, mock_output: mock.MagicMock, _mock_naming: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        self.cli.process_user_input(f'/delete {saved_name}')

        self.assertFalse(self.cli.session_store._record_path(saved_name).is_file())
        self.assertIsNone(self.cli.active_name)
        self.assertIn('Deleted session', mock_output.call_args[0][0])

    @mock.patch.object(tui.printer, 'error')
    def test_delete_unknown_session_lists_available(self, mock_error: mock.MagicMock) -> None:
        self.cli.session_store.save('keeper', _make_agent_session('hello'))

        self.cli.process_user_input('/delete nope')

        self.assertIn('keeper', mock_error.call_args.kwargs['description'])

    @mock.patch.object(tui.printer, 'error')
    def test_process_command_unknown_reports_error(self, mock_error: mock.MagicMock) -> None:
        should_continue = self.cli.process_user_input('/nope')

        self.assertTrue(should_continue)
        mock_error.assert_called_once()

        description = mock_error.call_args.kwargs['description']
        for choice in (
            '/init (or /i)',
            '/new (or /n)',
            '/sessions (or /s)',
            '/session-all (or /a)',
            '/resume (or /r)',
            '/delete (or /d)',
            '/quit (or /q)',
            '/exit',
        ):
            self.assertIn(choice, description)

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.run_init_pass')
    @mock.patch.object(tui.printer, 'bold_green_divider')
    @mock.patch.object(tui.printer, 'output')
    def test_init_short_form_runs_the_pass(
        self,
        mock_output: mock.MagicMock,
        _mock_green_divider: mock.MagicMock,
        mock_run_init_pass: mock.MagicMock,
    ) -> None:
        (self.temp_directory_path / 'AGENTS.md').write_text('# Project', encoding='utf-8')
        mock_run_init_pass.return_value = 'Covers the project commands.'

        should_continue = self.cli.process_user_input('/i')

        self.assertTrue(should_continue)
        mock_run_init_pass.assert_called_once()
        mock_output.assert_any_call('Covers the project commands.')

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'output')
    def test_new_short_form_starts_fresh_conversation(
        self, mock_output: mock.MagicMock, mock_turn: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        should_continue = self.cli.process_user_input('/n')

        self.assertTrue(should_continue)
        self.assertIsNone(self.cli.active_name)
        self.assertEqual(len(self.cli.agent.history), 0)
        self.assertIn('Started a new session!', mock_output.call_args[0][0])

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'output')
    def test_sessions_short_form_lists_saved_sessions(
        self, mock_output: mock.MagicMock, mock_turn: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)

        self.cli.process_user_input('/s')

        table = mock_output.call_args[0][0]
        self.assertIn(
            '**' + self.cli.session_store.display_name(self.cli.active_name) + '**', table
        )
        self.assertIn('| # | Session |', table)

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'output')
    def test_sessions_short_form_with_name_resumes_the_session(
        self, mock_output: mock.MagicMock, mock_turn: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        self.cli.agent.clear()

        with mock.patch.object(self.cli.agent, 'load_session') as mock_load_session:
            self.cli.process_user_input(f'/s {saved_name}')

        self.assertEqual(self.cli.active_name, saved_name)

        loaded_session = mock_load_session.call_args[0][0]
        self.assertEqual(loaded_session.last_request, 'Fix the login bug')
        self.assertIn('Resumed session', mock_output.call_args[0][0])

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    @mock.patch.object(tui.printer, 'error')
    def test_sessions_short_form_with_unknown_name_reports_error(
        self, mock_error: mock.MagicMock, mock_turn: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        active_name = self.cli.active_name

        self.cli.process_user_input('/s does-not-exist')

        self.assertEqual(self.cli.active_name, active_name)
        self.assertIn('does-not-exist', mock_error.call_args.kwargs['description'])

    @mock.patch.object(tui.printer, 'output')
    def test_delete_short_form_removes_the_session(self, mock_output: mock.MagicMock) -> None:
        self.cli.session_store.save('keeper', _make_agent_session('hello'))

        self.cli.process_user_input('/d keeper')

        self.assertFalse(self.cli.session_store._record_path('keeper').is_file())
        self.assertIn('Deleted session', mock_output.call_args[0][0])

    @mock.patch.object(tui, 'get_user_input', return_value='/q')
    def test_run_exits_on_quit_short_command(self, mock_get_user_input: mock.MagicMock) -> None:
        self.cli.run()

        mock_get_user_input.assert_called_once_with()

    @mock.patch.object(tui, 'get_user_input', return_value=None)
    def test_run_with_new_name_pre_names_the_conversation(
        self, mock_get_user_input: mock.MagicMock
    ) -> None:
        self.cli.run(new_name='my work')

        self.assertEqual(self.cli.active_name, 'my work')
        mock_get_user_input.assert_called_once_with()

    @mock.patch('dandy.application.agent.cli.cli_agent.CliAgent.turn')
    def test_run_in_session_runs_one_turn_in_the_named_session(
        self, mock_turn: mock.MagicMock
    ) -> None:
        self._run_turn_with_history('Fix the login bug', mock_turn)
        saved_name = self.cli.active_name

        self.cli.agent.clear()

        succeeded = self.cli.run_in_session(saved_name, 'Keep going')

        self.assertTrue(succeeded)
        self.assertEqual(self.cli.active_name, saved_name)
        self.assertEqual(mock_turn.call_args[0][0], 'Keep going')

    @mock.patch.object(tui.printer, 'error')
    def test_run_in_session_reports_unknown_session(self, mock_error: mock.MagicMock) -> None:
        succeeded = self.cli.run_in_session('does-not-exist', 'Keep going')

        self.assertFalse(succeeded)
        self.assertIn('does-not-exist', mock_error.call_args.kwargs['description'])

    @mock.patch.object(tui.printer, 'output')
    def test_run_sessions_list_prints_the_table_and_succeeds(
        self, mock_output: mock.MagicMock
    ) -> None:
        self.cli.session_store.save('keeper', _make_agent_session('hello'))

        self.assertTrue(self.cli.run_sessions_list())
        self.assertIn('Keeper', mock_output.call_args[0][0])

    @mock.patch.object(tui.printer, 'output')
    def test_run_delete_removes_the_session_and_succeeds(self, mock_output: mock.MagicMock) -> None:
        self.cli.session_store.save('keeper', _make_agent_session('hello'))

        self.assertTrue(self.cli.run_delete('keeper'))
        self.assertFalse(self.cli.session_store._record_path('keeper').is_file())
        self.assertIn('Deleted session', mock_output.call_args[0][0])

    @mock.patch.object(tui.printer, 'error')
    def test_run_delete_reports_unknown_session(self, mock_error: mock.MagicMock) -> None:
        self.assertFalse(self.cli.run_delete('nope'))
        self.assertIn('nope', mock_error.call_args.kwargs['description'])


class TestSessionBannerLine(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.store = SessionStore(Path(self.temp_directory_context.name) / 'sessions')

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_banner_line_empty_state(self) -> None:
        line = session_banner_line(self.store)

        self.assertEqual(line, 'none yet - the first turn is saved automatically')

    def test_banner_line_with_sessions(self) -> None:
        self.store.save('2026-10-31-fix-the-login-bug', _make_agent_session('Fix the login bug'))

        line = session_banner_line(self.store)

        self.assertIn('1 saved, latest: 2026-10-31-fix-the-login-bug', line)
        self.assertIn('resume with /r', line)


class TestCliQuestionWiring(TestCase):
    def setUp(self) -> None:
        _isolate_cli_globals(self)
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

        self.cli = _construct_cli()

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @staticmethod
    def _wait_until(condition: Callable[[], bool], timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout

        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError
            time.sleep(0.01)

    @mock.patch.object(tui.printer, 'run_timed_task')
    def test_process_agent_input_passes_the_question_gate_and_handler(
        self, mock_run_timed_task: mock.MagicMock
    ) -> None:
        mock_run_timed_task.return_value = mock.MagicMock(text='answer')

        self.cli.process_user_input('do something')

        self.assertIs(mock_run_timed_task.call_args.kwargs['question_gate'], question_gate)
        self.assertIsNotNone(mock_run_timed_task.call_args.kwargs['question_handler'])

    def test_agent_carries_a_question_tool_with_an_ask_user(self) -> None:
        question_tools = [tool for tool in self.cli.agent.tools if isinstance(tool, QuestionTool)]

        self.assertEqual(len(question_tools), 1)
        self.assertIsNotNone(question_tools[0].ask_user)

    def test_ask_user_blocks_until_the_gate_delivers_an_answer(self) -> None:
        gate = QuestionGate()

        with mock.patch('dandy.interfaces.cli.cli.question_gate', new=gate):
            answers: list[str] = []

            def worker() -> None:
                answers.append(DandyCli._ask_user('Which color?', ['red', 'blue']))

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()

            self._wait_until(lambda: gate.pending is not None)

            gate.deliver('blue')
            thread.join(timeout=2)

        self.assertEqual(answers, ['blue'])
        self.assertIsNone(gate.pending)


class TestDandyCliSkillLoading(TestCase):
    def setUp(self) -> None:
        _isolate_cli_globals(self)
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @staticmethod
    def _file_skill(
        name: str, prompt: str, active: bool = True, description: str = ''
    ) -> BaseSkill:
        skill = BaseSkill(active=active)
        skill.name = name
        skill.description = description
        skill.prompt = prompt
        skill.tools = []
        return skill

    def test_loaded_skills_are_registered_with_the_agent(self) -> None:
        skills = [
            self._file_skill('alpha', 'Always do alpha things.', description='Alpha help.'),
            self._file_skill('beta', 'Do beta things.', active=False, description='Beta help.'),
        ]

        with (
            mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=(skills, [])),
            mock.patch.object(tui.printer, 'welcome'),
        ):
            cli = DandyCli()

        self.assertEqual([skill.name for skill in cli.agent.skills], ['alpha', 'beta'])

        section = cli.agent.bot.llm.skills.system_prompt_section()
        self.assertIn('Alpha help.', section)
        self.assertIn('Beta help.', section)
        self.assertNotIn('Always do alpha things.', section)
        self.assertIn('activate_skill', cli.agent.bot.llm.skills.all_tool_names())

    def test_skill_issues_print_a_notice(self) -> None:
        skills = [self._file_skill('alpha', 'Do alpha.', description='Alpha help.')]
        issues = ['/bad/SKILL.md: missing frontmatter closing "---" fence']

        with (
            mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=(skills, issues)),
            mock.patch.object(tui.printer, 'welcome'),
            mock.patch.object(tui.printer, 'error') as mock_error,
        ):
            cli = DandyCli()

        mock_error.assert_called_once_with(error='Skill skipped', description=issues[0])
        self.assertEqual([skill.name for skill in cli.agent.skills], ['alpha'])

    def test_no_skills_registers_nothing(self) -> None:
        with (
            mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])),
            mock.patch.object(tui.printer, 'welcome'),
        ):
            cli = DandyCli()

        self.assertEqual(cli.agent.skills, [])
        self.assertEqual(cli.agent.bot.llm.skills.system_prompt_section(), '')
        self.assertEqual(cli.agent.bot.llm.skills.all_tool_names(), set())

    def test_the_builtin_cli_usage_skill_is_registered(self) -> None:
        with (
            mock.patch('pathlib.Path.home', return_value=self.temp_directory_path / 'home'),
            mock.patch.object(tui.printer, 'welcome'),
        ):
            cli = DandyCli()

        builtin = next(skill for skill in cli.agent.skills if skill.name == 'dandy_cli')

        self.assertFalse(builtin.active)
        self.assertTrue(builtin.description)
        self.assertIn('activate_skill', cli.agent.bot.llm.skills.all_tool_names())
