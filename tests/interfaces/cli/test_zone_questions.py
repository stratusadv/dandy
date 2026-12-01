import io
import threading
import types
from unittest import TestCase, mock

from blessed import Terminal

from dandy.interfaces.cli.tui.active_zone import ActiveZone
from dandy.interfaces.cli.tui.printer import Printer
from dandy.shared.cancellation import StopSignal
from dandy.shared.interaction import QuestionGate
from tests.interfaces.cli.intelligence.screen import MiniScreen, ScreenStdout

WIDTH = 70
HEIGHT = 14


class FakeKey(str):
    def __new__(cls, value: str, name: str | None) -> 'FakeKey':
        obj = super().__new__(cls, value)
        obj.name = name
        obj.is_sequence = False
        return obj


ENTER_KEY = FakeKey('\n', 'KEY_ENTER')


def _chars(text: str) -> list[FakeKey]:
    return [FakeKey(char, None) for char in text]


def _make_terminal() -> Terminal:
    return Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())


class TestZoneQuestionAndStop(TestCase):
    """The mid-turn input row answers a parked question, and escape still stops."""

    def setUp(self) -> None:
        self.screen = MiniScreen(width=WIDTH, height=HEIGHT)
        mock.patch('sys.stdout', new=ScreenStdout(self.screen)).start()
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=True,
        ).start()
        mock.patch('dandy.interfaces.cli.tui.active_zone._stdin_is_tty', return_value=True).start()
        mock.patch.object(Terminal, 'cbreak').start()
        mock.patch(
            'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
        ).start()
        mock.patch('dandy.interfaces.cli.tui.notify.os_desktop_notify').start()
        mock.patch.dict('os.environ', {}, clear=True).start()
        self.addCleanup(mock.patch.stopall)

        self.term = _make_terminal()

    def _printer_with_zone(self, keys: list):
        zone = ActiveZone(self.term, enabled=True)
        zone.enter()
        printer = Printer(self.term)
        printer.attach_zone(zone)

        pending = list(keys)
        zone.term.kbhit = mock.Mock(side_effect=lambda timeout=0: bool(pending))
        zone.term.inkey = mock.Mock(
            side_effect=lambda timeout=None, esc_delay=0.2: pending.pop(0) if pending else ''
        )

        return printer, zone

    def test_a_parked_question_is_answered_from_the_zone_row(self) -> None:
        printer, zone = self._printer_with_zone([*_chars('blue'), ENTER_KEY])
        gate = QuestionGate()
        signal = StopSignal()
        answered = threading.Event()

        def work(update) -> str:
            answer = gate.ask('Which color?', ['red', 'blue'], signal, total=2)
            answered.set()

            return answer

        result = printer.run_timed_task(
            task='pick', work=work, stop_signal=signal, question_gate=gate
        )

        self.assertTrue(answered.is_set())
        self.assertEqual(result, 'blue')
        self.assertEqual(zone.buffer.text, '')
        self.assertEqual(zone.history.entries, [])

        scrollback = '\n'.join(self.screen.line(row) for row in range(HEIGHT - 3))
        self.assertIn('Asking 1 of 2 Questions', scrollback)
        self.assertIn('Which color?', scrollback)

    def test_a_single_question_uses_singular_header_and_preserves_mid_turn_draft(self) -> None:
        printer, zone = self._printer_with_zone([*_chars('blue'), ENTER_KEY])
        zone.buffer.insert('in-progress follow up')
        gate = QuestionGate()
        signal = StopSignal()

        def work(update) -> str:
            return gate.ask('Which color?', ['red', 'blue'], signal)

        result = printer.run_timed_task(
            task='pick', work=work, stop_signal=signal, question_gate=gate
        )

        self.assertEqual(result, 'blue')
        self.assertEqual(zone.buffer.text, 'in-progress follow up')
        self.assertEqual(zone.history.entries, [])

        scrollback = '\n'.join(self.screen.line(row) for row in range(HEIGHT - 3))
        self.assertIn('Asking Question', scrollback)
        self.assertNotIn('Asking 1 of', scrollback)

    def test_a_number_answer_resolves_to_the_choice(self) -> None:
        printer, _zone = self._printer_with_zone([*_chars('2'), ENTER_KEY])
        gate = QuestionGate()
        signal = StopSignal()

        def work(update) -> str:
            return gate.ask('Which color?', ['red', 'blue'], signal)

        self.assertEqual(
            printer.run_timed_task(task='pick', work=work, stop_signal=signal, question_gate=gate),
            'blue',
        )

    def test_double_escape_mid_turn_sets_the_stop_signal(self) -> None:
        printer, _zone = self._printer_with_zone(
            [FakeKey('\x1b\x1b', 'KEY_ALT_ESCAPE'), *_chars('keep typing')]
        )
        signal = StopSignal()
        release = threading.Event()

        def work(update) -> str:
            signal.wait(5)
            release.set()

            return 'stopped'

        result = printer.run_timed_task(task='long', work=work, stop_signal=signal)

        self.assertTrue(signal.is_set())
        self.assertEqual(result, 'stopped')

    def test_a_run_without_a_zone_still_uses_the_plain_loop(self) -> None:
        printer = Printer(self.term)
        gate = QuestionGate()
        signal = StopSignal()
        asked = threading.Event()

        def handler(question, choices, index, total) -> str:
            asked.set()

            return 'blue'

        def work(update) -> str:
            return gate.ask('Which color?', ['red', 'blue'], signal)

        printer.term.inkey = mock.Mock(return_value=types.SimpleNamespace())

        result = printer.run_timed_task(
            task='pick', work=work, stop_signal=signal, question_gate=gate, question_handler=handler
        )

        self.assertTrue(asked.is_set())
        self.assertEqual(result, 'blue')
        self.assertFalse(printer.live_zone.is_active if printer.live_zone else False)
