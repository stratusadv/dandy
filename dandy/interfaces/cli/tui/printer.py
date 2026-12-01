import contextlib
import sys
import threading
from time import perf_counter, sleep
from typing import Callable, TypeVar

from blessed import Terminal

from dandy.application.agent.intelligence.tools.question.question_tool import QuestionTool
from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.domain.tool.beat import StoryBeat
from dandy.interfaces.cli.tui.ascii import DANDY_ASCII
from dandy.interfaces.cli.tui.banner import (
    config_banner_line,
    format_verbose_duration,
    session_banner_line,
    skills_banner_line,
)
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.markdown import MarkdownRenderer
from dandy.interfaces.cli.tui.notify import desktop_notify
from dandy.interfaces.cli.tui.story_progress import StoryProgress
from dandy.interfaces.cli.tui.text import linkify_file_paths
from dandy.shared.cancellation import StopSignal
from dandy.shared.constants import __VERSION__
from dandy.shared.interaction import QuestionGate

T = TypeVar('T')


class Printer:
    """Everything the CLI prints, plus the render loop that drives a running task.

    When an `ActiveZone` is attached (`live_zone`), every write is prefixed with
    the zone's park move so nothing ever lands on the zone's pinned rows, and the
    story animates on the zone's status row instead of the scrollback.
    """

    def __init__(self, terminal: Terminal) -> None:
        self.term = terminal
        self.markdown_renderer = MarkdownRenderer(terminal)
        self.live_zone = None

    def attach_zone(self, zone) -> None:  # noqa: ANN001 - an ActiveZone, or None to detach
        self.live_zone = zone

    def bold_blue_divider(self) -> None:
        print(f'{self._park()}{self.term.bold_blue("─" * self.term.width)}', flush=True)

    def blue_divider(self) -> None:
        print(f'{self._park()}{self.term.blue("─" * self.term.width)}', flush=True)

    def purple_divider(self) -> None:
        print(f'{self._park()}{self.term.purple("─" * self.term.width)}', flush=True)

    def bold_grey_divider(self) -> None:
        print(f'{self._park()}{self.term.bold_grey("─" * self.term.width)}', flush=True)

    def bold_green_divider(self) -> None:
        print(f'{self._park()}{self.term.bold_green("─" * self.term.width)}', flush=True)

    def bold_red_divider(self) -> None:
        print(f'{self._park()}{self.term.bold_red("─" * self.term.width)}', flush=True)

    def welcome(self) -> None:
        print(self.term.bold_blue(f'\n{DANDY_ASCII}\n'))
        self.bold_blue_divider()
        print(self.term.bold_blue('Version      : ') + __VERSION__)
        print(
            self.term.bold_blue('Config       : ') + config_banner_line(session.project_base_path)
        )
        print(self.term.bold_blue('Project Dir  : ') + str(session.project_base_path))
        print(
            self.term.bold_blue('Sessions     : ')
            + session_banner_line(SessionStore.for_project(session.project_base_path))
        )
        print(
            self.term.bold_blue('Skills       : ') + skills_banner_line(session.project_base_path)
        )

    def run_timed_task(
        self,
        task: str,
        work: Callable[[Callable[[StoryBeat], None]], T],
        stop_signal: StopSignal | None = None,
        question_gate: QuestionGate | None = None,
        question_handler: Callable[[str, list[str], int, int | None], str | None] | None = None,
        on_submit: Callable[[str], None] | None = None,
    ) -> T:
        """Run `work(update_beat)` while animating a story of AI summary beats.

        Prints a task header line, then a story: every `StoryBeat` pushed
        through `update_beat` is appended to the output as a running list.
        Consecutive tool beats with the same label settle under one heading
        line (the label in bold skyblue, bold orange when the beat can mutate
        state), re-printed whenever the label changes or a non-tool line settles
        in between, with each description on its own line prefixed by a `↳` in
        the label's color; non-tool beats settle as plain lines; the most recent
        beat is rendered with a bold blue thinking-phrase line below it (a random
        phrase held for 3 seconds, so it is clear the task is still running).
        When `work` finishes, a desktop notification alerts the desktop and a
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
        the question, and asks `question_handler(question, choices, index,
        total)`, delivering its result to the gate. A `None` result means the
        user stopped the run.

        When the printer has an active `live_zone` attached, the run takes the
        pinned-zone shape instead: the story settles into the scrollback above
        the zone (parked writes), the live beat plus the thinking phrase animate
        on the zone's status row, and the key poll feeds the zone's editable
        input line — the user types and edits a follow-up mid-turn and an
        enter there calls `on_submit(text)` (the caller decides whether it
        joins the running conversation or waits as the next request) instead
        of interrupting the running work. The double-escape stop gesture
        works through the same drain, and a parked question is answered on the
        zone's own input row.
        """
        if self.live_zone is not None and self.live_zone.is_active:
            return self._run_in_zone(task, work, stop_signal, question_gate, on_submit)

        return self._run_inline(task, work, stop_signal, question_gate, question_handler)

    def _run_in_zone(
        self,
        task: str,
        work: Callable[[Callable[[StoryBeat], None]], T],
        stop_signal: StopSignal | None,
        question_gate: QuestionGate | None,
        on_submit: Callable[[str], None] | None,
    ) -> T:
        start_time = perf_counter()
        zone = self.live_zone
        zone.arm_keys()

        self.event(text=f'{self.term.bold_orange}Executing request "{task}..."{self.term.normal}')

        progress = StoryProgress(self.term)
        result_holder: dict[str, T] = {}
        error_holder: list[Exception] = []

        def runner() -> None:
            try:
                result_holder['value'] = work(progress.update)
            except Exception as error:
                error_holder.append(error)

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()

        settled_count = 0
        status_written = ''
        stopping = False

        with self.term.cbreak():
            while True:
                beats = progress.beats

                if len(beats) > settled_count + 1:
                    for beat in beats[settled_count:-1]:
                        self._scroll(progress.settled_frame(beat))

                    settled_count = len(beats) - 1

                status = progress.status_line()

                if status != status_written:
                    status_written = status
                    zone.set_status(status)

                # A parked question owns the input row first: every keystroke
                # (including one typed before this tick) is the answer, so the
                # queue drain must not steal it.
                if question_gate is not None and question_gate.pending is not None:
                    if not thread.is_alive():
                        break

                    for beat in progress.beats[settled_count:]:
                        self._scroll(progress.settled_frame(beat))

                    settled_count = len(progress.beats)
                    pending = question_gate.pending
                    answer = self._ask_in_zone(pending)
                    question_gate.deliver(answer)
                    status_written = ''

                events = zone.pump()

                if events.submitted:
                    status_written = ''

                    for text in events.submitted:
                        if on_submit is None:
                            continue

                        on_submit(text)

                if stop_signal is not None and events.escape_pair and not stopping:
                    stopping = True
                    stop_signal.set()
                    self._scroll(f'{self.term.yellow}Stopping...{self.term.normal}\n')

                if not thread.is_alive():
                    break

                sleep(0.12)

        zone.set_status('')
        zone.paint()

        for beat in progress.beats[settled_count:]:
            self._scroll(progress.settled_frame(beat))

        if error_holder:
            raise error_holder[0]

        duration = format_verbose_duration(perf_counter() - start_time)
        desktop_notify(f'Request Completed in {duration}', self.term)

        self.event(
            text=f'\n{self.term.bold_green}Request Completed in {duration}{self.term.normal}'
        )

        return result_holder['value']

    def _ask_in_zone(self, pending) -> str | None:  # noqa: ANN001 - a PendingQuestion
        """Print a parked question into the scrollback and take the answer from the zone."""
        zone = self.live_zone
        desktop_notify(pending.question, self.term)

        question_label = (
            f'{QuestionTool.action_label} {pending.index} of {pending.total} Questions'
            if pending.total is not None and pending.total > 1
            else f'{QuestionTool.action_label} Question'
        )
        note = (
            f'{pending.question} ({pending.index} of {pending.total})'
            if pending.total is not None and pending.total > 1
            else pending.question
        )

        block = (
            f'\n{self.term.bold_blue}{question_label}{self.term.normal}\n\r'
            f'{self.term.bold_blue}↳{self.term.normal} '
            f'{linkify_file_paths(pending.question)}\n\r\n\r'
        )

        for index, choice in enumerate(pending.choices or [], start=1):
            block += f'{self.term.blue}{index}){self.term.normal} {choice}\n\r'

        block += f'{self.term.blue("─" * self.term.width)}\n'

        self._scroll(block)
        zone.set_question_note(note)
        zone.begin_question_input()

        try:
            text = zone.read_line()
        finally:
            zone.end_question_input()
            zone.set_question_note('')

        self._scroll(f'{self.term.blue("─" * self.term.width)}\n')

        if text is None:
            return None

        return self._choice_from_text(text, pending.choices or [])

    @staticmethod
    def _choice_from_text(text: str, choices: list[str]) -> str:
        stripped = text.strip()

        if stripped.isdigit():
            index = int(stripped)

            if 1 <= index <= len(choices):
                return choices[index - 1]

        return text

    def _scroll(self, text: str) -> None:
        """Write to the scrollback, never onto the pinned zone's rows.

        After the write the zone's rows are repainted: a scrollback write parks
        the cursor on the region's last row (two rows above the input line), and
        without the repaint the caret visibly rests there until the next
        keystroke.
        """
        sys.stdout.write(self._park())
        sys.stdout.write(text)
        sys.stdout.flush()

        zone = self.live_zone

        if zone is not None and zone.is_active:
            zone.paint()

    def _park(self) -> str:
        """The cursor move that keeps every scrollback write off the zone's rows."""
        zone = self.live_zone

        if zone is None or not zone.is_active:
            return ''

        return zone.park()

    def _caret_home(self) -> None:
        """Return the caret to the input line's edit point after a scrollback print.

        A parked scrollback write leaves the cursor on the region's last row —
        two rows above the input line — so every print that ends a block of
        output repaints the zone and re-parks the caret at the edit point.
        """
        zone = self.live_zone

        if zone is not None and zone.is_active:
            zone.paint()

    def scroll_line(self, text: str) -> None:
        """Write one line to the scrollback, never onto the pinned zone's rows."""
        self._scroll(f'{text}\n')

    def _run_inline(
        self,
        task: str,
        work: Callable[[Callable[[StoryBeat], None]], T],
        stop_signal: StopSignal | None,
        question_gate: QuestionGate | None,
        question_handler: Callable[[str, list[str], int, int | None], str | None] | None,
    ) -> T:
        """The original scrollback render loop: the story animates in place."""
        start_time = perf_counter()

        self.event(text=f'{self.term.bold_orange}Executing request "{task}..."{self.term.normal}')

        progress = StoryProgress(self.term)
        result_holder: dict[str, T] = {}
        error_holder: list[Exception] = []

        def runner() -> None:
            try:
                result_holder['value'] = work(progress.update)
            except Exception as error:
                error_holder.append(error)

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()

        settled_count = 0
        escape_tracker = EscapeTracker()

        while True:
            with self.term.cbreak():
                while thread.is_alive() and not self._has_pending_question(question_gate):
                    beats = progress.beats

                    if len(beats) > settled_count + 1:
                        for beat in beats[settled_count:-1]:
                            sys.stdout.write(progress.settled_frame(beat))
                        settled_count = len(beats) - 1

                    if settled_count == 0 or len(beats) > settled_count or progress.is_animating:
                        sys.stdout.write(progress.tick_frame())
                        sys.stdout.flush()

                    if stop_signal is not None:
                        self._poll_for_stop(stop_signal, escape_tracker)

                    sleep(0.12)

            if not thread.is_alive():
                break

            pending_question = question_gate.pending

            if pending_question is None or question_handler is None:
                break

            for beat in progress.beats[settled_count:]:
                sys.stdout.write(progress.settled_frame(beat))

            sys.stdout.write(progress.pause_at_fresh_line())
            sys.stdout.flush()
            settled_count = len(progress.beats)
            answer = question_handler(
                pending_question.question,
                pending_question.choices,
                pending_question.index,
                pending_question.total,
            )
            question_gate.deliver(answer)
            progress.resume_animation()

        self._flush_leaked_input()

        for beat in progress.beats[settled_count:]:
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

    def _poll_for_stop(self, stop_signal: StopSignal, escape_tracker: EscapeTracker) -> None:
        """Poll one keystroke for the double-escape stop gesture.

        Reads one key with a zero timeout (so the render loop never blocks on
        input) and no escape-sequence delay (this loop parses no escape
        sequences, and blessed would otherwise hold a bare escape for 350ms).
        Two escape presses inside the double-escape window set `stop_signal` and
        print the notice once; presses further apart are unrelated single
        escapes, and any other key breaks the pair. Once the gesture has
        completed, further escapes neither count nor re-print the notice. Safe
        on non-TTY stdin: a keystroke that cannot be read is ignored.
        """
        try:
            key = self.term.inkey(timeout=0, esc_delay=0.0)
        except OSError:
            return

        if escape_tracker.press(str(key)):
            stop_signal.set()
            print(f'{self.term.yellow}Stopping...{self.term.normal}', flush=True)

    def event(self, text: str, end: str = '\n') -> None:
        print(f'{self._park()}{self.term.normal}{text}{self.term.normal}', end=end, flush=True)
        self._caret_home()

    def output(self, output: str) -> None:
        rendered_output = self.markdown_renderer.render(output)

        for line in rendered_output.splitlines():
            sleep(0.02)
            print(f'{self._park()}{line}')

        self._caret_home()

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

            print(self._park())
            print(f'{self._park()}{self.term.bold_blue}{title}{self.term.normal}')
            print(f'{self._park()}{self.term.blue("─" * self.term.width)}')

            for path in paths:
                print(
                    f'{self._park()}{self.term.normal}{bullet_style}◈ {self.term.normal} '
                    f'{linkify_file_paths(path)}'
                )

        self._caret_home()

    def error(self, error: str, description: str) -> None:
        self.event(text=f'\n{self.term.red}Error: {self.term.normal}{error} !!!')
        self.bold_red_divider()
        print(f'{self._park()}{description}')
        self._caret_home()
