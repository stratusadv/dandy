import time
import types
from unittest import TestCase, mock

from blessed import Terminal

from dandy.interfaces.cli.tui.active_zone import ActiveZone
from dandy.interfaces.cli.tui.tui import tui
from dandy.shared.interaction import context_inbox
from tests.interfaces.cli.intelligence.screen import MiniScreen, ScreenStdout

WIDTH = 70
HEIGHT = 14


class FakeKey(str):
    def __new__(cls, value: str, name: str) -> 'FakeKey':
        obj = super().__new__(cls, value)
        obj.name = name
        obj.is_sequence = False
        return obj


ENTER_KEY = FakeKey('\n', 'KEY_ENTER')
LEFT_KEY = FakeKey('\x1b[D', 'KEY_LEFT')


def _chars(text: str) -> list[FakeKey]:
    return [FakeKey(char, None) for char in text]


class TestMidTurnQueueEndToEnd(TestCase):
    """A whole zone-shaped REPL session: run, edit a follow-up mid-turn, route it."""

    def setUp(self) -> None:
        self.screen = MiniScreen(width=WIDTH, height=HEIGHT)
        mock.patch('sys.stdout', new=ScreenStdout(self.screen)).start()
        mock.patch.multiple(
            Terminal,
            width=mock.PropertyMock(return_value=WIDTH),
            height=mock.PropertyMock(return_value=HEIGHT),
            is_a_tty=True,
        ).start()
        mock.patch.object(Terminal, 'cbreak').start()
        mock.patch(
            'dandy.interfaces.cli.tui.notify.notifications_enabled', return_value=False
        ).start()
        mock.patch('dandy.interfaces.cli.tui.notify.os_desktop_notify').start()
        mock.patch.dict('os.environ', {}, clear=True).start()
        mock.patch('dandy.interfaces.cli.tui.banner.load_cli_skills', return_value=([], [])).start()
        self.addCleanup(mock.patch.stopall)

        context_inbox.clear()
        self.addCleanup(context_inbox.clear)

        self.original_zone = tui.live_zone

        def restore() -> None:
            tui.live_zone = self.original_zone
            tui.printer.attach_zone(self.original_zone)

        self.addCleanup(restore)

    def _run_session(self, keys: list, fake_turn):
        from dandy.interfaces.cli.cli import DandyCli

        with mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])):
            cli = DandyCli.__new__(DandyCli)

        cli.agent = mock.MagicMock()
        cli.agent.turn.side_effect = fake_turn
        cli.agent.history = mock.MagicMock()
        cli.agent.history.__len__ = mock.Mock(return_value=2)
        cli.agent.last_turn_outcome = 'success'
        cli.session_naming_bot = mock.MagicMock()
        cli.verbose_callback = None
        cli.active_name = 'test-session'
        cli.last_turn_succeeded = True
        cli.request_queue = []
        cli.session_store = mock.MagicMock()

        zone = ActiveZone(Terminal(force_styling='default'), enabled=True)
        pending = list(keys)
        zone.term.kbhit = mock.Mock(side_effect=lambda timeout=0: bool(pending))
        zone.term.inkey = mock.Mock(
            side_effect=lambda timeout=None, esc_delay=0.2: pending.pop(0) if pending else ''
        )

        tui.live_zone = zone
        tui.printer.attach_zone(zone)

        with mock.patch.object(tui.printer, 'welcome'):
            cli.run()

        self.assertFalse(zone.is_active)

        return cli

    def test_a_followup_the_turn_never_consumes_runs_as_the_next_turn(self) -> None:
        keys = [
            *_chars('first request'),
            ENTER_KEY,
            # Typed while the first turn runs: a typo fixed with the arrows
            # before submitting.
            *_chars('second requst'),
            LEFT_KEY,
            LEFT_KEY,
            FakeKey('e', None),
            ENTER_KEY,
            *_chars('/q'),
            ENTER_KEY,
        ]

        turn_texts: list[str] = []

        def fake_turn(text, **kwargs):
            turn_texts.append(text)

            return types.SimpleNamespace(text=f'answer to {text}', done=False)

        with mock.patch.object(
            tui.printer, 'scroll_line', wraps=tui.printer.scroll_line
        ) as scroll_spy:
            cli = self._run_session(keys, fake_turn)

        self.assertEqual(turn_texts, ['first request', 'second request'])
        self.assertEqual(cli.request_queue, [])
        self.assertEqual(context_inbox.drain(), [])
        self.assertTrue(
            any('Added to the running turn' in call.args[0] for call in scroll_spy.call_args_list)
        )

    def test_a_followup_the_turn_consumes_never_becomes_a_second_turn(self) -> None:
        keys = [
            *_chars('first request'),
            ENTER_KEY,
            *_chars('also check the wind'),
            ENTER_KEY,
            *_chars('/q'),
            ENTER_KEY,
        ]

        turn_texts: list[str] = []
        injected: list[str] = []

        def fake_turn(text, **kwargs):
            turn_texts.append(text)

            deadline = time.monotonic() + 2.0

            while not injected and time.monotonic() < deadline:
                injected.extend(context_inbox.drain())
                time.sleep(0.01)

            return types.SimpleNamespace(text=f'answer to {text}', done=False)

        cli = self._run_session(keys, fake_turn)

        self.assertEqual(turn_texts, ['first request'])
        self.assertEqual(injected, ['also check the wind'])
        self.assertEqual(cli.request_queue, [])

    def test_a_command_typed_mid_turn_waits_for_the_turn_to_finish(self) -> None:
        keys = [*_chars('first request'), ENTER_KEY, *_chars('/q'), ENTER_KEY]

        turn_texts: list[str] = []

        def fake_turn(text, **kwargs):
            turn_texts.append(text)

            return types.SimpleNamespace(text=f'answer to {text}', done=False)

        cli = self._run_session(keys, fake_turn)

        self.assertEqual(turn_texts, ['first request'])
        self.assertEqual(cli.request_queue, [])
        self.assertEqual(context_inbox.drain(), [])
