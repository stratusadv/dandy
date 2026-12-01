import io
from unittest import TestCase

from blessed import Terminal
from blessed.keyboard import Keystroke

from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.input_buffer import InputBuffer
from dandy.interfaces.cli.tui.input_history import InputHistory
from dandy.interfaces.cli.tui.input_keys import (
    KEYSTROKE_EXIT,
    KEYSTROKE_IDLE,
    KEYSTROKE_SUBMIT,
    KeyRouter,
)


class FakeKey(str):
    def __new__(cls, value: str, name: str | None, *, is_sequence: bool = False) -> 'FakeKey':
        obj = super().__new__(cls, value)
        obj.name = name
        obj.is_sequence = is_sequence
        return obj


class FakeSequence(Keystroke):
    def __new__(cls, value: str, name: str | None = None) -> 'FakeSequence':
        return super().__new__(cls, value, name=name)


ENTER_KEY = FakeKey('\n', 'KEY_ENTER', is_sequence=True)
BACKSPACE_KEY = FakeKey('\x7f', 'KEY_BACKSPACE', is_sequence=True)
DELETE_KEY = FakeKey('\x1b[3~', 'KEY_DC', is_sequence=True)
ESCAPE_KEY = FakeKey('\x1b', 'KEY_ESCAPE', is_sequence=True)
LEFT_KEY = FakeKey('\x1b[D', 'KEY_LEFT', is_sequence=True)
RIGHT_KEY = FakeKey('\x1b[C', 'KEY_RIGHT', is_sequence=True)
UP_KEY = FakeKey('\x1b[A', 'KEY_UP', is_sequence=True)
DOWN_KEY = FakeKey('\x1b[B', 'KEY_DOWN', is_sequence=True)
HOME_KEY = FakeKey('\x1b[H', 'KEY_HOME', is_sequence=True)
END_KEY = FakeKey('\x1b[F', 'KEY_END', is_sequence=True)
CTRL_LEFT_KEY = FakeKey('\x1b[1;5D', 'KEY_CTRL_LEFT', is_sequence=True)
CTRL_RIGHT_KEY = FakeKey('\x1b[1;5C', 'KEY_CTRL_RIGHT', is_sequence=True)
ALT_B_KEY = FakeKey('\x1bb', 'KEY_ALT_B', is_sequence=True)
ALT_F_KEY = FakeKey('\x1bf', 'KEY_ALT_F', is_sequence=True)
CTRL_W_KEY = FakeKey('\x17', 'KEY_CTRL_W', is_sequence=True)
CTRL_U_KEY = FakeKey('\x15', 'KEY_CTRL_U', is_sequence=True)
CTRL_K_KEY = FakeKey('\x0b', 'KEY_CTRL_K', is_sequence=True)


def _chars(text: str) -> list[FakeKey]:
    return [FakeKey(char, None) for char in text]


def _make_terminal() -> Terminal:
    return Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())


