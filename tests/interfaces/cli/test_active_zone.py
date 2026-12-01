import io
import threading
from unittest import TestCase, mock

from blessed import Terminal

from dandy.interfaces.cli.tui.active_zone import ActiveZone
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.input_buffer import InputBuffer
from dandy.interfaces.cli.tui.input_history import InputHistory
from dandy.interfaces.cli.tui.input_keys import KEYSTROKE_IDLE, KEYSTROKE_SUBMIT, KeyRouter
from dandy.interfaces.cli.tui.printer import Printer
from dandy.shared.cancellation import stop_signal
from tests.interfaces.cli.intelligence.screen import MiniScreen, ScreenStdout

WIDTH = 60
HEIGHT = 12


class FakeKey(str):
    def __new__(cls, value: str, name: str | None, *, is_sequence: bool = False) -> 'FakeKey':
        obj = super().__new__(cls, value)
        obj.name = name
        obj.is_sequence = is_sequence
        return obj


ENTER_KEY = FakeKey('\n', 'KEY_ENTER', is_sequence=True)
BACKSPACE_KEY = FakeKey('\x7f', 'KEY_BACKSPACE', is_sequence=True)
ESCAPE_KEY = FakeKey('\x1b', 'KEY_ESCAPE', is_sequence=True)
LEFT_KEY = FakeKey('\x1b[D', 'KEY_LEFT', is_sequence=True)
RIGHT_KEY = FakeKey('\x1b[C', 'KEY_RIGHT', is_sequence=True)
UP_KEY = FakeKey('\x1b[A', 'KEY_UP', is_sequence=True)
DOWN_KEY = FakeKey('\x1b[B', 'KEY_DOWN', is_sequence=True)
HOME_KEY = FakeKey('\x1b[H', 'KEY_HOME', is_sequence=True)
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


def _stub_keys(target: object, keys: list) -> None:
    """Feed `keys` to the zone's terminal as if the user typed them."""
    pending = list(keys)
    target.term.kbhit = mock.Mock(side_effect=lambda timeout=0: bool(pending))  # type: ignore[attr-defined]
    target.term.inkey = mock.Mock(  # type: ignore[attr-defined]
        side_effect=lambda timeout=None, esc_delay=0.2: pending.pop(0) if pending else ''
    )


class TestKeyRouterEditing(TestCase):
    def setUp(self) -> None:
        term = _make_terminal()
        self.buffer = InputBuffer(term)
        self.history = InputHistory()
        self.router = KeyRouter(
            term=term,
            buffer=self.buffer,
            history=self.history,
            escape_tracker=EscapeTracker(),
            prefix_cells=lambda: 2,
            width=lambda: 80,
        )

    def _feed(self, keys: list) -> list[str]:
        return [self.router.feed(key) for key in keys]

    def test_typing_then_left_inserts_at_the_gap(self) -> None:
        self._feed([*_chars('hlo'), LEFT_KEY, FakeKey('e', None)])

        self.assertEqual(self.buffer.text, 'hleo')

    def test_right_arrow_moves_forward(self) -> None:
        self._feed([*_chars('ab'), HOME_KEY, RIGHT_KEY])

        self.assertEqual(self.buffer.cursor, 1)

    def test_backspace_edits_at_the_cursor(self) -> None:
        self._feed([*_chars('aXb'), LEFT_KEY, BACKSPACE_KEY])

        self.assertEqual(self.buffer.text, 'ab')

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

    def test_double_escape_reports_exit(self) -> None:
        outcomes = self._feed([ESCAPE_KEY, ESCAPE_KEY])

        self.assertIn('exit', outcomes)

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


