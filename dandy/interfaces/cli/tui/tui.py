import sys

from blessed import Terminal

from dandy.application.agent.intelligence.tools.question.question_tool import QuestionTool
from dandy.interfaces.cli.tui.completion import completion_for, suggestion_text
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.input_buffer import InputBuffer
from dandy.interfaces.cli.tui.input_history import InputHistory
from dandy.interfaces.cli.tui.input_keys import KEYSTROKE_EXIT, KEYSTROKE_SUBMIT, KeyRouter
from dandy.interfaces.cli.tui.notify import desktop_notify
from dandy.interfaces.cli.tui.printer import Printer
from dandy.interfaces.cli.tui.text import linkify_file_paths

tui_terminal = Terminal()


def _human_size(byte_count: int) -> str:
    if byte_count < 1024:
        return f'{byte_count} B'
    if byte_count < 1024 * 1024:
        return f'{byte_count / 1024:.1f} KB'
    return f'{byte_count / (1024 * 1024):.1f} MB'


def paste_block_indicator(pasted_text: str) -> str:
    line_count = pasted_text.count('\n') + 1
    return f'⤶ {line_count} lines · {_human_size(len(pasted_text))} pasted'


class Tui:
    def __init__(self) -> None:
        self.term = tui_terminal
        self.printer = Printer(tui_terminal)
        self.history = InputHistory()

        self._buffer = InputBuffer(tui_terminal, paste_display=self._display_paste)
        self._input_prefix = self.term.bold_blue('🎩 ')
        self._processing_input = False
        self._escape_tracker = EscapeTracker()
        self._escape_exit = False
        self._suggestion_visible = False
        self._rendered_lines = 1
        self._cursor_row = 0
        # True once bracketed paste is enabled for this input: blessed's
        # DEC-mode cache marks 2004 SET, so blessed parses a whole paste as a
        # single BRACKETED_PASTE key. When the terminal ignored the enable
        # anyway, KeyRouter's character-level marker fallback still covers the
        # paste bytes arriving as ordinary keys.
        self._bracketed_paste_native = False
        self._bracketed_paste_we_enabled = False
        self._router = KeyRouter(
            term=tui_terminal,
            buffer=self._buffer,
            history=self.history,
            escape_tracker=self._escape_tracker,
            prefix_cells=self._prefix_cells,
            width=self._terminal_width,
            suggestions_enabled=False,
            complete=completion_for,
            on_change=self._render,
        )

    def clear(self) -> None:
        print(self.term.clear)

    def get_user_input(
        self,
        question: str | None = None,
        choices: list[str] | None = None,
        index: int = 1,
        total: int | None = None,
    ) -> str | None:
        if question:
            desktop_notify(question, self.term)

            question_label = (
                f'{QuestionTool.action_label} {index} of {total} Questions'
                if total is not None and total > 1
                else f'{QuestionTool.action_label} Question'
            )

            # NB: the heavy-right-quot glyph is the intended question prompt mark.
            self._input_prefix = self.term.blue('❯ ')
            self.printer.event(text=f'\n{self.term.bold_blue}{question_label}{self.term.normal}')

            self.printer.event(
                text=f'{self.term.bold_blue}↳{self.term.normal} {linkify_file_paths(question)}\n'
            )

            for choice_index, choice in enumerate(choices or [], start=1):
                self.printer.event(
                    text=f'{self.term.blue}{choice_index}){self.term.normal} {choice}'
                )

            self.printer.blue_divider()

        else:
            self._input_prefix = self.term.bold_blue('❯ ')
            self.printer.bold_blue_divider()

        self._buffer.term = self.term
        self._router.term = self.term
        self._buffer.clear()
        self._router.reset()
        self.history.reset()
        self._router.suggestions_enabled = question is None
        self._escape_exit = False
        self._suggestion_visible = False
        self._bracketed_paste_native = False
        self._bracketed_paste_we_enabled = False
        self._rendered_lines = 1
        self._cursor_row = 0

        with self.term.cbreak(), self.term.bracketed_paste(timeout=0.25):
            # blessed's bracketed_paste() only sends the DECSET enable when the
            # terminal *answers* the DECRQM probe; a terminal that does not
            # answer (many do) is left with the mode OFF, so it pastes raw
            # newlines and every line submits. Mark the mode SET in blessed's
            # DEC-mode cache and emit the enable ourselves: then blessed
            # parses a whole paste as one BRACKETED_PASTE key no matter what,
            # and the character-level marker fallback still covers the case
            # where the terminal ignored the enable.
            self._bracketed_paste_native = self._arm_bracketed_paste()

            self._processing_input = True

            sys.stdout.write(self._input_prefix)
            sys.stdout.flush()

            try:
                self._read_until_submitted()
            finally:
                self._restore_bracketed_paste()

        if self._escape_exit:
            if self._suggestion_visible or self._cursor_row < self._rendered_lines - 1:
                self._render(clear_suggestion=True, move_to_end=True)

            sys.stdout.write('\n')
            sys.stdout.flush()
            self.printer.blue_divider()

            return None

        self.printer.blue_divider()

        text = self._buffer.text

        if question is None:
            self.history.push(text)

        if choices:
            return self._choice_from_text(text, choices)

        return text

    def _read_until_submitted(self) -> None:
        """Loop over keys until the input is submitted, escape-exited, or EOF."""
        while self._processing_input:
            # While a marker tail is pending, wait with a short timeout: a
            # real marker completes in the same burst, so a timeout means the
            # user typed the escape by hand and the held bytes must come back
            # as ordinary keys.
            timeout = self._router.pending_timeout
            key = self.term.inkey(timeout=timeout)

            if not key:
                if self._router.pending_marker:
                    self._handle_outcome(self._router.flush_pending_marker())
                    continue

                self._escape_exit = True
                self._processing_input = False
                break

            self._handle_outcome(self._router.feed(key))

    def _handle_outcome(self, outcome: str) -> None:
        if outcome == KEYSTROKE_SUBMIT:
            self._render(clear_suggestion=True, move_to_end=True)
            sys.stdout.write('\n')
            sys.stdout.flush()
            self._processing_input = False
        elif outcome == KEYSTROKE_EXIT:
            self._escape_exit = True
            self._processing_input = False

    def _restore_bracketed_paste(self) -> None:
        """Turn off bracketed paste if we turned it on for this input.

        blessed's own ``bracketed_paste()`` context manager only resets the
        modes *it* enabled on entry, so the silent-probe case (where it never
        enabled the mode and we armed it ourselves) would otherwise stay on in
        the terminal after the input. We only reset a mode we set, so a
        terminal that had bracketed paste on before is left untouched.
        """
        if not (self._bracketed_paste_we_enabled and self.term.is_a_tty):
            return

        from blessed.dec_modes import DecModeResponse  # noqa: PLC0415

        if self.term._dec_mode_cache.get(2004) == DecModeResponse.SET:
            self.term._dec_mode_cache[2004] = DecModeResponse.RESET
            sys.stdout.write('\x1b[?2004l')
            sys.stdout.flush()

    @staticmethod
    def _choice_from_text(text: str, choices: list[str]) -> str:
        stripped = text.strip()

        if stripped.isdigit():
            index = int(stripped)

            if 1 <= index <= len(choices):
                return choices[index - 1]

        return text

    def _arm_bracketed_paste(self) -> bool:
        """Enable bracketed paste even when the terminal's probe went silent.

        ``term.bracketed_paste()`` (a blessed context manager) emits the DECSET
        enable only when the terminal answered its DECRQM probe. A terminal
        that did not answer (Konsole among them) is left with the mode OFF, so
        it would paste raw newlines and the input line would submit every
        line. Here we emit the enable ourselves when the mode is not already
        enabled and record it as SET in blessed's DEC-mode cache, which also
        makes blessed parse a complete paste as a single BRACKETED_PASTE
        keystroke. Returns True when blessed now parses pastes natively; the
        character-level marker handling in KeyRouter still covers the case
        where the terminal ignored the enable (its marker bytes then stream in
        as ordinary keys).
        """
        from blessed.dec_modes import DecModeResponse  # noqa: PLC0415

        if not self.term.does_styling:
            return False

        if self.term._dec_mode_cache.get(2004) != DecModeResponse.SET:
            self.term._dec_mode_cache[2004] = DecModeResponse.SET
            self._bracketed_paste_we_enabled = True

            if self.term.is_a_tty:
                sys.stdout.write('\x1b[?2004h')
                sys.stdout.flush()

        return True

    def _display_paste(self, block: str) -> str:
        return self.term.bold_cyan(paste_block_indicator(block))

    def _prefix_cells(self) -> int:
        return self.term.length(self._input_prefix)

    def _terminal_width(self) -> int:
        return self.term.width

    def _render(self, clear_suggestion: bool = False, move_to_end: bool = False) -> None:
        self._buffer.term = self.term
        width = self._terminal_width()
        prefix_cells = self._prefix_cells()
        at_end = self._buffer.cursor == len(self._buffer.blocks)
        plain_suggestion = ''
        styled_suggestion = ''

        if not clear_suggestion and self._router.suggestions_enabled and at_end:
            plain_suggestion, styled_suggestion = suggestion_text(
                self.term, self._buffer.text, prefix_cells, width
            )

        line = self._input_prefix + self._buffer.display() + styled_suggestion
        rendered_lines = self._visual_line_count(line)
        reposition = ''

        if not move_to_end and not at_end:
            cursor_row, cursor_col = self._buffer.cursor_position(prefix_cells, width)
            end_row = rendered_lines - 1

            if end_row > cursor_row:
                reposition += self.term.cuu1 * (end_row - cursor_row)

            reposition += '\r' if cursor_col <= 1 else f'\x1b[{cursor_col}G'
            next_cursor_row = cursor_row
        else:
            next_cursor_row = rendered_lines - 1

        sys.stdout.write(self._clear_rendered_lines() + line + reposition)
        self._rendered_lines = rendered_lines
        self._cursor_row = next_cursor_row
        self._suggestion_visible = bool(plain_suggestion)
        sys.stdout.flush()

    def _clear_rendered_lines(self) -> str:
        if self._rendered_lines <= 1:
            return '\r' + self.term.clear_eol()

        # Move down to the last row the previous render occupied (never
        # scrolling), then clear that row and climb one row at a time clearing
        # every row up to the block's first row, ready for the rewrite.
        down_rows = max(0, (self._rendered_lines - 1) - self._cursor_row)
        move_down = f'\x1b[{down_rows}B' if down_rows else ''
        clear = '\r' + self.term.clear_eol()
        climb = (self.term.cuu1 + '\r' + self.term.clear_eol()) * (self._rendered_lines - 1)

        return move_down + clear + climb

    def _visual_line_count(self, line: str) -> int:
        width = self.term.width

        if width <= 0:
            return 1

        return max(1, -(-self.term.length(line) // width))


tui = Tui()
