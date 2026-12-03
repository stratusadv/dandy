from collections.abc import Callable

from blessed import Terminal
from blessed.keyboard import Keystroke

from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.input_buffer import InputBuffer
from dandy.interfaces.cli.tui.input_history import InputHistory

# The bytes of a bracketed-paste marker that may arrive fragmented: a bare ESC
# (or a lone CSI) whose tail completes ESC[200~ / ESC[201~.
PASTE_START_MARKER = '\x1b[200~'
PASTE_END_MARKER = '\x1b[201~'

# How long a held marker tail waits for the rest of the marker before it is
# flushed back as ordinary keys. Real paste markers complete within the same
# burst, so anything slower was typed by hand.
MARKER_HOLD_TIMEOUT = 0.05

# The blessed keystroke names that move the cursor inside the input line.
_LEFT_KEYS = {'KEY_LEFT', 'KEY_SLEFT'}
_RIGHT_KEYS = {'KEY_RIGHT', 'KEY_SRIGHT'}

_WORD_LEFT_KEYS = {'KEY_CTRL_LEFT', 'KEY_ALT_LEFT', 'KEY_ALT_B'}
_WORD_RIGHT_KEYS = {'KEY_CTRL_RIGHT', 'KEY_ALT_RIGHT', 'KEY_ALT_F'}
_WORD_LEFT_TEXTS = {'\x1b[1;5D', '\x1b[1;3D', '\x1bb'}
_WORD_RIGHT_TEXTS = {'\x1b[1;5C', '\x1b[1;3C', '\x1bf'}

KEYSTROKE_IDLE = 'idle'
KEYSTROKE_SUBMIT = 'submit'
KEYSTROKE_EXIT = 'exit'


