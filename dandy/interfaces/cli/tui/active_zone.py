import os
import sys
from collections.abc import Callable
from re import compile as re_compile
from typing import NamedTuple

from blessed import Terminal

from dandy.interfaces.cli.tui.completion import completion_for, suggestion_text
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.input_buffer import BufferSnapshot, InputBuffer
from dandy.interfaces.cli.tui.input_history import InputHistory
from dandy.interfaces.cli.tui.input_keys import KEYSTROKE_EXIT, KEYSTROKE_SUBMIT, KeyRouter
from dandy.interfaces.cli.tui.text import linkify_file_paths
from dandy.shared.settings import settings

# The rows the zone paints when the input fits one line: status, input,
# suggestion. A wrapped input takes one extra row per visual row, so the zone
# grows upward and the scroll region shrinks to match.
ZONE_ROW_COUNT = 3

# The shortest screen the zone is trusted on; below it the scroll-region math
# is not worth the risk and the plain prompt is used instead.
MINIMUM_ZONE_HEIGHT = 8

# One SGR (style) escape sequence: a paint segments the input line on cell
# boundaries only, never inside a style sequence.
_SGR_SEQUENCE = re_compile(r'\x1b\[[0-9;]*m')


def _stdin_is_tty() -> bool:
    """Whether standard input is attached to an interactive TTY."""
    try:
        return bool(sys.stdin.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def _apply_sgr_style(open_styles: list[str], sequence: str) -> list[str]:
    """Update the list of open SGR sequences for one matched SGR escape."""
    params = sequence[2:-1].split(';')

    if params in ([''], ['0']):
        return []

    if '0' in params:
        return [sequence]

    return [*open_styles, sequence]


def live_input_zone_enabled() -> bool:
    """Whether the pinned input zone is switched on.

    On by default; the `LIVE_INPUT_ZONE` setting turns it off, and the env
    override `DANDY_LIVE_INPUT_ZONE` wins in either direction (the same pattern
    the desktop notifications use), so the pre-zone prompt behavior is always
    one setting away.
    """
    env_override = os.getenv('DANDY_LIVE_INPUT_ZONE')

    if env_override is not None:
        return env_override.strip().lower() not in {'0', 'false', 'no', 'off', ''}

    return bool(getattr(settings, 'LIVE_INPUT_ZONE', True))


class ZoneEvents(NamedTuple):
    """What a drain of the zone's keystrokes produced.

    `submitted` carries the texts the user submitted (the caller routes each
    into the running conversation or the next-request queue), and `escape_pair`
    reports the double-escape gesture (or stdin EOF), which stops a running turn
    or exits at the idle prompt.
    """

    submitted: list[str]
    escape_pair: bool


class ActiveZone:
    """The always-live bottom zone: status row, editable input row, suggestion row.

    The zone is carved out of the screen with the DECSTBM scroll region: the
    terminal scrolls everything printed inside the region while the rows below
    it are never touched, so every existing ``print`` keeps writing to the
    natural scrollback. Scrollback writes are prefixed with `park`, the one move
    that puts the cursor on the region's last row — a blank row directly above
    the status line — so output can never land on a zone row wherever the
    previous paint happened to leave the cursor. The zone rows themselves are
    painted with absolute row addressing (the only cursor choreography the zone
    emits), which xterm resolves against the whole screen, not the region.

    The input row is fully editable (see `InputBuffer` and `KeyRouter`): the
    arrows move the cursor, up and down walk the wrapped rows and then the
    session's input history, and bracketed pastes land as whole blocks. `pump`
    drains the keystrokes typed while an agent turn runs; an enter there does not
    interrupt the turn — the text is handed back to the caller to route.

    The class is entirely optional: `available()` is false for non-TTY stdin or
    stdout, a screen too short to carve, or the LIVE_INPUT_ZONE kill-switch, and
    then the zone never touches the screen and the caller keeps the plain
    print-and-prompt behavior it always had.
    """

    def __init__(
        self,
        term: Terminal,
        enabled: bool = True,
        paste_display: Callable[[str], str] | None = None,
    ) -> None:
        self.term = term
        self.history = InputHistory()
        self._paste_text: Callable[[str], str] = paste_display or (lambda text: text)
        self.buffer = InputBuffer(term, paste_display=self._display_paste)
        self._status_text = ''
        self._question_note = ''
        self.queued_count = 0
        self._idle_prefix = term.bold_blue('❯ ')
        self._question_prefix = term.blue('❯ ')
        self._prefix = self._idle_prefix
        self._router = KeyRouter(
            term=term,
            buffer=self.buffer,
            history=self.history,
            escape_tracker=EscapeTracker(),
            prefix_cells=self._prefix_cells,
            width=self._cell_width,
            complete=completion_for,
            on_change=self.paint,
        )
        self._height = 0
        self._rows = ZONE_ROW_COUNT
        self._active = False
        self._paste_armed = False
        self._in_question = False
        self._saved_draft: BufferSnapshot | None = None
        self._held_submissions: list[str] = []
        self._enabled = enabled and bool(term.height) and term.height >= MINIMUM_ZONE_HEIGHT

    def available(self) -> bool:
        """Whether the zone can own the bottom rows of this terminal."""
        return self._enabled and self.term.is_a_tty and self.term.does_styling and _stdin_is_tty()

    @property
    def is_active(self) -> bool:
        return self._active

    def enter(self) -> None:
        """Carve the zone: scroll its rows clear, set the scroll region, paint it."""
        if not self.available() or self._active:
            return

        self._height = self.term.height or 0

        # A full-screen scroll pushes whatever sits at the bottom up into the
        # scrollback so the zone rows start empty; the region then makes every
        # later scroll stop above the zone's top row.
        self._write('\n' * ZONE_ROW_COUNT)
        self._arm_bracketed_paste()
        self._carve()
        self._active = True
        self.paint()

    def exit(self) -> None:
        """Give the whole screen back: clear the zone rows, release the region, park below."""
        if not self._active:
            return

        self._restore_bracketed_paste()
        top = self._height - self._rows
        cleared = self._clear_rows(top, self._height)
        cleared += f'\x1b[{top + 1}d\r'
        self._write(f'{cleared}\x1b[r')
        self._active = False

    def park(self) -> str:
        """The move onto the region's last (blank) output row, for scrollback writes.

        The region is re-asserted on every park: terminals reset the DECSTBM
        margins on their own (a resize, even a width-only one, or an IDE
        terminal re-initializing), and with the region gone a parked write no
        longer scrolls at the region's last row — it spills onto the zone rows
        and the next paint wipes it, losing output lines and dividers.
        """
        if not self._active:
            return ''

        bottom = self._height - self._rows

        return f'\x1b[1;{bottom}r\x1b[{bottom}d\r'

    def suspend_for_stdin(self) -> None:
        """Hand the terminal to a raw stdin reader (the /paste command).

        Releases the scroll region and turns bracketed paste off, so the pasted
        lines reach stdin verbatim; `resume_after_stdin` re-carves the zone.
        """
        if self._active:
            self.exit()

    def resume_after_stdin(self) -> None:
        if self.available() and not self._active:
            self.enter()

    def read_line(self) -> str | None:
        """Block on the input row until enter submits or the double escape exits.

        Returns the submitted text (already echoed into the scrollback), or None
        when the double-escape gesture or stdin EOF ended the session. When one
        drain yields several submissions (a pasted burst with embedded
        newlines), the extras are held and returned by the following calls
        before any new key is read.
        """
        self._router.reset()

        # Whatever the previous prints did to the cursor (every scrollback write
        # parks it on the region's last row), returning to the prompt re-parks
        # it at the edit point — without this the caret visibly rests two rows
        # above the input line until the first keystroke repaints.
        self.paint()

        with self.term.cbreak():
            while True:
                if self._held_submissions:
                    return self._held_submissions.pop(0)

                events = self._drain(blocking=True)

                if events.submitted:
                    self._held_submissions.extend(events.submitted[1:])

                    return events.submitted[0]

                if events.escape_pair:
                    return None

    def pump(self) -> ZoneEvents:
        """Drain the keystrokes typed since the last read without blocking."""
        return self._drain(blocking=False)

    def arm_keys(self) -> None:
        """Re-arm the escape tracker and marker state for a fresh run or prompt.

        A completed double-escape pair stays completed until reset, so the run
        loop arms the tracker at the start of every turn: otherwise an escape
        pair that stopped one turn would make the very next single escape at the
        idle prompt exit the REPL.
        """
        self._router.reset()

    def _apply_outcome(
        self, outcome: str, submitted: list[str], *, stop_on_submit: bool
    ) -> ZoneEvents | None:
        if outcome == KEYSTROKE_EXIT:
            return ZoneEvents(submitted, True)

        if outcome == KEYSTROKE_SUBMIT:
            submitted.append(self._submit())

            if stop_on_submit:
                return ZoneEvents(submitted, False)

        return None

    def _drain(self, blocking: bool) -> ZoneEvents:
        submitted: list[str] = []

        while True:
            if blocking:
                if self._router.pending_marker and not self._has_input():
                    result = self._apply_outcome(
                        self._flush_marker(), submitted, stop_on_submit=True
                    )
                    if result is not None:
                        return result
                    continue

                key = self._read_blocking()

                if not key:
                    if not self._router.pending_marker:
                        # A blocking read with no timeout only returns empty on EOF.
                        return ZoneEvents(submitted, True)

                    result = self._apply_outcome(
                        self._flush_marker(), submitted, stop_on_submit=True
                    )
                    if result is not None:
                        return result
                    continue
            else:
                if not self._has_input():
                    if self._router.pending_marker:
                        result = self._apply_outcome(
                            self._flush_marker(), submitted, stop_on_submit=False
                        )
                        if result is not None:
                            return result

                    return ZoneEvents(submitted, False)

                key = self._read_nonblocking()

            result = self._apply_outcome(self._feed(key), submitted, stop_on_submit=blocking)
            if result is not None:
                return result

    def _flush_marker(self) -> str:
        outcome = self._router.flush_pending_marker()

        if outcome == KEYSTROKE_EXIT:
            self._router.reset()

        return outcome

    def _read_blocking(self):  # noqa: ANN202 - blessed returns a Keystroke
        return self.term.inkey(timeout=self._router.pending_timeout)

    def _read_nonblocking(self):  # noqa: ANN202 - blessed returns a Keystroke
        return self.term.inkey(timeout=0, esc_delay=0.2)

    def _has_input(self) -> bool:
        try:
            return bool(self.term.kbhit(timeout=0))
        except (OSError, ValueError):
            return False

    def _feed(self, key) -> str:  # noqa: ANN001 - blessed passes a Keystroke
        outcome = self._router.feed(key)

        if not key and self._router.pending_marker:
            # A held marker tail timed out: those bytes were typed by hand.
            return self._flush_marker()

        return outcome

    def _submit(self) -> str:
        """Echo the submitted line into the scrollback and clear the input row."""
        text = self.buffer.text
        self.buffer.clear()

        if not self._in_question:
            self.history.push(text)

        self._echo(text)
        self.paint()

        return text

    def _echo(self, text: str) -> None:
        self._write(f'{self.park()}{self._prefix}{linkify_file_paths(text)}\n')

    def consume_queued(self) -> None:
        """One queued request left the queue: refresh the status row's count."""
        self.queued_count = max(0, self.queued_count - 1)
        self.paint()

    def clear_queued(self) -> None:
        """Reset the queued-request badge (e.g. after a stopped run clears its queue)."""
        if self.queued_count == 0:
            return

        self.queued_count = 0
        self.paint()

    def badge_queued(self) -> None:
        """One more request landed in the queue: count it and refresh the status row."""
        self.queued_count += 1
        self.paint()

    def set_status(self, text: str) -> None:
        """Replace the status row's live text (already styled by the caller)."""
        if text == self._status_text:
            return

        self._status_text = text
        self.paint()

    def clear_status(self) -> None:
        self.set_status('')

    def set_question_note(self, plain_note: str) -> None:
        """Note a parked agent question on the status row; '' removes it."""
        self._question_note = ' '.join(plain_note.split())
        self.paint()

    def begin_question_input(self, suggestions_enabled: bool = False) -> None:
        """Switch the input row to a parked agent question's prompt.

        Any in-progress mid-turn draft is saved so `end_question_input` can
        restore it once the user answers the question.
        """
        self._saved_draft = self.buffer.snapshot()
        self._in_question = True
        self._prefix = self._question_prefix
        self._router.suggestions_enabled = suggestions_enabled
        self._router.reset()
        self.buffer.clear()
        self.paint()

    def end_question_input(self) -> None:
        """Restore the idle prompt and any saved draft after an answer was delivered."""
        self._in_question = False
        self._prefix = self._idle_prefix
        self._router.suggestions_enabled = True
        self._router.reset()

        if self._saved_draft is not None:
            self.buffer.restore(self._saved_draft)
            self._saved_draft = None
        else:
            self.buffer.clear()

        self._question_note = ''
        self.paint()

    def paint(self) -> None:
        """Repaint the zone rows and park the cursor at the edit point."""
        if not self._active:
            return

        width = self._cell_width()
        prefix_cells = self._prefix_cells()
        segments = self._segments(f'{self._prefix}{self.buffer.display()}', width)
        rows = 1 + len(segments) + 1

        if rows != self._rows or (self.term.height or self._height) != self._height:
            new_height = self.term.height or self._height

            if rows > self._rows:
                # The zone needs rows the output may still be using: scroll the
                # output up one line per new row so the rows being taken over
                # are blank before they are carved.
                self._write(self.park() + '\n' * (rows - self._rows))

            releasing = self._height - self._rows if rows < self._rows else None
            self._height = new_height
            self._rows = rows
            self._carve()

            if releasing is not None and releasing < self._height - rows:
                # The input unwrapped: every released row rejoins the scroll
                # region carrying the old (wider) zone's text; wipe them all so
                # no stale status or segment line survives above the zone.
                self._write(self._clear_rows(releasing, self._height - rows))

        if self._router.suggestions_enabled:
            _plain, styled_suggestion = suggestion_text(
                self.term, self.buffer.text, prefix_cells, width
            )
        else:
            styled_suggestion = ''

        top = self._height - self._rows
        first_input_row = top + 1

        # Every row of the zone is written whole and never overflows a row: the
        # rows below the scroll region do not wrap-scroll, so a write that
        # spilled would smear onto the suggestion row instead of pushing it down.
        painted = self._place(top, self._status_line(width))

        for offset, segment in enumerate(segments):
            painted += self._place(first_input_row + offset, segment)

        painted += self._place(self._height - 1, styled_suggestion)
        painted += self._cursor_move(first_input_row, width)

        self._write(painted)

    def _carve(self) -> None:
        self._write(f'\x1b[1;{max(1, self._height - self._rows)}r')

    def _clear_rows(self, first: int, last: int) -> str:
        clear = ''

        for row in range(first, last):
            clear += self._place(row, '')

        return clear

    def _place(self, row: int, text: str) -> str:
        # A row write must never exceed one row: the rows below the scroll
        # region do not wrap-scroll, so over-wide text would spill onto (and
        # destroy) the next row. blessed's truncate is OSC/SGR-aware, and it
        # only runs on the rare row that is over-wide at all.
        width = self._cell_width()

        if self.term.length(text) > width:
            text = self.term.truncate(text, width)

        return f'\x1b[{row + 1}d\r{self.term.normal}{self.term.clear_eol()}{text}'

    def _segments(self, line: str, width: int) -> list[str]:
        """Split the painted input onto the visual rows it occupies.

        Whole SGR sequences are atomic tokens (a paint never splits one), and
        every segment is measured with the same ``term.length`` accounting the
        cursor geometry uses, so a segment boundary is exactly the cell the
        terminal would wrap at. A style opened before a boundary is re-opened
        on the next segment (each row's paint starts from `term.normal`).
        """
        if width <= 0:
            return [line]

        segments: list[str] = ['']
        cells = 0
        index = 0
        open_styles: list[str] = []

        while index < len(line):
            sequence_match = _SGR_SEQUENCE.match(line, index)

            if sequence_match:
                sequence = sequence_match.group()
                segments[-1] += sequence
                open_styles = _apply_sgr_style(open_styles, sequence)
                index = sequence_match.end()

                continue

            character = line[index]
            character_cells = self.term.length(character)

            if cells + character_cells > width:
                segments.append(''.join(open_styles))
                cells = 0

            segments[-1] += character
            cells += character_cells
            index += 1

        return segments

    def _cursor_move(self, first_input_row: int, width: int) -> str:
        """Park the cursor on the visual row and column of the edit point.

        The row is addressed absolutely and the column with `CSI G`, both
        self-correcting writes: because the zone writes every row whole, the
        cursor's true position after a paint is known, so no relative walk-back
        (which corrupts the line whenever the terminal renders a character
        differently than the width table reports) is ever needed.
        """
        prefix_cells = self._prefix_cells()
        row, column = self.buffer.cursor_position(prefix_cells, width)

        return f'\x1b[{first_input_row + row + 1}d\x1b[{column}G'

    def _status_line(self, width: int) -> str:
        """The status row: the live story line, then the queue count and question note."""
        parts = [self._status_text] if self._status_text else []

        if self.queued_count:
            plural = 'request' if self.queued_count == 1 else 'requests'
            parts.append(
                f'{self.term.bold_yellow}⚡ {self.queued_count} {plural} queued{self.term.normal}'
            )

        if self._question_note:
            parts.append(f'{self.term.bold_blue}? {self._question_note}{self.term.normal}')

        if not parts:
            return ''

        line = '   '.join(parts)

        if self.term.length(line) > width:
            # Show the newest notice (truncated by `_place` if still over-wide),
            # rather than dropping it completely when the terminal is narrow.
            return parts[-1]

        return line

    def _display_paste(self, block: str) -> str:
        return self.term.bold_cyan(self._paste_text(block))

    def _prefix_cells(self) -> int:
        return self.term.length(self._prefix)

    def _cell_width(self) -> int:
        return self.term.width or 80

    def _arm_bracketed_paste(self) -> None:
        """Enable bracketed paste for the session (the same arming trick the prompt uses).

        ``term.bracketed_paste()`` emits the DECSET enable only when the terminal
        answers its DECRQM probe; silent-probe terminals (Konsole among them)
        would otherwise paste raw newlines into the zone and submit each line.
        Marking mode 2004 SET in blessed's cache makes blessed parse a whole
        paste as one BRACKETED_PASTE keystroke, and the marker-byte fallback in
        KeyRouter still covers a terminal that ignored the enable.
        """
        from blessed.dec_modes import DecModeResponse  # noqa: PLC0415

        if not self.term.does_styling:
            return

        if self.term._dec_mode_cache.get(2004) != DecModeResponse.SET:
            self.term._dec_mode_cache[2004] = DecModeResponse.SET
            self._paste_armed = True

            if self.term.is_a_tty:
                self._write('\x1b[?2004h')

    def _restore_bracketed_paste(self) -> None:
        from blessed.dec_modes import DecModeResponse  # noqa: PLC0415

        if (
            self._paste_armed
            and self.term.is_a_tty
            and self.term._dec_mode_cache.get(2004) is DecModeResponse.SET
        ):
            self.term._dec_mode_cache[2004] = DecModeResponse.RESET
            self._write('\x1b[?2004l')

        self._paste_armed = False

    def _write(self, data: str) -> None:
        sys.stdout.write(data)
        sys.stdout.flush()