class TestActiveZoneScreen(TestCase):
    def setUp(self) -> None:
        self.screen = MiniScreen(width=WIDTH, height=HEIGHT)
        self.stdout_patch = mock.patch('sys.stdout', new=ScreenStdout(self.screen))
        self.stdout_patch.start()
        self.addCleanup(self.stdout_patch.stop)

        size_patch = mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
        )
        size_patch.start()
        self.addCleanup(size_patch.stop)

        tty_patch = mock.patch.object(Terminal, 'is_a_tty', True)
        tty_patch.start()
        self.addCleanup(tty_patch.stop)

        stdin_tty_patch = mock.patch(
            'dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True
        )
        stdin_tty_patch.start()
        self.addCleanup(stdin_tty_patch.stop)

        self.zone = ActiveZone(_make_terminal(), enabled=True)
        self.zone.enter()

    def _type(self, keys: list):
        _stub_keys(self.zone, keys)

        return self.zone.pump()

    def _status_row(self) -> int:
        return HEIGHT - 3

    def _prompt_row(self) -> int:
        return HEIGHT - 2

    def test_enter_carves_the_zone_and_paints_the_prompt_row(self) -> None:
        self.assertTrue(self.zone.is_active)
        self.assertEqual(self.screen.line(self._status_row()), '')
        self.assertEqual(self.screen.line(self._prompt_row()), '❯')
        self.assertEqual(self.screen.line(HEIGHT - 1), '')

    def test_scrollback_survives_an_external_scroll_region_reset(self) -> None:
        printer = Printer(self.zone.term)
        printer.attach_zone(self.zone)

        printer.scroll_line('first line')
        self.screen.feed('\x1b[r')
        printer.bold_green_divider()
        printer.scroll_line('second line ' * 12)

        scrollback = '\n'.join(self.screen.line(row) for row in range(HEIGHT - 3))

        self.assertIn('first line', scrollback)
        self.assertIn('─' * WIDTH, scrollback)
        self.assertIn('second line', scrollback)
        self.assertEqual(self.screen.line(self._status_row()), '')
        self.assertEqual(self.screen.line(self._prompt_row()), '❯')

    def test_typing_updates_the_input_row(self) -> None:
        self._type(_chars('hi'))

        self.assertEqual(self.screen.line(self._prompt_row()), '❯ hi')

    def test_arrows_and_interior_backspace_edit_in_place(self) -> None:
        self._type([*_chars('aXb'), LEFT_KEY, BACKSPACE_KEY])

        self.assertEqual(self.screen.line(self._prompt_row()), '❯ ab')

    def test_the_hardware_cursor_follows_typing_and_arrows(self) -> None:
        prefix_cells = self.zone.term.length(self.zone._idle_prefix)

        self._type(_chars('abc'))

        # After typing, the caret sits just past the last character.
        self.assertEqual(self.screen.row, self._prompt_row())
        self.assertEqual(self.screen.col, prefix_cells + 3)

        self._type([LEFT_KEY, LEFT_KEY])

        self.assertEqual(self.screen.row, self._prompt_row())
        self.assertEqual(self.screen.col, prefix_cells + 1)

        self._type([HOME_KEY])

        self.assertEqual(self.screen.col, prefix_cells)

        self._type(_chars('x'))

        self.assertEqual(self.screen.line(self._prompt_row()), '❯ xabc')
        self.assertEqual(self.screen.row, self._prompt_row())
        self.assertEqual(self.screen.col, prefix_cells + 1)

    def test_the_cursor_and_paint_agree_on_a_wrapped_input(self) -> None:
        prefix_cells = self.zone.term.length(self.zone._idle_prefix)
        text = 'y' * (WIDTH - prefix_cells + 1)

        self._type(_chars(text))

        # One cell past the row: the input occupies two visual rows, and the
        # caret (1-based cell 61) is on the second input row at column 1.
        self.assertEqual(self.zone._rows, 4)
        self.assertEqual(self.screen.row, HEIGHT - 2)
        self.assertEqual(self.screen.col, 1)

        self._type([HOME_KEY])

        self.assertEqual(self.screen.row, HEIGHT - 3)
        self.assertEqual(self.screen.col, prefix_cells)

        self._type(_chars('Z'))

        self.assertTrue(self.screen.line(HEIGHT - 3).startswith('❯ Z'))
        self.assertIn('y', self.screen.line(HEIGHT - 2))
        self.assertEqual(self.screen.row, HEIGHT - 3)
        self.assertEqual(self.screen.col, prefix_cells + 1)

    def test_command_suggestions_move_to_their_own_row(self) -> None:
        self._type(_chars('/s'))

        self.assertIn('/sessions', self.screen.line(HEIGHT - 1))
        self.assertNotIn('/sessions', self.screen.line(self._prompt_row()))

    def test_suggestions_are_hidden_during_question_input(self) -> None:
        self.zone.begin_question_input()
        self._type(_chars('/s'))

        self.assertEqual(self.screen.line(HEIGHT - 1), '')

    def test_question_input_preserves_mid_turn_draft_and_skips_history(self) -> None:
        self._type(_chars('draft text'))
        self.zone.begin_question_input()

        self.assertEqual(self.zone.buffer.text, '')

        self._type([*_chars('blue'), ENTER_KEY])
        self.zone.end_question_input()

        self.assertEqual(self.zone.buffer.text, 'draft text')
        self.assertEqual(self.zone.history.entries, [])

    def test_printing_does_not_leave_the_caret_above_the_input_line(self) -> None:
        printer = Printer(self.zone.term)
        printer.attach_zone(self.zone)

        # A scrollback print (the final answer, a completion line, an error)
        # must leave the caret back on the input row, not parked on the
        # region's last row two lines above it.
        printer.scroll_line('Request Completed in 4.2 seconds')

        self.assertEqual(self.screen.row, self._prompt_row())

        printer.output('## Summary\nThe work is done.')

        self.assertEqual(self.screen.row, self._prompt_row())

    def test_submit_echoes_the_line_into_the_scrollback_and_clears_the_row(self) -> None:
        events = self._type([*_chars('hello'), ENTER_KEY])

        self.assertEqual(events.submitted, ['hello'])
        self.assertEqual(self.screen.line(self._prompt_row()), '❯')
        self.assertTrue(
            any(self.screen.line(row).startswith('❯ hello') for row in range(self._status_row()))
        )

    def test_history_survives_submits_and_recalls_with_up(self) -> None:
        self._type([*_chars('one'), ENTER_KEY])
        self._type([*_chars('two'), ENTER_KEY])
        self._type([UP_KEY])

        self.assertEqual(self.screen.line(self._prompt_row()), '❯ two')

    def test_double_escape_reports_the_exit_gesture(self) -> None:
        events = self._type([ESCAPE_KEY, ESCAPE_KEY])

        self.assertTrue(events.escape_pair)

    def test_read_line_returns_none_on_stdin_eof(self) -> None:
        _stub_keys(self.zone, [])

        with mock.patch.object(self.zone.term, 'cbreak'):
            self.assertIsNone(self.zone.read_line())

    def test_queued_count_shows_on_the_status_row(self) -> None:
        self.zone.set_status('✦ musing')
        self.zone.badge_queued()

        status = self.screen.line(self._status_row())

        self.assertIn('musing', status)
        self.assertIn('1 request queued', status)

        self.zone.consume_queued()

        self.assertNotIn('queued', self.screen.line(self._status_row()))

    def test_question_note_shows_on_the_status_row(self) -> None:
        self.zone.set_question_note('Which color?')

        self.assertIn('? Which color?', self.screen.line(self._status_row()))

    def test_over_wide_question_note_renders_truncated_instead_of_vanishing(self) -> None:
        self.zone.set_question_note('Which color ' + 'very-long-option ' * 10)

        status = self.screen.line(self._status_row())

        self.assertIn('? Which color', status)

    def test_a_long_input_grows_the_zone_upward_and_shrinks_back(self) -> None:
        prefix_cells = self.zone.term.length(self.zone._idle_prefix)
        text = 'x' * (WIDTH - prefix_cells + 1)

        self._type(_chars(text))

        # The wrapped input claims a row, so the status row moves up one and the
        # prompt keeps the row directly above the suggestion row.
        self.assertEqual(self.zone._rows, 4)
        self.assertIn('❯ xxx', self.screen.line(HEIGHT - 3))
        self.assertIn('x', self.screen.line(HEIGHT - 2))

        self.zone.buffer.clear()
        self.zone.paint()

        self.assertEqual(self.zone._rows, 3)
        self.assertEqual(self.screen.line(self._status_row()), '')
        self.assertEqual(self.screen.line(self._prompt_row()), '❯')

    def test_shrinking_from_three_wrapped_rows_clears_every_released_row(self) -> None:
        prefix_cells = self.zone.term.length(self.zone._idle_prefix)
        text = 'w' * (WIDTH * 2 + WIDTH - prefix_cells)

        self.zone.set_status('✦ busy')
        self._type(_chars(text))

        self.assertEqual(self.zone._rows, 5)

        self.zone.buffer.clear()
        self.zone.paint()

        self.assertEqual(self.zone._rows, 3)
        self.assertEqual(self.screen.line(HEIGHT - 5), '')
        self.assertEqual(self.screen.line(HEIGHT - 4), '')
        self.assertIn('busy', self.screen.line(self._status_row()))
        self.assertEqual(self.screen.line(self._prompt_row()), '❯')

    def test_segments_reset_sgr_on_bare_reset_and_keep_color_codes_containing_zero(self) -> None:
        reset = '\x1b[m'
        # After the idle prefix closes with '\x1b[m', the next visual segment
        # must not carry the prefix's bold-blue style forward.
        styled_line = f'{self.zone._idle_prefix}' + 'a' * (WIDTH + 5)
        segments = self.zone._segments(styled_line, WIDTH)

        self.assertEqual(len(segments), 2)
        self.assertFalse(segments[1].startswith('\x1b[34m'))
        self.assertNotIn(self.zone.term.bold_blue('')[0:4], segments[1])

        # A color code ending in '0m' (e.g. \x1b[30m) is NOT a reset, so it
        # must stay open across the wrap boundary until \x1b[m or \x1b[0m.
        color_line = f'\x1b[30m{"b" * (WIDTH + 5)}{reset}'
        color_segments = self.zone._segments(color_line, WIDTH)

        self.assertEqual(len(color_segments), 2)
        self.assertTrue(color_segments[1].startswith('\x1b[30m'))