class KeyRouter:
    """The one keystroke table that edits an `InputBuffer`.

    The interactive prompt feeds every keystroke through `feed`, handling
    typing, cursor movement with the arrows and word jumps (ctrl/alt arrows,
    alt+b/f, ctrl+W/U/K), Home/End, history recall, tab completion, the
    double-escape gesture, and bracketed paste. Each keystroke returns what it
    means to the caller: keep reading (`idle`), the buffer was submitted
    (`submit`), or the double-escape gesture ended the prompt (`exit`).

    Up and down travel the wrapped visual rows of the input first (so a long
    request can be edited on any row) and only recall `InputHistory` once the
    cursor is on the top row.
    """

    def __init__(
        self,
        term: Terminal,
        buffer: InputBuffer,
        history: InputHistory,
        escape_tracker: EscapeTracker,
        prefix_cells: Callable[[], int],
        width: Callable[[], int],
        suggestions_enabled: bool = True,
        complete: Callable[[InputBuffer], str | None] | None = None,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self.term = term
        self.buffer = buffer
        self.history = history
        self.escape_tracker = escape_tracker
        self._prefix_cells = prefix_cells
        self._width = width
        self.suggestions_enabled = suggestions_enabled
        self._complete = complete
        self._on_change = on_change
        self._inside_paste = False
        self._paste_chunks: list[str] = []
        self.pending_marker = ''

    @property
    def pending_timeout(self) -> float | None:
        """The read timeout the caller should use while a marker tail is held."""
        return MARKER_HOLD_TIMEOUT if self.pending_marker else None

    def reset(self) -> None:
        self.escape_tracker.reset()
        self.pending_marker = ''
        self._inside_paste = False
        self._paste_chunks.clear()

    @staticmethod
    def _is_marker_prefix(value: str) -> bool:
        return bool(value) and any(
            marker.startswith(value) for marker in (PASTE_START_MARKER, PASTE_END_MARKER)
        )

    def _feed_inside_paste(self, text: str) -> str:
        """Handle bytes arriving during a fallback bracketed paste.

        Never routes ESC bytes to `escape_tracker`, so pasting text that
        contains multiple ESC characters (for example ANSI-colored logs) can
        never trigger the double-escape REPL exit gesture.
        """
        if self.pending_marker:
            candidate = self.pending_marker + text

            if self._is_marker_prefix(candidate):
                return self._on_pending_marker_char(text)

            self._on_paste_char(self.pending_marker)
            self.pending_marker = ''

        if self._is_marker_prefix(text):
            return self._on_pending_marker_char(text)

        if text.endswith('\x1b'):
            if len(text) > 1:
                self._on_paste_char(text[:-1])
            self.pending_marker = '\x1b'
            return KEYSTROKE_IDLE

        self._on_paste_char(text)

        return KEYSTROKE_IDLE

    def feed(self, key: Keystroke | str) -> str:
        """Route one keystroke; returns idle, submit, or exit."""
        if not key:
            return KEYSTROKE_IDLE

        text = str(key)
        name = getattr(key, 'name', None)

        if name == 'BRACKETED_PASTE':
            # blessed parsed a complete bracketed paste as one keystroke; the
            # .text property is the pasted content.
            self.buffer.insert_paste(getattr(key, 'text', None) or '')
            self._changed()

            return KEYSTROKE_IDLE

        if self._inside_paste:
            return self._feed_inside_paste(text)

        if name == 'KEY_ESCAPE' or (text and text.strip('\x1b') == ''):
            # A quick double press arrives from blessed as one combined
            # '\x1b\x1b' keystroke (name KEY_ALT_ESCAPE), so every escape byte of
            # the keystroke is fed to the tracker rather than just a bare ESC.
            return self._on_escape_key(text)

        if self.pending_marker:
            candidate = self.pending_marker + text

            if self._is_marker_prefix(candidate):
                # A held escape or CSI may still be the start of a
                # bracketed-paste marker (the terminal did not confirm bracketed
                # paste mode, so blessed fragments the marker: a bare ESC or a
                # lone CSI, then the '[200~'/'200~' or '[201~'/'201~' tail —
                # sometimes delivered as a CSI keystroke). Keep collecting until
                # the marker completes or a timeout flushes it as ordinary keys.
                return self._on_pending_marker_char(text)

            # A named or sequence keystroke (arrows, Enter, Backspace, etc.)
            # that does not continue a paste marker should flush the held bytes
            # first and dispatch normally instead of splitting its ANSI
            # sequence into literal text.
            if getattr(key, 'is_sequence', False) or name is not None:
                flushed = self.flush_pending_marker()

                if flushed != KEYSTROKE_IDLE:
                    return flushed
            else:
                return self._on_pending_marker_char(text)

        if name == 'CSI' and text == '\x1b[':
            # A bare CSI (ESC + '[') is what blessed resolves a paste marker
            # to when the terminal did not confirm bracketed-paste mode: the
            # ESC is already inside the sequence, and the '200~' / '201~'
            # tail may follow as ordinary keys.
            self.escape_tracker.reset()
            self.pending_marker = text

            return KEYSTROKE_IDLE

        self.escape_tracker.reset()

        return self._dispatch(name, text, key)

    def _dispatch(self, name: str | None, text: str, key: Keystroke | str) -> str:
        if name == 'KEY_ENTER' or text in {'\n', '\r'}:
            return self._on_enter()

        if name in _LEFT_KEYS:
            if self.buffer.move_left():
                self._changed()

            return KEYSTROKE_IDLE

        if name in _RIGHT_KEYS:
            if self.buffer.move_right():
                self._changed()

            return KEYSTROKE_IDLE

        if name in _WORD_LEFT_KEYS or text in _WORD_LEFT_TEXTS:
            if self.buffer.move_word_left():
                self._changed()

            return KEYSTROKE_IDLE

        if name in _WORD_RIGHT_KEYS or text in _WORD_RIGHT_TEXTS:
            if self.buffer.move_word_right():
                self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_HOME' or text == '\x01':
            self.buffer.home()
            self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_END' or text == '\x05':
            self.buffer.end()
            self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_BACKSPACE' or text in {'\x7f', '\x08'}:
            if self.buffer.backspace():
                self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_DC':
            if self.buffer.delete():
                self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_CTRL_W' or text == '\x17':
            if self.buffer.delete_word_left():
                self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_CTRL_U' or text == '\x15':
            if self.buffer.kill_to_start():
                self._changed()

            return KEYSTROKE_IDLE

        if name == 'KEY_CTRL_K' or text == '\x0b':
            if self.buffer.kill_to_end():
                self._changed()

            return KEYSTROKE_IDLE

        if name in {'KEY_UP', 'KEY_DOWN'}:
            self._on_vertical_key(row_up=name == 'KEY_UP')

            return KEYSTROKE_IDLE

        if name == 'KEY_TAB' or text == '\t':
            self._on_tab()

            return KEYSTROKE_IDLE

        if not getattr(key, 'is_sequence', False):
            self.buffer.insert(text)
            self._changed()

        return KEYSTROKE_IDLE

    def _on_enter(self) -> str:
        if self.buffer.is_empty:
            return KEYSTROKE_IDLE

        self.history.reset()

        return KEYSTROKE_SUBMIT

    def _on_vertical_key(self, row_up: bool) -> None:
        prefix_cells = self._prefix_cells()
        width = self._width()
        row, _column = self.buffer.cursor_position(prefix_cells, width)

        if row_up:
            if row > 0 and self.buffer.move_to_row(row - 1, prefix_cells, width):
                self._changed()

                return

            recalled = self.history.previous(self.buffer.text)
        else:
            target_row = row + 1

            if target_row < self.buffer.visual_line_count(prefix_cells, width):
                if self.buffer.move_to_row(target_row, prefix_cells, width):
                    self._changed()

                return

            recalled = self.history.next()

        if recalled is None:
            return

        self.buffer.replace(recalled)
        self._changed()

    def _on_tab(self) -> None:
        if not self.suggestions_enabled or self._complete is None:
            return

        completed = self._complete(self.buffer)

        if completed is None:
            return

        self.buffer.replace(completed)
        self._changed()

    def _on_escape_key(self, text: str) -> str:
        # The escape may open a bracketed-paste marker (the terminal sends
        # ESC[200~ / ESC[201~). Hold it: if the marker tail completes it is a
        # paste boundary, and if it does not (the user just pressed escape)
        # the double-escape press above still counts. A bare ESC never
        # completes either marker, so holding it can never swallow a
        # double-escape exit.
        exited = self.escape_tracker.press(text)
        self.pending_marker = '\x1b'

        return KEYSTROKE_EXIT if exited else KEYSTROKE_IDLE

    def _on_pending_marker_char(self, text: str) -> str:
        self.pending_marker += text

        if self.pending_marker == PASTE_START_MARKER:
            self.pending_marker = ''
            self.escape_tracker.reset()
            if self._inside_paste and self._paste_chunks:
                self.buffer.insert_paste(''.join(self._paste_chunks))
                self._paste_chunks.clear()
                self._changed()
            else:
                self._paste_chunks.clear()
            self._inside_paste = True

            return KEYSTROKE_IDLE

        if self.pending_marker == PASTE_END_MARKER:
            # Flush the batched paste chunks into one paste block and trigger
            # a single redraw instead of redrawing on every pasted character.
            self.pending_marker = ''
            self.escape_tracker.reset()
            self._inside_paste = False

            if self._paste_chunks:
                self.buffer.insert_paste(''.join(self._paste_chunks))
                self._paste_chunks.clear()
                self._changed()

            return KEYSTROKE_IDLE

        if not self._is_marker_prefix(self.pending_marker):
            return self.flush_pending_marker()

        return KEYSTROKE_IDLE

    def _on_paste_char(self, text: str) -> None:
        self._paste_chunks.append(text)

    def flush_pending_marker(self) -> str:
        """Return the held bytes to the input when no marker ever completed.

        The escape (and any stray bytes that followed it) were typed by hand. The
        ESC itself is swallowed, like a stray escape, but its double-escape press
        is kept so a second press inside the window still exits; any other bytes
        are replayed through the dispatcher (so a stray newline or backspace
        still acts on the input). A replayed key breaks the pair itself, as it
        normally would. Returns the outcome of the replayed bytes.
        """
        marker = self.pending_marker
        self.pending_marker = ''

        if self._inside_paste:
            if marker:
                self._on_paste_char(marker)
            return KEYSTROKE_IDLE

        outcome = KEYSTROKE_IDLE

        for character in marker:
            if character == '\x1b':
                continue

            replayed = self.feed(character)

            if replayed != KEYSTROKE_IDLE:
                outcome = replayed

        return outcome

    def _changed(self) -> None:
        if self._on_change is not None:
            self._on_change()
