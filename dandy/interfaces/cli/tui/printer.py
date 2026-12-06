import contextlib
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from time import perf_counter, sleep
from typing import TYPE_CHECKING, Callable, TypeVar

from blessed import Terminal

from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.domain.skill.skill import BaseSkill
from dandy.domain.tool.beat import StoryBeat
from dandy.interfaces.cli.tui.ascii import DANDY_ASCII
from dandy.interfaces.cli.tui.banner import (
    config_banner_line,
    format_verbose_duration,
    mcp_banner_line,
    project_dir_banner_line,
    session_banner_line,
    skills_banner_line,
    version_banner_line,
)
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.markdown import MarkdownRenderer
from dandy.interfaces.cli.tui.notify import desktop_notify
from dandy.interfaces.cli.tui.story_progress import StoryProgress
from dandy.interfaces.cli.tui.text import linkify_file_paths
from dandy.shared.cancellation import StopSignal
from dandy.shared.interaction import QuestionGate

if TYPE_CHECKING:
    from dandy.application.mcp.service import McpService

T = TypeVar('T')

_OUTPUT_LINE_DELAY_SECONDS = 0.02
_OUTPUT_MAX_TOTAL_DELAY_SECONDS = 0.5
_WORKER_JOIN_TIMEOUT_SECONDS = 1.0
_PREVIOUS_RUN_GRACE_SECONDS = 5.0


