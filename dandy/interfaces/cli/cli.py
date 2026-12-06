import sys
from typing import Callable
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
from dandy.interfaces.cli.webview import WebviewServer, open_webview_url, serve_webview
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import AGENTS_MD_FILE_NAME, DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.interaction import question_gate
from dandy.shared.settings import settings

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
        # Declared best-effort path: session naming is cosmetic, so any failure
        # falls back to the request text instead of losing the turn.
        log_cli_error(session.project_base_path, 'session naming', error)
        return request_text

    name = intel.name.strip()

    return name or request_text


class DandyCli:
    def __init__(self) -> None:
        arm_flight_recording()

        skills, skill_issues = load_cli_skills(session.project_base_path)
        tui.printer.set_loaded_skills(session.project_base_path, skills)
        self.agent: CliAgent = CliAgent(ask_user=self._ask_user, skills=skills)
        tui.printer.set_mcp_service(self.agent.bot.llm.mcp)
        self.session_naming_bot: SessionNamingBot = SessionNamingBot()
        self.verbose_callback: Callable[[str], None] | None = (
            DandyCli._emit_verbose if DandyCli._is_debug_enabled() else None
        )
        self.session_store: SessionStore = SessionStore.for_project(session.project_base_path)
        tui.history.attach_storage(
            Path(session.project_base_path, DANDY_LOCAL_DIRECTORY_NAME, INPUT_HISTORY_FILE_NAME)
        )
        self.active_name: str | None = None
        self.last_turn_succeeded: bool = True
        self.webview_server: WebviewServer | None = None

        for issue in skill_issues:
            tui.printer.error(error='Skill skipped', description=issue)

        for issue in self.agent.mcp_issues:
            tui.printer.error(error='MCP server skipped', description=issue)

    @staticmethod
    def _is_debug_enabled() -> bool:
        """Whether settings DEBUG enables verbose tracing of the agent loop."""
        return bool(getattr(settings, 'DEBUG', False))

    @staticmethod
    def _emit_verbose(message: str) -> None:
        sys.stdout.write(f'\r   ↳ {message}\n')
        sys.stdout.flush()

    @staticmethod
    def _ask_user(question: str, choices: list[str]) -> str:
        """Block the agent until the user answers its question (stop-safe)."""
        return question_gate.ask(question, choices, stop_signal)

    @staticmethod
    def _prompt_question(question: str, choices: list[str]) -> str | None:
        """The UI side of an agent question: one prompt on the main thread."""
        return tui.get_user_input(question=question, choices=choices)

    def close(self) -> None:
        """Release runtime resources owned by this CLI instance."""
        try:
            self._stop_webview_server()
        finally:
            try:
                self.agent.close()
            finally:
                tui.printer.clear_loaded_skills()
                tui.printer.set_mcp_service(None)

    def process_user_input(self, user_input: str, *, one_shot: bool = False) -> bool:
        """Process one user input, returning False to stop the loop.

        The outcome of an agent turn is recorded on ``last_turn_succeeded``;
        one-shot mode uses it to set the process exit code without changing
        the REPL behavior of continuing after a failed turn.

        In one-shot mode a leading ``/`` only makes a command when its first
        word resolves through the command registry, so a request that merely
        starts with a path (``dandy "/src/app.py has a bug"``) reaches the
        agent instead of printing "Unknown command" and exiting 0. The REPL
        keeps reporting unknown commands so a typo gets the command list.
        """
        if user_input.startswith('/'):
            command_word = user_input.split(' ', 1)[0][1:].lower()
            if not one_shot or command_word == 'exit' or resolve(command_word) is not None:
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
            'mcp': (self._process_mcp, (argument,)),
            'webview': (self._process_webview, ()),
        }

        handler, handler_arguments = handlers[command.name]
        return handler(*handler_arguments)

    def _start_webview_server(self) -> str | None:
        if self.webview_server is not None and self.webview_server.url is not None:
            return self.webview_server.url

        server = WebviewServer(session.project_base_path)

        try:
            url = server.start()
        except OSError as error:
            log_cli_error(
                session.project_base_path, 'webview', error, session_name=self.active_name
            )
            return None

        self.webview_server = server
        return url

    def _stop_webview_server(self) -> None:
        if self.webview_server is not None:
            self.webview_server.stop()
            self.webview_server = None

    def _process_webview(self) -> bool:
        url = self._start_webview_server()

        if url is None:
            tui.printer.error(
                error='Could not open the webview',
                description='Failed to start the local webview server.',
            )
            return True

        try:
            open_webview_url(url)
        except OSError as error:
            log_cli_error(
                session.project_base_path, 'webview', error, session_name=self.active_name
            )
            tui.printer.error(error='Could not open the webview', description=str(error))
            return True

        tui.printer.output(f'Opened the .dandy webview at {url}')
        return True

    def run_webview(self) -> bool:
        """Serve the project's .dandy folder over localhost and open it in a browser."""
        try:
            serve_webview(
                session.project_base_path,
                on_ready=lambda url: tui.printer.output(
                    f'Serving the .dandy webview at {url} (press Ctrl+C to stop).'
                ),
            )
        except OSError as error:
            log_cli_error(
                session.project_base_path, 'webview', error, session_name=self.active_name
            )
            tui.printer.error(error='Could not open the webview', description=str(error))
            return False

        return True

    def _process_paste(self) -> bool:
        tui.printer.output('Paste multi-line text, then press Ctrl-D to send it.')

        try:
            text = sys.stdin.read().strip()
        except KeyboardInterrupt:
            tui.printer.output('Paste cancelled.')
            return True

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
        display = self.session_store.display_name(record.name)
        name = f'**{display}**' if record.name == self.active_name else display
        outcome = record.session.last_turn_outcome

        if outcome == TURN_OUTCOME_ERROR:
            name = f'{name} (error)'
        elif outcome == TURN_OUTCOME_STOPPED:
            name = f'{name} (stopped)'

        timestamp = record.updated_at.astimezone().strftime('%Y-%m-%d %H:%M')

        return f'| {number} | {name} | {timestamp} |'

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

    def _process_mcp(self, name: str) -> bool:
        self.print_mcp_status(name)

        return True

    def print_mcp_status(self, name: str = '') -> None:
        """Print the configured MCP servers, or activate one by name and report it."""
        service = self.agent.bot.llm.mcp

        if name:
            tui.printer.output(service.activate(name))
            return

        lines = service.status_lines()

        if not lines:
            tui.printer.output(
                'No MCP servers are configured. Add MCP_SERVERS to your settings file '
                'with a "command" (stdio server) or a "url" (remote server) per entry.'
            )
            return

        tui.printer.output('\n'.join(lines))

    def run_mcp(self, name: str | None, request: str) -> bool:
        """Activate one configured server, then run one turn with it when asked.

        The activation text (the server's own instructions plus its tool list) is
        prepended to the request so the model knows what it just gained; the
        server's tools reach the request array through the registry.
        """
        service = self.agent.bot.llm.mcp

        if name is None:
            self.print_mcp_status()

            return True

        activation = service.activate(name)

        if name not in service.connected_names:
            tui.printer.error(error='Could not connect MCP server', description=activation)
            return False

        tui.printer.output(activation)

        if not request:
            return True

        self.process_user_input(f'{activation}\n\n{request}', one_shot=True)

        return self.last_turn_succeeded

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
        newest_first = self.session_store.list_sessions()

        if not newest_first:
            tui.printer.output('No sessions saved yet. The first turn saves this conversation.')
            return

        visible = newest_first if show_all else newest_first[:SESSION_TABLE_ROW_LIMIT]
        numbered_oldest_first = list(reversed(list(enumerate(visible, start=1))))
        resume_hint = (
            '\n\nResume one with `/r <row>` or its name — `#1` (bottom row) is the newest.'
        )

        if show_all or len(visible) >= len(newest_first):
            footer = resume_hint
        else:
            footer = (
                f'\n\nShowing the {len(visible)} most recent of {len(newest_first)} sessions — '
                'use /session-all for every one.'
            ) + resume_hint

        table = (
            '| # | Session | Updated |\n'
            '|---|---|---|\n'
            + '\n'.join(
                self._session_row(number, record) for number, record in numbered_oldest_first
            )
            + footer
        )

        tui.printer.output(table, expand_table_column=1)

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

        self.process_user_input(request, one_shot=True)

        return self.last_turn_succeeded

    def run_new_one_shot(self, name: str | None, request: str) -> bool:
        """Start a fresh (optionally pre-named) conversation and run one turn."""
        self._process_new(name or '')
        self.process_user_input(request, one_shot=True)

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

    def _reset_stop_signal(self) -> None:
        """Clear the shared stop signal unless a previous turn is still running.

        The render loop joins its worker only briefly, so a stopped turn can
        still be alive writing into this agent's history. Clearing the signal
        would un-stop it and let two turns share one conversation, so the
        signal stays set and the new turn stops at its first checkpoint.
        """
        if tui.printer.wait_for_previous_run():
            stop_signal.clear()
        else:
            tui.printer.output(
                'The previous run is still finishing; this turn cannot start until it stops.'
            )

    def process_agent_input(self, user_input: str) -> bool:
        self._reset_stop_signal()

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
                tui.printer.notice(
                    f'Attached "{attachment.source_path.name}" as {attachment.delivery_path}'
                )
            else:
                tui.printer.notice(f'Attached "{attachment.source_path.name}" ({attachment.kind})')

        for issue in attachment_issues:
            tui.printer.event(
                f'{tui.printer.term.yellow}Not attached: {issue}{tui.printer.term.normal}'
            )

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
            )
        except RunStoppedError:
            tui.printer.output('Run stopped.')
            succeeded = False
        except Exception as error:
            # Declared CLI crash boundary for a failed turn: the agent turn
            # raises across every layer, so the turn logs, dumps the flight
            # recorder, and reports instead of dropping the REPL loop.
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
                # Declared best-effort path inside the turn's finally: a failed
                # save must never replace the turn's own outcome (success or
                # failure) with a save error, so it logs and reports only.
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
        self._reset_stop_signal()

        try:
            summary = tui.printer.run_timed_task(
                task=f'{AGENTS_MD_FILE_NAME} for {session.project_base_path}',
                work=lambda update: self.agent.run_init_pass(
                    progress_callback=update, verbose_callback=self.verbose_callback
                ),
                stop_signal=stop_signal,
            )
        except RunStoppedError:
            tui.printer.output('Run stopped.')
            return False
        except Exception as error:
            # Declared CLI crash boundary for the init pass: any failure logs,
            # dumps the flight recorder, reports, and returns False (exit 1).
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

        webview_url = self._start_webview_server()
        tui.printer.welcome(webview_url=webview_url)

        try:
            while True:
                user_input = tui.get_user_input()

                if user_input is None:
                    break

                if not self.process_user_input(user_input):
                    break
        except KeyboardInterrupt:
            print()
            tui.printer.blue_divider()
        finally:
            stop_signal.set()
            self.close()

        tui.printer.output('... Bye')
