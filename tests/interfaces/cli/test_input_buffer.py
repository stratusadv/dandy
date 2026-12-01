import io
from unittest import TestCase

from blessed import Terminal

from dandy.interfaces.cli.tui.input_buffer import InputBuffer


class TestInputBufferEditing(TestCase):
    def setUp(self) -> None:
        self.buffer = InputBuffer(
            Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        )

    def test_typing_appends_in_order(self) -> None:
        for character in 'hello':
            self.buffer.insert(character)

        self.assertEqual(self.buffer.text, 'hello')
        self.assertEqual(self.buffer.cursor, 5)

    def test_insert_lands_at_the_cursor_not_the_end(self) -> None:
        self.buffer.replace('hllo')
        self.buffer.move_left()
        self.buffer.move_left()
        self.buffer.move_left()
        self.buffer.insert('e')

        self.assertEqual(self.buffer.text, 'hello')

    def test_backspace_removes_before_the_cursor(self) -> None:
        self.buffer.replace('hcello')
        self.buffer.home()

        for _ in range(2):
            self.buffer.move_right()

        self.assertTrue(self.buffer.backspace())
        self.assertEqual(self.buffer.text, 'hello')
        self.assertEqual(self.buffer.cursor, 1)

        self.assertTrue(self.buffer.backspace())
        self.assertEqual(self.buffer.text, 'ello')

    def test_backspace_at_the_start_does_nothing(self) -> None:
        self.buffer.replace('abc')
        self.buffer.home()

        self.assertFalse(self.buffer.backspace())
        self.assertEqual(self.buffer.text, 'abc')

    def test_delete_removes_at_the_cursor(self) -> None:
        self.buffer.replace('hcello')
        self.buffer.home()
        self.buffer.move_right()

        self.assertTrue(self.buffer.delete())
        self.assertEqual(self.buffer.text, 'hello')
        self.assertEqual(self.buffer.cursor, 1)

    def test_delete_at_the_end_does_nothing(self) -> None:
        self.buffer.replace('abc')

        self.assertFalse(self.buffer.delete())
        self.assertEqual(self.buffer.text, 'abc')

    def test_left_and_right_stop_at_the_ends(self) -> None:
        self.buffer.replace('ab')

        self.assertTrue(self.buffer.move_left())
        self.assertTrue(self.buffer.move_left())
        self.assertFalse(self.buffer.move_left())

        self.assertTrue(self.buffer.move_right())
        self.assertTrue(self.buffer.move_right())
        self.assertFalse(self.buffer.move_right())

    def test_home_and_end_jump_the_line(self) -> None:
        self.buffer.replace('abcdef')
        self.buffer.home()

        self.assertEqual(self.buffer.cursor, 0)

        self.buffer.end()

        self.assertEqual(self.buffer.cursor, 6)


