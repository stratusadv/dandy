import threading
from unittest import TestCase

from dandy.infrastructure.future.executor import DaemonThreadPool
from dandy.infrastructure.future.future import shutdown_futures
from dandy.infrastructure.future.process import process_to_future
from dandy.shared.cancellation import (
    CancellationToken,
    cancellation_scope,
    current_cancellation_token,
)


class TestDaemonThreadPool(TestCase):
    def test_workers_are_daemon_threads(self) -> None:
        pool = DaemonThreadPool(max_workers=2, thread_name_prefix='test-daemon')
        try:
            future = pool.submit(
                lambda: (threading.current_thread().daemon, threading.current_thread().name)
            )
            is_daemon, name = future.result(timeout=2.0)

            self.assertTrue(is_daemon)
            self.assertTrue(name.startswith('test-daemon-'))
        finally:
            self.assertTrue(pool.shutdown(wait=True, timeout_seconds=2.0))

    def test_contextvars_propagate_to_worker_threads(self) -> None:
        pool = DaemonThreadPool(max_workers=2)
        token = CancellationToken()
        try:
            with cancellation_scope(token):
                future = pool.submit(current_cancellation_token)

            self.assertIs(future.result(timeout=2.0), token)
        finally:
            pool.shutdown(wait=True, timeout_seconds=2.0)

    def test_shutdown_with_hung_worker_returns_within_timeout(self) -> None:
        pool = DaemonThreadPool(max_workers=1)
        started = threading.Event()
        release = threading.Event()

        def blocked() -> str:
            started.set()
            release.wait(timeout=5.0)
            return 'done'

        pool.submit(blocked)
        queued = pool.submit(lambda: 'never')
        self.assertTrue(started.wait(timeout=2.0))

        exited = pool.shutdown(wait=True, cancel_futures=True, timeout_seconds=0.05)

        self.assertFalse(exited)
        self.assertTrue(queued.cancelled())
        with self.assertRaises(RuntimeError):
            pool.submit(lambda: 'after-shutdown')

        release.set()

    def test_shutdown_futures_drains_shared_pool_without_poisoning_it(self) -> None:
        future = process_to_future(lambda x: x + 1, 41)
        self.assertEqual(future.get_result(timeout_seconds=2.0), 42)
        self.assertTrue(shutdown_futures(timeout_seconds=1.0))

        follow_up = process_to_future(lambda x: x * 2, 21)
        self.assertEqual(follow_up.get_result(timeout_seconds=2.0), 42)