class TestActiveZoneAvailability(TestCase):
    def tearDown(self) -> None:
        mock.patch.stopall()

    def test_a_disabled_zone_never_activates(self) -> None:
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=True,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True).start()

        zone = ActiveZone(_make_terminal(), enabled=False)
        zone.enter()

        self.assertFalse(zone.is_active)

    def test_a_short_screen_keeps_the_plain_prompt(self) -> None:
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=6),
            is_a_tty=True,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True).start()

        zone = ActiveZone(_make_terminal(), enabled=True)
        zone.enter()

        self.assertFalse(zone.is_active)

    def test_non_tty_stdout_keeps_the_plain_prompt(self) -> None:
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=False,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True).start()

        zone = ActiveZone(_make_terminal(), enabled=True)
        zone.enter()

        self.assertFalse(zone.is_active)

    def test_non_tty_stdin_keeps_the_plain_prompt(self) -> None:
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=True,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=False).start()

        zone = ActiveZone(_make_terminal(), enabled=True)
        zone.enter()

        self.assertFalse(zone.is_active)


class TestPrinterZoneRun(TestCase):
    """The zone-shaped run: the story settles above, keys typed mid-turn queue."""

    def setUp(self) -> None:
        self.screen = MiniScreen(width=WIDTH, height=HEIGHT)
        mock.patch('sys.stdout', new=ScreenStdout(self.screen)).start()
        mock.patch.dict('os.environ', {}, clear=True).start()
        mock.patch('dandy.interfaces.cli.tui.notify.os_desktop_notify').start()
        mock.patch(
            'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
        ).start()
        mock.patch.object(Terminal, 'cbreak').start()
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=True,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True).start()
        self.addCleanup(mock.patch.stopall)

    def test_a_request_typed_mid_turn_is_queued_not_interrupting(self) -> None:
        term = _make_terminal()
        zone = ActiveZone(term, enabled=True)
        zone.enter()

        printer = Printer(term)
        printer.attach_zone(zone)

        _stub_keys(zone, [*_chars('more work'), ENTER_KEY])

        typed = threading.Event()
        submitted: list[str] = []

        def on_submit(text: str) -> None:
            submitted.append(text)
            typed.set()

        def work(update) -> str:
            typed.wait(5)

            return 'finished'

        result = printer.run_timed_task(task='first', work=work, on_submit=on_submit)

        self.assertEqual(result, 'finished')
        self.assertEqual(submitted, ['more work'])
        self.assertEqual(zone.buffer.text, '')


