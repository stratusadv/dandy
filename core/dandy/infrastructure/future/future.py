from __future__ import annotations

import atexit
import concurrent.futures
import threading
from typing import TYPE_CHECKING, Callable, Generic, TypeVar

from dandy.infrastructure.future.exceptions import FutureExternalError, FutureUsageError
from dandy.infrastructure.future.executor import DaemonThreadPool
from dandy.shared.settings import settings

if TYPE_CHECKING:
    from concurrent.futures import Future

# max_workers must be set before the first submit: the pool starts lazily and
# the size is fixed for the executor's lifetime, so reading the setting once
# here (instead of per future) is what actually takes effect. Workers are
# daemon threads so process exit never blocks in concurrent.futures._python_exit.
thread_pool_executor = DaemonThreadPool(
    max_workers=getattr(settings, 'FUTURES_MAX_WORKERS', 10), thread_name_prefix='dandy-worker'
)

atexit.register(thread_pool_executor.shutdown, wait=False, cancel_futures=True)


def shutdown_futures(
    *, cancel_futures: bool = True, timeout_seconds: float = 2.0, permanent: bool = False
) -> bool:
    """Drain (or permanently shut down) the shared future worker pool within a timeout."""
    if permanent:
        return thread_pool_executor.shutdown(
            wait=True, cancel_futures=cancel_futures, timeout_seconds=timeout_seconds
        )

    return thread_pool_executor.drain(
        cancel_futures=cancel_futures, timeout_seconds=timeout_seconds
    )


R = TypeVar('R')


class AsyncFuture(Generic[R]):
    def __init__(self, callable_: Callable[..., R], *args, **kwargs) -> None:
        self._future: Future | None = thread_pool_executor.submit(callable_, *args, **kwargs)

        self._result: R = None
        self._result_fetched: bool = False
        self._result_timeout: float | None = None
        self._lock: threading.RLock = threading.RLock()

    def cancel(self) -> bool:
        future = self._future
        if future is None:
            return False

        return future.cancel()

    def cancelled(self) -> bool:
        future = self._future
        if future is None:
            return False

        return future.cancelled()

    def done(self) -> bool:
        future = self._future
        if self._result_fetched or future is None:
            return True

        return future.done()

    def get_result(self, timeout_seconds: float | None = None) -> R:
        if timeout_seconds is not None and timeout_seconds <= 0:
            message = f'Future timeout must be greater than 0.0, not {timeout_seconds}'
            raise FutureUsageError(message)

        with self._lock:
            if self._result_fetched:
                return self._result

            future = self._future
            effective_timeout = self._result_timeout if timeout_seconds is None else timeout_seconds

        assert future is not None

        try:
            result: R = future.result(timeout=effective_timeout)
        except concurrent.futures.TimeoutError as error:
            self.cancel()
            message = f'Future timed out after {effective_timeout} seconds'
            raise FutureExternalError(message) from error

        with self._lock:
            if not self._result_fetched:
                self._result = result
                self._result_fetched = True
                self._future = None

            return self._result

    @property
    def result(self) -> R:
        return self.get_result()

    def set_timeout(self, seconds: float | None = None) -> None:
        if seconds is not None and seconds <= 0:
            message = f'Future timeout must be greater than 0.0, not {seconds}'
            raise FutureUsageError(message)

        with self._lock:
            self._result_timeout = seconds
