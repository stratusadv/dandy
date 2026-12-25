import threading
from unittest import TestCase

from dandy.shared.cancellation import (
    CancellationToken,
    cancellation_scope,
    check_cancelled,
    current_cancellation_token,
    stop_signal,
    wait_for_cancellation,
)
from dandy.shared.exceptions import RunStoppedError


class TestCancellationToken(TestCase):
    def tearDown(self) -> None:
        stop_signal.clear()

    def test_scoped_token_isolates_concurrent_runs(self) -> None:
        coding_token = CancellationToken()
        discover_token = CancellationToken()
        coding_token.cancel()

        results: dict[str, bool] = {}

        def check_in_scope(name: str, token: CancellationToken) -> None:
            with cancellation_scope(token):
                results[name] = current_cancellation_token().is_cancelled

        threads = [
            threading.Thread(target=check_in_scope, args=('coding', coding_token)),
            threading.Thread(target=check_in_scope, args=('discover', discover_token)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2.0)

        self.assertTrue(results['coding'])
        self.assertFalse(results['discover'])
        self.assertFalse(stop_signal.is_set())

    def test_parent_cancel_propagates_and_wakes_child_wait(self) -> None:
        parent = CancellationToken()
        child = parent.child()

        woke = threading.Event()

        def waiter() -> None:
            if child.wait(timeout_seconds=5.0):
                woke.set()

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        parent.cancel()
        self.assertTrue(woke.wait(timeout=1.0))
        self.assertTrue(child.is_cancelled)

    def test_child_created_after_parent_cancel_starts_cancelled(self) -> None:
        parent = CancellationToken()
        parent.cancel()
        child = parent.child()
        self.assertTrue(child.is_cancelled)

        with self.assertRaises(RunStoppedError):
            child.check()

    def test_check_and_wait_respect_active_scope_and_fallback(self) -> None:
        token = CancellationToken()
        with cancellation_scope(token):
            check_cancelled()
            self.assertFalse(wait_for_cancellation(0.001))
            token.cancel()
            self.assertTrue(wait_for_cancellation(0.001))
            with self.assertRaises(RunStoppedError):
                check_cancelled()

        # Outside scope, falls back to process-default stop_signal.
        self.assertIs(current_cancellation_token(), stop_signal)
        stop_signal.set()
        with self.assertRaises(RunStoppedError):
            check_cancelled()