class TestCliQueueDrain(TestCase):
    """Queued mid-turn requests go through the ordinary input path when drained."""

    def setUp(self) -> None:
        enabled_patch = mock.patch(
            'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
        )
        enabled_patch.start()
        self.addCleanup(enabled_patch.stop)
        stop_signal.clear()
        self.addCleanup(stop_signal.clear)

    def test_queued_requests_run_in_order_after_the_current_turn(self) -> None:
        from dandy.interfaces.cli.cli import DandyCli
        from dandy.shared.interaction import context_inbox

        with mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])):
            cli = DandyCli.__new__(DandyCli)

        context_inbox.clear()
        self.addCleanup(context_inbox.clear)
        context_inbox.post('second')
        context_inbox.post('third')
        cli.request_queue = ['second', 'third']
        handled: list[str] = []

        with mock.patch.object(
            cli, 'process_user_input', side_effect=lambda text: handled.append(text) or True
        ):
            drained = cli._drain_request_queue()

        self.assertTrue(drained)
        self.assertEqual(handled, ['second', 'third'])
        self.assertEqual(cli.request_queue, [])

    def test_a_command_that_quits_stops_the_drain(self) -> None:
        from dandy.interfaces.cli.cli import DandyCli

        with mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])):
            cli = DandyCli.__new__(DandyCli)

        cli.request_queue = ['/quit', 'never']

        with mock.patch.object(cli, 'process_user_input', return_value=False) as process:
            drained = cli._drain_request_queue()

        self.assertFalse(drained)
        self.assertEqual(process.call_count, 1)
        self.assertEqual(cli.request_queue, ['never'])