class TestKeyRouterEditing(TestCase):
    def setUp(self) -> None:
        self.width = 80
        term = _make_terminal()
        self.buffer = InputBuffer(term)
        self.history = InputHistory()
        self.router = KeyRouter(
            term=term,
            buffer=self.buffer,
            history=self.history,
            escape_tracker=EscapeTracker(),
            prefix_cells=lambda: 2,
            width=lambda: self.width,
        )

    def _feed(self, keys: list) -> list[str]:
        return [self.router.feed(key) for key in keys]

    def test_typing_then_left_inserts_at_the_gap(self) -> None:
        self._feed([*_chars('hlo'), LEFT_KEY, FakeKey('e', None)])

        self.assertEqual(self.buffer.text, 'hleo')

    def test_right_arrow_moves_forward(self) -> None:
        self._feed([*_chars('ab'), HOME_KEY, RIGHT_KEY])

        self.assertEqual(self.buffer.cursor, 1)

    def test_end_key_jumps_to_end(self) -> None:
        self._feed([*_chars('abc'), HOME_KEY, END_KEY])

        self.assertEqual(self.buffer.cursor, 3)

    def test_backspace_edits_at_the_cursor(self) -> None:
        self._feed([*_chars('aXb'), LEFT_KEY, BACKSPACE_KEY])

        self.assertEqual(self.buffer.text, 'ab')

    def test_delete_removes_character_after_cursor(self) -> None:
        self._feed([*_chars('aXb'), LEFT_KEY, LEFT_KEY, DELETE_KEY])

        self.assertEqual(self.buffer.text, 'ab')
        self.assertEqual(self.buffer.cursor, 1)

    def test_enter_submits_a_non_empty_buffer(self) -> None:
        outcomes = self._feed([*_chars('go'), ENTER_KEY])

        self.assertEqual(outcomes[-1], KEYSTROKE_SUBMIT)
        self.assertEqual(self.buffer.text, 'go')

    def test_enter_on_an_empty_line_is_idle(self) -> None:
        self.assertEqual(self.router.feed(ENTER_KEY), KEYSTROKE_IDLE)

    def test_history_recall_walks_up_and_down(self) -> None:
        self.history.push('first')
        self.history.push('second')

        self._feed([UP_KEY])

        self.assertEqual(self.buffer.text, 'second')

        self._feed([UP_KEY])

        self.assertEqual(self.buffer.text, 'first')

        self._feed([DOWN_KEY])

        self.assertEqual(self.buffer.text, 'second')

    def test_the_draft_returns_when_the_walk_comes_back_down(self) -> None:
        self.history.push('older')
        self._feed(_chars('draft'))
        self._feed([UP_KEY])

        self.assertEqual(self.buffer.text, 'older')

        self._feed([DOWN_KEY])

        self.assertEqual(self.buffer.text, 'draft')

    def test_up_and_down_walk_wrapped_rows_before_recalling_history(self) -> None:
        self.width = 12
        self.history.push('older')
        self._feed(_chars('abcdefghijkl'))

        # Cursor is on row 1 (past the 12-cell first row); first UP moves to row 0.
        self._feed([UP_KEY])

        self.assertEqual(self.buffer.text, 'abcdefghijkl')
        self.assertEqual(self.buffer.cursor_position(2, 12)[0], 0)

        # DOWN moves back to row 1 instead of recalling history.
        self._feed([DOWN_KEY])

        self.assertEqual(self.buffer.text, 'abcdefghijkl')
        self.assertEqual(self.buffer.cursor_position(2, 12)[0], 1)

        # Two UPs: row 1 -> row 0 -> history recall.
        self._feed([UP_KEY, UP_KEY])

        self.assertEqual(self.buffer.text, 'older')

    def test_double_escape_reports_exit(self) -> None:
        outcomes = self._feed([ESCAPE_KEY, ESCAPE_KEY])

        self.assertIn(KEYSTROKE_EXIT, outcomes)

    def test_arrow_sequences_never_land_in_the_text(self) -> None:
        self._feed([*_chars('ab'), LEFT_KEY, LEFT_KEY, RIGHT_KEY])

        self.assertEqual(self.buffer.text, 'ab')

    def test_escape_then_left_arrow_moves_cursor_without_inserting_sequence(self) -> None:
        self._feed([*_chars('ab'), ESCAPE_KEY, LEFT_KEY])

        self.assertEqual(self.buffer.text, 'ab')
        self.assertEqual(self.buffer.cursor, 1)

    def test_escape_then_enter_still_submits(self) -> None:
        outcomes = self._feed([*_chars('go'), ESCAPE_KEY, ENTER_KEY])

        self.assertEqual(outcomes[-1], KEYSTROKE_SUBMIT)
        self.assertEqual(self.buffer.text, 'go')

    def test_escape_then_raw_carriage_return_still_submits(self) -> None:
        outcomes = self._feed([*_chars('go'), ESCAPE_KEY, FakeKey('\r', None)])

        self.assertEqual(outcomes[-1], KEYSTROKE_SUBMIT)
        self.assertEqual(self.buffer.text, 'go')

    def test_split_csi_bracketed_paste_markers_capture_newlines_as_one_block(self) -> None:
        outcomes = self._feed(
            [
                ESCAPE_KEY,
                FakeSequence('[200~', 'CSI'),
                *_chars('first\nsecond'),
                ESCAPE_KEY,
                FakeSequence('[201~', 'CSI'),
                ENTER_KEY,
            ]
        )

        self.assertEqual(outcomes[-1], KEYSTROKE_SUBMIT)
        self.assertEqual(self.buffer.text, 'first\nsecond')
        self.assertEqual(len(self.buffer.blocks), 1)

    def test_ctrl_arrows_jump_words(self) -> None:
        self._feed([*_chars('hello world'), CTRL_LEFT_KEY])

        self.assertEqual(self.buffer.cursor, 6)

        self._feed([CTRL_LEFT_KEY])

        self.assertEqual(self.buffer.cursor, 0)

        self._feed([CTRL_RIGHT_KEY, CTRL_RIGHT_KEY])

        self.assertEqual(self.buffer.cursor, 11)

    def test_alt_b_and_f_jump_words(self) -> None:
        self._feed([*_chars('hello world'), ALT_B_KEY])

        self.assertEqual(self.buffer.cursor, 6)

        self._feed([ALT_F_KEY])

        self.assertEqual(self.buffer.cursor, 11)

    def test_unnamed_word_jump_sequences_still_move_and_never_insert(self) -> None:
        self._feed([*_chars('hello world'), FakeKey('\x1b[1;5D', None), FakeKey('\x1bb', None)])

        self.assertEqual(self.buffer.cursor, 0)
        self.assertEqual(self.buffer.text, 'hello world')

    def test_ctrl_w_deletes_the_word_before_the_cursor(self) -> None:
        self._feed([*_chars('hello world'), CTRL_W_KEY])

        self.assertEqual(self.buffer.text, 'hello ')
        self.assertEqual(self.buffer.cursor, 6)

    def test_ctrl_u_kills_to_the_start_of_the_line(self) -> None:
        self._feed([*_chars('hello world'), LEFT_KEY, LEFT_KEY, LEFT_KEY, LEFT_KEY, LEFT_KEY])
        self._feed([CTRL_U_KEY])

        self.assertEqual(self.buffer.text, 'world')
        self.assertEqual(self.buffer.cursor, 0)

    def test_ctrl_k_kills_to_the_end_of_the_line(self) -> None:
        self._feed([*_chars('hello world'), HOME_KEY])
        self._feed([RIGHT_KEY] * 5)
        self._feed([CTRL_K_KEY])

        self.assertEqual(self.buffer.text, 'hello')
        self.assertEqual(self.buffer.cursor, 5)

    def test_control_characters_never_land_in_the_text(self) -> None:
        self._feed([*_chars('ab'), CTRL_W_KEY, CTRL_U_KEY, CTRL_K_KEY])

        self.assertEqual(self.buffer.text, '')