class TestInputBufferWordOperations(TestCase):
    def setUp(self) -> None:
        self.buffer = InputBuffer(
            Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO()),
            paste_display=lambda text: '[PASTE]',
        )

    def test_word_left_jumps_to_the_start_of_each_word(self) -> None:
        self.buffer.replace('hello world')

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 6)

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 0)

        self.assertFalse(self.buffer.move_word_left())

    def test_word_left_skips_whitespace_between_words(self) -> None:
        self.buffer.replace('hello   world')
        self.buffer.move_left()
        self.buffer.move_left()

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 8)

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 0)

    def test_word_right_jumps_to_the_end_of_each_word(self) -> None:
        self.buffer.replace('hello world')
        self.buffer.home()

        self.assertTrue(self.buffer.move_word_right())
        self.assertEqual(self.buffer.cursor, 5)

        self.assertTrue(self.buffer.move_word_right())
        self.assertEqual(self.buffer.cursor, 11)

        self.assertFalse(self.buffer.move_word_right())

    def test_word_jumps_cross_a_paste_block_in_one_move(self) -> None:
        for character in 'ab ':
            self.buffer.insert(character)

        self.buffer.insert_paste('line one\nline two\n')

        for character in ' cd':
            self.buffer.insert(character)

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 5)

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 3)

        self.assertTrue(self.buffer.move_word_left())
        self.assertEqual(self.buffer.cursor, 0)

        self.assertTrue(self.buffer.move_word_right())
        self.assertEqual(self.buffer.cursor, 2)

        self.assertTrue(self.buffer.move_word_right())
        self.assertEqual(self.buffer.cursor, 4)

    def test_delete_word_left_removes_the_word_and_the_whitespace_before_it(self) -> None:
        self.buffer.replace('hello world')

        self.assertTrue(self.buffer.delete_word_left())
        self.assertEqual(self.buffer.text, 'hello ')
        self.assertEqual(self.buffer.cursor, 6)

        self.assertTrue(self.buffer.delete_word_left())
        self.assertEqual(self.buffer.text, '')
        self.assertEqual(self.buffer.cursor, 0)

        self.assertFalse(self.buffer.delete_word_left())

    def test_delete_word_left_mid_line_keeps_the_rest_of_the_line(self) -> None:
        self.buffer.replace('one two three')

        for _ in range(6):
            self.buffer.move_left()

        self.assertTrue(self.buffer.delete_word_left())
        self.assertEqual(self.buffer.text, 'one  three')
        self.assertEqual(self.buffer.cursor, 4)

    def test_kill_to_start_removes_everything_before_the_cursor(self) -> None:
        self.buffer.replace('hello world')

        for _ in range(5):
            self.buffer.move_left()

        self.assertTrue(self.buffer.kill_to_start())
        self.assertEqual(self.buffer.text, 'world')
        self.assertEqual(self.buffer.cursor, 0)

        self.assertFalse(self.buffer.kill_to_start())

    def test_kill_to_end_removes_everything_after_the_cursor(self) -> None:
        self.buffer.replace('hello world')
        self.buffer.home()

        for _ in range(5):
            self.buffer.move_right()

        self.assertTrue(self.buffer.kill_to_end())
        self.assertEqual(self.buffer.text, 'hello')
        self.assertEqual(self.buffer.cursor, 5)

        self.assertFalse(self.buffer.kill_to_end())

    def test_word_operations_on_an_empty_buffer_do_nothing(self) -> None:
        self.assertFalse(self.buffer.move_word_left())
        self.assertFalse(self.buffer.move_word_right())
        self.assertFalse(self.buffer.delete_word_left())
        self.assertFalse(self.buffer.kill_to_start())
        self.assertFalse(self.buffer.kill_to_end())


class TestInputBufferPasteBlocks(TestCase):
    def setUp(self) -> None:
        self.buffer = InputBuffer(
            Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO()),
            paste_display=lambda text: '[PASTE]',
        )

    def test_a_paste_is_one_block_that_backspace_removes_at_once(self) -> None:
        self.buffer.insert_paste('line one\nline two\n')
        self.buffer.insert('x')

        self.assertEqual(len(self.buffer.blocks), 2)
        self.buffer.backspace()

        self.assertEqual(self.buffer.text, 'line one\nline two\n')

        self.buffer.backspace()

        self.assertEqual(self.buffer.text, '')

    def test_consecutive_pastes_extend_the_same_block(self) -> None:
        self.buffer.insert_paste('abc')
        self.buffer.insert_paste('def')

        self.assertEqual(self.buffer.blocks, ['abcdef'])

    def test_a_paste_before_the_cursor_is_one_unit_for_the_arrow_keys(self) -> None:
        self.buffer.insert('a')
        self.buffer.insert_paste('big\npaste\n')
        self.buffer.insert('z')

        self.buffer.end()
        self.buffer.move_left()
        self.buffer.move_left()

        self.assertEqual(self.buffer.cursor, 1)

    def test_display_replaces_paste_blocks_with_their_indicator(self) -> None:
        self.buffer.insert('a')
        self.buffer.insert_paste('lots\nof\nlines')

        self.assertEqual(self.buffer.display(), 'a[PASTE]')
        self.assertEqual(self.buffer.text, 'alots\nof\nlines')

    def test_paste_block_positions_survive_an_earlier_removal(self) -> None:
        self.buffer.insert_paste('one')
        self.buffer.insert('x')
        self.buffer.insert_paste('two')
        self.buffer.home()
        self.buffer.move_right()

        self.assertTrue(self.buffer.backspace())

        self.assertEqual(self.buffer.text, 'xtwo')
        self.assertEqual(self.buffer.cursor, 0)
        self.assertEqual(self.buffer.display(), 'x[PASTE]')

        self.buffer.end()
        self.buffer.backspace()

        self.assertEqual(self.buffer.text, 'x')
        self.assertEqual(self.buffer.display(), 'x')

    def test_editing_around_a_paste_keeps_the_paste_intact(self) -> None:
        self.buffer.insert_paste('pasted')
        self.buffer.insert('x')
        self.buffer.home()
        self.buffer.insert('@')

        self.assertEqual(self.buffer.text, '@pastedx')
        self.assertEqual(self.buffer.display(), '@[PASTE]x')


