import sys
from pathlib import Path

from dandy.application.agent.attachments import detect_attachment_paths, prepare_turn_attachments
from dandy.application.agent.cli.cli_agent import CliAgent
from dandy.application.agent.cli.intelligence.bots.session_naming_bot import SessionNamingBot
from dandy.application.agent.exceptions import AgentExternalError
from dandy.application.agent.intel import (
    TURN_OUTCOME_ERROR,
    TURN_OUTCOME_STOPPED,
    AgentSession,
    SessionRecord,
)
from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.application.skill.loader import load_cli_skills
from dandy.infrastructure.recorder.flight import arm_flight_recording, save_flight_recording
from dandy.interfaces.cli.commands import command_choices, resolve
from dandy.interfaces.cli.error_log import log_cli_error
from dandy.interfaces.cli.tui.input_history import INPUT_HISTORY_FILE_NAME
from dandy.interfaces.cli.tui.tui import tui
from dandy.interfaces.cli.webview import open_webview
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import AGENTS_MD_FILE_NAME, DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.interaction import context_inbox, question_gate
from dandy.shared.settings import settings

# Tool name to (path argument, action) for the tools whose calls show up in the
# file sections the CLI prints below the final answer.
# How many of the most recent sessions /sessions shows before suggesting
# /session-all.
SESSION_TABLE_ROW_LIMIT = 30

FILE_TOOL_ACTIONS = {
    'write_file': ('file_path', 'added'),
    'edit_file': ('file_path', 'modified'),
    'delete_file': ('file_path', 'removed'),
    'create_directory': ('directory_path', 'added'),
}


def session_name_for_request(naming_bot: SessionNamingBot, request_text: str) -> str:
    try:
        naming_bot.reset()
        intel = naming_bot.process(request_text)
    except Exception as error:
        log_cli_error(session.project_base_path, 'session naming', error)
        return request_text

    name = intel.name.strip()

    return name or request_text


