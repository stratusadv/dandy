import threading
import time
from unittest import TestCase

from dandy.shared.cancellation import StopSignal, stop_signal


class TestStopSignal(TestCase):
    def test_starts_unset(self) -> None:
        signal = StopSignal()

        self.assertFalse(signal.is_set())

    def test_set_marks_the_signal(self) -> None:
        signal = StopSignal()

        signal.set()

        self.assertTrue(signal.is_set())

    def test_clear_resets_the_signal(self) -> None:
        signal = StopSignal()
        signal.set()

        signal.clear()

        self.assertFalse(signal.is_set())

    def test_set_is_visible_from_other_threads(self) -> None:
        signal = StopSignal()
        seen = []

        def worker() -> None:
            signal.set()
            seen.append(signal.is_set())

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()

        self.assertTrue(signal.is_set())
        self.assertEqual(seen, [True])

    def test_wait_returns_true_when_already_set(self) -> None:
        signal = StopSignal()
        signal.set()

        self.assertTrue(signal.wait(timeout_seconds=5))

    def test_wait_returns_false_when_the_timeout_passes(self) -> None:
        signal = StopSignal()

        self.assertFalse(signal.wait(timeout_seconds=0.01))

    def test_wait_wakes_as_soon_as_another_thread_sets_it(self) -> None:
        signal = StopSignal()

        def worker() -> None:
            time.sleep(0.02)
            signal.set()

        thread = threading.Thread(target=worker)
        started_at = time.monotonic()
        thread.start()
        woke_up = signal.wait(timeout_seconds=5)
        thread.join()

        self.assertTrue(woke_up)
        self.assertLess(time.monotonic() - started_at, 1)

    def test_module_level_singleton_is_a_stop_signal(self) -> None:
        self.assertIsInstance(stop_signal, StopSignal)