class TestInputBufferGeometry(TestCase):
    WIDTH = 10

    def setUp(self) -> None:
        self.buffer = InputBuffer(
            Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO()),
            paste_display=lambda text: '[P]',
        )

    def test_cell_count_includes_the_prefix(self) -> None:
        self.buffer.replace('abc')

        self.assertEqual(self.buffer.cell_count(2), 5)

    def test_cursor_column_counts_the_prefix_and_the_text_before_it(self) -> None:
        self.buffer.replace('abcd')
        self.buffer.home()
        self.buffer.move_right()

        self.assertEqual(self.buffer.cursor_column(2), 3)

    def test_cursor_column_of_a_paste_counts_the_indicator_not_the_payload(self) -> None:
        self.buffer.insert_paste('lots\nand\nlots')
        self.buffer.insert('x')

        self.assertEqual(self.buffer.cursor_column(2), 6)

    def test_cursor_position_reports_the_wrapped_row(self) -> None:
        self.buffer.replace('abcdefghijklmno')
        self.buffer.home()

        self.assertEqual(self.buffer.cursor_position(2, self.WIDTH), (0, 3))

        for _ in range(8):
            self.buffer.move_right()

        # eight cells in from column 2 is cell 10: mid-text, so the eager
        # per-row paint has already started the next row — the caret sits on
        # the first cell of row 1.
        self.assertEqual(self.buffer.cursor_position(2, self.WIDTH), (1, 1))

        self.buffer.move_right()

        self.assertEqual(self.buffer.cursor_position(2, self.WIDTH), (1, 2))

    def test_a_full_row_cursor_at_the_end_of_the_text_rests_on_that_row(self) -> None:
        self.buffer.replace('abcdefgh')

        # 2 prefix cells plus 8 characters is exactly one row wide: with the
        # caret at the very end of the text it rests on row 0's last cell,
        # like a real terminal's pending wrap.
        self.assertEqual(self.buffer.cursor_position(2, self.WIDTH), (0, 10))

    def test_visual_line_count_counts_the_wrapped_rows(self) -> None:
        self.assertEqual(self.buffer.visual_line_count(2, self.WIDTH), 1)

        self.buffer.replace('a' * 8)

        self.assertEqual(self.buffer.visual_line_count(2, self.WIDTH), 1)

        self.buffer.insert('a')

        self.assertEqual(self.buffer.visual_line_count(2, self.WIDTH), 2)

    def test_move_to_row_climbs_and_descends_the_wrapped_rows(self) -> None:
        self.buffer.replace('abcdefghijkl')

        self.assertTrue(self.buffer.move_to_row(0, 2, self.WIDTH))

        self.assertEqual(self.buffer.cursor_column(2), 9)

        self.buffer.home()
        self.assertTrue(self.buffer.move_to_row(1, 2, self.WIDTH))

        self.assertGreaterEqual(self.buffer.cursor_column(2), 10)
        self.assertLess(self.buffer.cursor_column(2), 19)

    def test_move_to_row_reports_no_move_within_the_same_row(self) -> None:
        self.buffer.replace('abc')

        self.assertFalse(self.buffer.move_to_row(0, 2, self.WIDTH))
        self.assertEqual(self.buffer.cursor_column(2), 5)