class DandyCli:
    def __init__(self) -> None:
        arm_flight_recording()

        skills, skill_issues = load_cli_skills(session.project_base_path)
        self.agent = CliAgent(ask_user=self._ask_user, skills=skills)
        self.session_naming_bot = SessionNamingBot()
        self.verbose_callback = DandyCli._emit_verbose if DandyCli._is_debug_enabled() else None
        self.session_store = SessionStore.for_project(session.project_base_path)
        tui.live_zone.history.attach_storage(
            Path(session.project_base_path, DANDY_LOCAL_DIRECTORY_NAME, INPUT_HISTORY_FILE_NAME)
        )
        self.active_name: str | None = None
        self.last_turn_succeeded: bool = True
        self.request_queue: list[str] = []

        for issue in skill_issues:
            tui.printer.error(error='Skill skipped', description=issue)

    @staticmethod
    def _is_debug_enabled() -> bool:
        """Whether settings DEBUG enables verbose tracing of the agent loop."""
        return bool(getattr(settings, 'DEBUG', False))

    @staticmethod
    def _emit_verbose(message: str) -> None:
        tui.printer.scroll_line(f'   ↳ {message}')

    @staticmethod
    def _ask_user(question: str, choices: list[str], question_total: int | None) -> str:
        """Block the agent until the user answers its question (stop-safe)."""
        return question_gate.ask(question, choices, stop_signal, total=question_total)

    @staticmethod
    def _prompt_question(
        question: str, choices: list[str], index: int, question_total: int | None
    ) -> str | None:
        """The UI side of an agent question: one prompt on the main thread.

        Only the plain (no live zone) render loop needs this: with a live zone the
        loop prints the question itself and reads the answer from the zone's row.
        """
        return tui.get_user_input(
            question=question, choices=choices, index=index, total=question_total
        )

    def _queue_request(self, text: str) -> None:
        """Route a submission typed while a turn runs.

        Every submission keeps its place in the request queue so the order
        typed is the order run. Plain text is also posted to the context
        inbox, which the running tool loop appends to the conversation at its
        next round boundary; a queue entry the turn already consumed is
        skipped when the queue drains, and one it never reached runs as a
        request of its own.
        """
        self.request_queue.append(text)

        if text.startswith('/'):
            tui.live_zone.badge_queued()

            return

        context_inbox.post(text)
        preview = ' '.join(text.split())[:80]
        tui.printer.scroll_line(f'⚡ Added to the running turn: {preview}')

    def process_user_input(self, user_input: str) -> bool:
        """Process one user input, returning False to stop the loop.

        The outcome of an agent turn is recorded on ``last_turn_succeeded``;
        one-shot mode uses it to set the process exit code without changing
        the REPL behavior of continuing after a failed turn.
        """
        if user_input.startswith('/'):
            return self.process_command(user_input)

        self.last_turn_succeeded = self.process_agent_input(user_input)
        return True

    def process_command(self, user_input: str) -> bool:
        parts = user_input.split(' ', 1)
        command_word = parts[0][1:].lower()
        argument = parts[1].strip() if len(parts) > 1 else ''

        command = resolve(command_word)

        if command is None:
            if command_word == 'exit':
                return False

            tui.printer.error(
                error='Unknown command',
                description=f'"{command_word}" is not a valid command. Try {command_choices()}.',
            )
            return True

        if command.name == 'quit':
            return False

        if command.name == 'paste':
            return self._process_paste()

        handlers = {
            'init': (self._process_init, ()),
            'new': (self._process_new, (argument,)),
            'sessions': (self._process_sessions, (argument,)),
            'session-all': (self._process_session_all, (argument,)),
            'resume': (self._process_resume, (argument,)),
            'delete': (self._process_delete, (argument,)),
            'webview': (self._process_webview, ()),
        }

        handler, handler_arguments = handlers[command.name]
        return handler(*handler_arguments)

    def _process_webview(self) -> bool:
        self.run_webview()

        return True

    def run_webview(self) -> bool:
        """Refresh .dandy/dandy.html and open the folder browser in a browser."""
        try:
            webview_path = open_webview(session.project_base_path)
        except OSError as error:
            log_cli_error(
                session.project_base_path, 'webview', error, session_name=self.active_name
            )
            tui.printer.error(error='Could not open the webview', description=str(error))
            return False

        tui.printer.output(f'Opened the .dandy folder browser at {webview_path}')

        return True

    def _process_paste(self) -> bool:
        tui.printer.output('Paste multi-line text, then press Ctrl-D to send it.')

        tui.live_zone.suspend_for_stdin()

        try:
            text = ''.join(list(sys.stdin)).strip()
        except KeyboardInterrupt:
            tui.printer.output('Paste cancelled.')
            return True
        finally:
            tui.live_zone.resume_after_stdin()

        if not text:
            tui.printer.output('Nothing was pasted; the input was discarded.')
            return True

        self.last_turn_succeeded = self.process_agent_input(text)
        return True

    def _process_init(self) -> bool:
        self.run_init()

        return True

    def _process_new(self, name: str) -> bool:
        self.agent.clear()
        self.active_name = name or None

        if name:
            tui.printer.output(f'Started a new session! It will be saved as "{name}".')
        else:
            tui.printer.output('Started a new session!')

        return True

    def _process_sessions(self, name: str) -> bool:
        if name:
            return self._process_resume(name)

        self.print_sessions()

        return True

    def _process_session_all(self, name: str) -> bool:
        if name:
            return self._process_resume(name)

        self.print_sessions(show_all=True)

        return True

    def _session_row(self, number: int, record: SessionRecord) -> str:
        name = f'**{record.name}**' if record.name == self.active_name else record.name
        outcome = record.session.last_turn_outcome

        if outcome == TURN_OUTCOME_ERROR:
            name = f'{name} (error)'
        elif outcome == TURN_OUTCOME_STOPPED:
            name = f'{name} (stopped)'

        return f'| {number} | {name} |'

    def resolve_session_selection(self, selection: str) -> str | None:
        """Resolve a typed row number or session name, printing the error and None on a miss."""
        try:
            return self.session_store.resolve_selection(selection)
        except AgentExternalError as error:
            tui.printer.error(error='Could not resume session', description=str(error))
            return None

    def _process_resume(self, selection: str) -> bool:
        if not selection:
            self.load_latest_session()
            return True

        name = self.resolve_session_selection(selection)

        if name is None:
            return True

        self.load_named_session(name)

        return True

    def load_named_session(self, name: str) -> bool:
        """Load a saved session into the agent, returning whether it succeeded.

        Shared by the /resume (and /s <name>) command and by one-shot mode,
        which uses the return value as the process exit code.
        """
        try:
            agent_session = self.session_store.load(name)
        except AgentExternalError as error:
            tui.printer.error(error='Could not resume session', description=str(error))
            return False

        self.agent.load_session(agent_session)
        self.active_name = name
        tui.printer.output(f'Resumed session "{name}".')
        self._print_last_turn_notice(agent_session)

        return True

    @staticmethod
    def _print_last_turn_notice(agent_session: AgentSession) -> None:
        """Tell the user how the resumed session's last turn ended."""
        if agent_session.last_turn_outcome == TURN_OUTCOME_ERROR:
            error = agent_session.last_error
            description = (
                f'{error.error_type}: {error.message}' if error else 'The last turn failed.'
            )
            tui.printer.error(error='Last turn failed', description=description)
        elif agent_session.last_turn_outcome == TURN_OUTCOME_STOPPED:
            tui.printer.output('The last turn in this session was stopped before it finished.')

    def load_latest_session(self) -> bool:
        """Load the project's most recently saved session into the agent, if any."""
        latest_name = self.session_store.latest()

        if latest_name is None:
            tui.printer.error(
                error='No session to resume',
                description='There are no saved sessions for this project yet.',
            )
            return False

        return self.load_named_session(latest_name)

    def _process_delete(self, name: str) -> bool:
        if not name:
            tui.printer.error(error='Usage', description='/delete <name>')
            return True

        self.run_delete(name)

        return True

    def run_sessions_list(self) -> bool:
        """Print the saved-sessions table; the one-shot listing always succeeds."""
        self.print_sessions()

        return True

    def print_sessions(self, show_all: bool = False) -> None:
        records = self.session_store.list_sessions()

        if not records:
            tui.printer.output('No sessions saved yet. The first turn saves this conversation.')
            return

        oldest_first = sorted(records, key=lambda record: record.updated_at)
        resume_hint = (
            '\n\nResume one with `/r <row>` or its name — the newest is on the bottom row.'
        )

        if show_all:
            start_number = 1
            footer = resume_hint
        else:
            shown = len(oldest_first[-SESSION_TABLE_ROW_LIMIT:])
            start_number = len(oldest_first) - shown + 1
            footer = (
                f'\n\nShowing the {shown} most recent of {len(oldest_first)} sessions — '
                'use /session-all for every one.'
                if shown < len(oldest_first)
                else ''
            ) + resume_hint

        table = (
            '| # | Session |\n'
            '|---|---|\n'
            + '\n'.join(
                self._session_row(number, record)
                for number, record in zip(
                    range(start_number, len(oldest_first) + 1),
                    oldest_first[start_number - 1 :],
                    strict=True,
                )
            )
            + footer
        )

        tui.printer.output(table)

    def run_in_session(self, selection: str | None, request: str) -> bool:
        """Resume a saved session (the latest if no name) and run one turn inside it.

        `selection` is a row number from the /s table or a session name.
        """
        if selection is None:
            if not self.load_latest_session():
                return False
        else:
            name = self.resolve_session_selection(selection)

            if name is None:
                return False

            if not self.load_named_session(name):
                return False

        self.process_user_input(request)

        return self.last_turn_succeeded

    def run_new_one_shot(self, name: str | None, request: str) -> bool:
        """Start a fresh (optionally pre-named) conversation and run one turn."""
        self._process_new(name or '')
        self.process_user_input(request)

        return self.last_turn_succeeded

    def run_delete(self, name: str) -> bool:
        """Delete a saved session, returning whether it succeeded (one-shot mode)."""
        try:
            self.session_store.delete(name)
        except AgentExternalError as error:
            tui.printer.error(error='Could not delete session', description=str(error))
            return False

        if self.active_name == name:
            self.active_name = None

        tui.printer.output(f'Deleted session "{name}".')

        return True

    def process_agent_input(self, user_input: str) -> bool:
        stop_signal.clear()

        succeeded = True
        file_actions: dict[str, str] = {}

        def record_tool_call(name: str, arguments: dict[str, object]) -> None:
            entry = FILE_TOOL_ACTIONS.get(name)

            if entry is None:
                return

            param, action = entry
            path = arguments.get(param)

            if isinstance(path, str) and path:
                file_actions[path] = action

        text, attachment_paths = detect_attachment_paths(user_input, session.project_base_path)
        attachments, attachment_issues = prepare_turn_attachments(
            attachment_paths, session.project_base_path
        )

        for attachment in attachments:
            if attachment.kind == 'project_file':
                tui.printer.output(
                    f'Saved "{attachment.source_path.name}" to {attachment.delivery_path}'
                )
            else:
                tui.printer.output(f'Attached "{attachment.source_path.name}" ({attachment.kind})')

        for issue in attachment_issues:
            tui.printer.error(error='Attachment failed', description=issue)

        question_gate.begin()

        try:
            result_intel = tui.printer.run_timed_task(
                task=text[:80],
                work=lambda update: self.agent.turn(
                    text,
                    progress_callback=update,
                    verbose_callback=self.verbose_callback,
                    tool_call_callback=record_tool_call,
                    attachments=attachments,
                ),
                stop_signal=stop_signal,
                question_gate=question_gate,
                question_handler=self._prompt_question,
                on_submit=self._queue_request,
            )
        except RunStoppedError:
            tui.printer.output('Run stopped.')
            succeeded = False
        except Exception as error:
            log_cli_error(
                session.project_base_path,
                'agent turn',
                error,
                session_name=self.active_name,
                turn_number=self.agent.turn_count,
            )
            save_flight_recording(
                session.project_base_path, self.active_name, f'turn-{self.agent.turn_count}'
            )
            tui.printer.error(error='Dandy ran into an error', description=str(error))
            succeeded = False
        else:
            added_files = [path for path, action in file_actions.items() if action == 'added']
            modified_files = [path for path, action in file_actions.items() if action == 'modified']
            removed_files = [path for path, action in file_actions.items() if action == 'removed']

            tui.printer.bold_green_divider()
            tui.printer.output(result_intel.text)
            tui.printer.file_change_sections(added_files, modified_files, removed_files)
        finally:
            try:
                self._save_session_after_turn(user_input)
            except Exception as error:
                log_cli_error(
                    session.project_base_path,
                    'session save',
                    error,
                    session_name=self.active_name,
                    turn_number=self.agent.turn_count,
                )
                tui.printer.error(error='Could not save the session', description=str(error))

        return succeeded

    def run_init(self) -> bool:
        """Run the AGENTS.md generation pass, returning whether it succeeded.

        Used by the /init command and by one-shot mode; the outcome doubles as
        the one-shot process exit code.
        """
        stop_signal.clear()

        try:
            summary = tui.printer.run_timed_task(
                task=f'{AGENTS_MD_FILE_NAME} for {session.project_base_path}',
                work=lambda update: self.agent.run_init_pass(
                    progress_callback=update, verbose_callback=self.verbose_callback
                ),
                stop_signal=stop_signal,
                on_submit=self._queue_request,
            )
        except RunStoppedError:
            tui.printer.output('Run stopped.')
            return False
        except Exception as error:
            log_cli_error(session.project_base_path, 'init', error, session_name=self.active_name)
            save_flight_recording(session.project_base_path, self.active_name, 'init')
            tui.printer.error(error='Init failed', description=str(error))
            return False

        if summary is None:
            tui.printer.error(
                error='Init failed', description=f'The agent did not write {AGENTS_MD_FILE_NAME}.'
            )
            return False

        tui.printer.bold_green_divider()
        tui.printer.output(summary)
        tui.printer.output(
            f'Wrote {AGENTS_MD_FILE_NAME} ({session.agents_md_path.stat().st_size} bytes); '
            'it is now part of the agent system prompt.'
        )

        return True

    def _save_session_after_turn(self, user_input: str) -> None:
        if len(self.agent.history) == 0 and self.agent.last_turn_outcome != TURN_OUTCOME_ERROR:
            return

        if self.active_name is None:
            self.active_name = self.session_store.new_name(
                session_name_for_request(self.session_naming_bot, user_input)
            )

        self.session_store.save(self.active_name, self.agent.save_session())

    def run(self, new_name: str | None = None) -> None:
        if new_name is not None:
            self.agent.clear()
            self.active_name = new_name or None

        zone = tui.live_zone

        tui.printer.welcome()
        zone.enter()

        try:
            while True:
                user_input = zone.read_line() if zone.is_active else tui.get_user_input()

                if user_input is None:
                    break

                if not self.process_user_input(user_input):
                    break

                if not self._drain_request_queue():
                    break
        except KeyboardInterrupt:
            pass
        finally:
            stop_signal.set()
            zone.exit()

        tui.printer.bold_green_divider()
        tui.printer.output('Bye')

    def _discard_pending_requests(self) -> None:
        """Drop queued and inboxed mid-turn requests after an explicit stop."""
        self.request_queue.clear()
        context_inbox.clear()
        tui.live_zone.clear_queued()

    def _drain_request_queue(self) -> bool:
        """Run every request typed while the last turn was running, in order.

        Inbox messages the turn never consumed (it ended before the next
        round boundary) fall back to running as requests of their own, so
        nothing typed mid-turn is lost; entries the turn already injected are
        skipped. Each text goes through the same input path as a typed message
        (so a `/command` is a command and a request is a full turn with session
        save and file sections), and any further requests typed while a drained
        turn runs are re-drained before the next iteration. If the user stopped
        a turn explicitly, pending requests are discarded rather than launched.
        """
        if stop_signal.is_set():
            self._discard_pending_requests()
            return True

        leftovers = context_inbox.drain()

        while self.request_queue:
            text = self.request_queue.pop(0)

            if text.startswith('/'):
                tui.live_zone.consume_queued()
            elif text in leftovers:
                leftovers.remove(text)
            else:
                continue

            if not self.process_user_input(text):
                return False

            if stop_signal.is_set():
                self._discard_pending_requests()
                return True

            leftovers.extend(context_inbox.drain())

        return True