class Printer:
    """Everything the CLI prints, plus the render loop that drives a running task."""

    def __init__(self, terminal: Terminal) -> None:
        self.term: Terminal = terminal
        self.markdown_renderer: MarkdownRenderer = MarkdownRenderer(terminal)
        self._cached_skills: tuple[Path, tuple[BaseSkill, ...]] | None = None
        self._mcp_service: McpService | None = None
        self._worker_thread: threading.Thread | None = None

    def set_loaded_skills(self, project_base_path: Path, skills: Sequence[BaseSkill]) -> None:
        """Cache startup skills so `welcome()` avoids re-scanning disk."""
        self._cached_skills = (project_base_path, tuple(skills))

    def set_mcp_service(self, service: 'McpService | None') -> None:
        """Point the welcome banner's MCP line at the agent's server registry."""
        self._mcp_service = service

    def clear_loaded_skills(self) -> None:
        """Drop any cached startup skills so future banners scan fresh."""
        self._cached_skills = None

    def bold_blue_divider(self) -> None:
        print(self.term.bold_blue('─' * self.term.width), flush=True)

    def blue_divider(self) -> None:
        print(self.term.blue('─' * self.term.width), flush=True)

    def purple_divider(self) -> None:
        print(self.term.purple('─' * self.term.width), flush=True)

    def bold_grey_divider(self) -> None:
        print(self.term.bold_grey('─' * self.term.width), flush=True)

    def bold_green_divider(self) -> None:
        print(self.term.bold_green('─' * self.term.width), flush=True)

    def bold_red_divider(self) -> None:
        print(self.term.bold_red('─' * self.term.width), flush=True)

    def welcome(self, webview_url: str | None = None) -> None:
        print()
        self.bold_grey_divider()
        print(self.term.bold_blue(DANDY_ASCII))
        self.bold_blue_divider()
        print(self.term.bold_blue('Version      : ') + version_banner_line(webview_url))
        print(self.term.bold_blue('Config       : ') + config_banner_line())
        print(
            self.term.bold_blue('Project Dir  : ')
            + project_dir_banner_line(session.project_base_path)
        )
        print(
            self.term.bold_blue('Sessions     : ')
            + session_banner_line(SessionStore.for_project(session.project_base_path))
        )
        cached_skills = self._cached_skills
        self._cached_skills = None
        loaded_skills = (
            cached_skills[1]
            if cached_skills is not None and cached_skills[0] == session.project_base_path
            else None
        )
        print(
            self.term.bold_blue('Skills       : ')
            + skills_banner_line(session.project_base_path, skills=loaded_skills)
        )
        mcp_line = mcp_banner_line(self._mcp_service)

        if mcp_line is not None:
            print(self.term.bold_blue('MCP Servers  : ') + mcp_line)

    def run_timed_task(
        self,
        task: str,
        work: Callable[[Callable[[StoryBeat], None]], T],
        stop_signal: StopSignal | None = None,
        question_gate: QuestionGate | None = None,
        question_handler: Callable[[str, list[str]], str | None] | None = None,
    ) -> T:
        """Run `work(update_beat)` while animating a story of AI summary beats.

        Prints a task header line, then a story: every `StoryBeat` pushed
        through `update_beat` is appended to the output as a running list.
        Consecutive tool beats with the same label settle under one heading
        line (the label in bold skyblue, bold orange when the beat can affect
        the system, bold purple when it mutates state, bold red when dangerous),
        re-printed whenever the label changes or a non-tool line settles in
        between, with each description on its own line prefixed by a `↳` in the
        label's color; narration beats settle as markdown framed by blue
        dividers and other non-tool beats settle as plain lines; the most recent
        beat is rendered with a thinking-phrase line below it (a random phrase
        held for 3 seconds, so it is clear the task is still running). When
        `work` finishes, a desktop notification alerts the desktop and a
        completion sentence reports the total elapsed time. Rendering happens
        only on the calling thread (`work` runs on a daemon thread), and any
        exception raised by `work` is re-raised here.

        While the task runs, keys are polled (in cbreak mode) so the user can
        press escape twice to stop the run: two presses inside
        `DOUBLE_ESCAPE_WINDOW_SECONDS` set `stop_signal` and print the notice
        once (further presses are silent). Presses further apart are unrelated
        single escapes, and any other key between them breaks the pair. Any
        keystroke still pending when the run ends is dropped, so escapes typed
        while stopping never reach the next prompt.

        When a `question_gate` is given, a question the worker parks there pauses
        the animation: the calling thread (the only one allowed to touch the
        terminal) settles every beat the render loop has not printed yet, prints
        the question, and asks `question_handler(question, choices)`,
        delivering its result to the gate. A `None` result means the
        user stopped the run.
        """
        start_time = perf_counter()

        self.event(text=f'{self.term.bold_orange}Executing request "{task}..."{self.term.normal}')

        progress = StoryProgress(self.term)
        result_holder: dict[str, T] = {}
        error_holder: list[Exception] = []

        def runner() -> None:
            try:
                result_holder['value'] = work(progress.update)
            except Exception as error:
                # Declared thread boundary: the worker cannot raise into the
                # renderer, so its failure travels home in the holder and the
                # render loop re-raises it on the main thread.
                error_holder.append(error)

        thread = threading.Thread(target=runner, daemon=True)
        self._worker_thread = thread
        thread.start()

        settled_count = 0
        escape_tracker = EscapeTracker()

        try:
            while True:
                with self.term.cbreak():
                    while thread.is_alive() and not self._has_pending_question(question_gate):
                        unsettled = progress.beats_since(settled_count)

                        if len(unsettled) > 1:
                            for beat in unsettled[:-1]:
                                sys.stdout.write(progress.settled_frame(beat))
                            settled_count += len(unsettled) - 1

                        if settled_count == 0 or unsettled or progress.is_animating:
                            frame = progress.tick_frame(skip_unchanged=True)
                            if frame:
                                sys.stdout.write(frame)
                                sys.stdout.flush()

                        if stop_signal is not None and self._poll_for_stop(
                            stop_signal, escape_tracker
                        ):
                            progress.drop_live_frame()

                        sleep(0.12)

                if not thread.is_alive():
                    break

                if question_gate is None:
                    continue

                pending_question = question_gate.pending

                if pending_question is None:
                    continue

                if question_handler is None:
                    question_gate.deliver(None)
                    continue

                unsettled = progress.beats_since(settled_count)
                for beat in unsettled:
                    sys.stdout.write(progress.settled_frame(beat))

                sys.stdout.write(progress.pause_at_fresh_line())
                sys.stdout.flush()
                settled_count += len(unsettled)
                answer = question_handler(pending_question.question, pending_question.choices)
                question_gate.deliver(answer)
                progress.resume_animation()
        except BaseException:
            # Cleanup-and-rethrow: whatever ends the render loop (including the
            # re-raised worker failure or a KeyboardInterrupt) must stop the
            # detached worker thread and release a parked question before it
            # propagates, or the worker keeps mutating state after the CLI left.
            if stop_signal is not None:
                stop_signal.set()
            if question_gate is not None and question_gate.pending is not None:
                question_gate.deliver(None)
            raise
        finally:
            thread.join(timeout=_WORKER_JOIN_TIMEOUT_SECONDS)

        self._flush_leaked_input()

        for beat in progress.beats_since(settled_count):
            sys.stdout.write(progress.settled_frame(beat))

        tail = progress.settle_animation() + progress.carry_prefix()

        if tail:
            sys.stdout.write(tail)
            sys.stdout.flush()

        if error_holder:
            raise error_holder[0]

        duration = format_verbose_duration(perf_counter() - start_time)
        desktop_notify(f'Request Completed in {duration}', self.term)

        self.event(
            text=f'\n{self.term.bold_green}Request Completed in {duration}{self.term.normal}'
        )

        return result_holder['value']

    @staticmethod
    def _has_pending_question(question_gate: QuestionGate | None) -> bool:
        return question_gate is not None and question_gate.pending is not None

    def _flush_leaked_input(self) -> None:
        """Drop keystrokes typed during the run so they cannot leak to the prompt.

        Escapes pressed while stopping (or any key hit while the story was
        animating) stay in the terminal buffer, and the next prompt would read
        them as its own input — including toward its double-escape exit. The
        run's work is over at this point, so the pending input is discarded.
        """
        with contextlib.suppress(OSError):
            self.term.flushinp()

    def wait_for_previous_run(self, grace_seconds: float = _PREVIOUS_RUN_GRACE_SECONDS) -> bool:
        """Whether the last ``run_timed_task`` worker has finished.

        The render loop joins its worker only briefly, so a turn stopped mid
        tool call can still be alive when the next turn is submitted: it holds
        the same conversation history and request body. Callers that reset the
        shared stop signal must not do that while this returns False.
        """
        worker = self._worker_thread

        if worker is None:
            return True

        worker.join(timeout=grace_seconds)

        return not worker.is_alive()

    def _poll_for_stop(self, stop_signal: StopSignal, escape_tracker: EscapeTracker) -> bool:
        """Poll one keystroke for the double-escape stop gesture.

        Reads one key with a zero timeout (so the render loop never blocks on
        input) and no escape-sequence delay (this loop parses no escape
        sequences, and blessed would otherwise hold a bare escape for 350ms).
        Two escape presses inside the double-escape window set `stop_signal` and
        print the notice once; presses further apart are unrelated single
        escapes, and any other key between them breaks the pair. Once the gesture has
        completed, further escapes neither count nor re-print the notice. Safe
        on non-TTY stdin: a keystroke that cannot be read is ignored.
        """
        try:
            key = self.term.inkey(timeout=0, esc_delay=0.0)
        except OSError:
            return False

        if escape_tracker.press(str(key)):
            stop_signal.set()
            print(f'\n{self.term.yellow}Stopping...{self.term.normal}', flush=True)
            return True

        return False

    def event(self, text: str, end: str = '\n') -> None:
        print(f'{self.term.normal}{text}{self.term.normal}', end=end, flush=True)

    def notice(self, text: str) -> None:
        """Print a grey informational line (a side effect, not a result, not a fault).

        Notices keep the user's own message unaltered in the scrollback and stay
        visually quiet, so a line like "attached this file" never reads as a
        result (`output`) or an error (`error`).
        """
        self.event(text=f'{self.term.bold_grey}{text}{self.term.normal}')

    def output(self, output: str, expand_table_column: int | None = None) -> None:
        rendered_output = self.markdown_renderer.render(
            output, expand_table_column=expand_table_column
        )
        lines = rendered_output.splitlines()
        delay = (
            min(_OUTPUT_LINE_DELAY_SECONDS, _OUTPUT_MAX_TOTAL_DELAY_SECONDS / len(lines))
            if lines and self.term.is_a_tty
            else 0.0
        )

        for line in lines:
            if delay > 0.0:
                sleep(delay)
            print(line)

    def file_change_sections(
        self, added_files: list[str], modified_files: list[str], removed_files: list[str]
    ) -> None:
        """Print the turn's file sections below the final answer.

        One section per non-empty action, in the order Added Files, Modified
        Files, Removed Files: a bold blue title, a thin blue bottom border,
        one line per path with the action-colored bullet (green added, purple
        modified, red removed) beside a clickable file:// link, and an empty
        line before each section; prints nothing when every list is empty.
        """
        sections = (
            ('Added Files', added_files, self.term.green),
            ('Modified Files', modified_files, self.term.purple),
            ('Removed Files', removed_files, self.term.red),
        )

        for title, paths, bullet_style in sections:
            if not paths:
                continue

            print()
            print(f'{self.term.bold_blue}{title}{self.term.normal}')
            print(self.term.blue('─' * self.term.width))

            for path in paths:
                print(
                    f'{self.term.normal}{bullet_style}◈ {self.term.normal} '
                    f'{linkify_file_paths(path)}'
                )

    def error(self, error: str, description: str) -> None:
        self.event(text=f'\n{self.term.red}Error: {self.term.normal}{error} !!!')
        self.bold_red_divider()
        print(description)
