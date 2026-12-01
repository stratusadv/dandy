from unittest import TestCase

from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker

WINDOW = 1.0


class TestEscapeTracker(TestCase):
    def test_two_presses_inside_the_window_complete_once(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        self.assertFalse(tracker.press('\x1b', now=0.0))
        self.assertTrue(tracker.press('\x1b', now=0.4))

    def test_two_presses_outside_the_window_never_complete(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        self.assertFalse(tracker.press('\x1b', now=0.0))
        self.assertFalse(tracker.press('\x1b', now=1.5))

    def test_the_window_restarts_from_the_fresh_press_after_it_expires(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        tracker.press('\x1b', now=1.5)

        self.assertTrue(tracker.press('\x1b', now=2.0))

    def test_a_completed_pair_never_reports_again(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        self.assertTrue(tracker.press('\x1b', now=0.1))

        self.assertFalse(tracker.press('\x1b', now=0.2))
        self.assertFalse(tracker.press('\x1b\x1b', now=0.3))
        self.assertTrue(tracker.completed)

    def test_a_combined_quick_press_counts_as_two(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        self.assertTrue(tracker.press('\x1b\x1b', now=0.0))

    def test_any_other_key_breaks_the_pair(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        self.assertFalse(tracker.press('a', now=0.1))
        self.assertFalse(tracker.press('\x1b', now=0.2))

    def test_an_escape_sequence_keystroke_breaks_the_pair(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        self.assertFalse(tracker.press('\x1b[C', now=0.1))
        self.assertFalse(tracker.press('\x1b', now=0.2))

    def test_an_empty_keystroke_changes_nothing(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        self.assertFalse(tracker.press('', now=0.1))
        self.assertTrue(tracker.press('\x1b', now=0.2))

    def test_reset_forgets_a_pending_press_and_a_completed_pair(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        tracker.press('\x1b', now=0.0)
        tracker.reset()
        self.assertFalse(tracker.press('\x1b', now=0.1))

        tracker.press('\x1b', now=10.0)
        tracker.press('\x1b', now=10.1)
        tracker.reset()

        self.assertFalse(tracker.completed)
        self.assertFalse(tracker.press('\x1b', now=20.0))
        self.assertTrue(tracker.press('\x1b', now=20.1))

    def test_the_now_argument_defaults_to_the_real_clock(self) -> None:
        tracker = EscapeTracker(window_seconds=WINDOW)

        self.assertFalse(tracker.press('\x1b'))
        self.assertTrue(tracker.press('\x1b'))
