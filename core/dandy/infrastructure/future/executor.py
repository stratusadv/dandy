"""Shutdown-safe daemon thread pool for Dandy futures.

Unlike ``concurrent.futures.ThreadPoolExecutor``, whose non-daemon workers
register with ``concurrent.futures.thread._python_exit`` and can block process
exit indefinitely when a network or subprocess call is slow to unwind, every
worker here runs with ``daemon=True``. Submitting work captures the caller's
``contextvars.Context`` so scoped ``CancellationToken`` and ``ProjectContext``
bindings propagate automatically into worker threads.
"""

from __future__ import annotations

import concurrent.futures
import contextvars
import itertools
import queue
import threading
import time
from typing import Any, Callable, TypeVar

R = TypeVar('R')

_WorkItem = tuple[
    concurrent.futures.Future[Any],
    contextvars.Context,
    Callable[..., Any],
    tuple[Any, ...],
    dict[str, Any],
]


class DaemonThreadPool:
    """Bounded worker pool using daemon threads and explicit bounded drain/shutdown."""

    def __init__(self, max_workers: int = 10, thread_name_prefix: str = 'dandy-worker') -> None:
        self._max_workers: int = max(1, int(max_workers))
        self._thread_name_prefix: str = thread_name_prefix
        self._queue: queue.SimpleQueue[_WorkItem | None] = queue.SimpleQueue()
        self._lock: threading.Lock = threading.Lock()
        self._workers: list[threading.Thread] = []
        self._worker_counter = itertools.count(1)
        self._active_count: int = 0
        self._pending_count: int = 0
        self._shutdown: bool = False

    @property
    def max_workers(self) -> int:
        return self._max_workers

    @property
    def active_count(self) -> int:
        with self._lock:
            return self._active_count

    @property
    def pending_count(self) -> int:
        with self._lock:
            return self._pending_count

    def submit(
        self, callable_: Callable[..., R], *args: Any, **kwargs: Any
    ) -> concurrent.futures.Future[R]:
        future: concurrent.futures.Future[R] = concurrent.futures.Future()
        captured_context = contextvars.copy_context()

        with self._lock:
            if self._shutdown:
                message = 'Cannot schedule new futures after DaemonThreadPool shutdown.'
                raise RuntimeError(message)

            self._pending_count += 1
            self._queue.put((future, captured_context, callable_, args, kwargs))
            self._maybe_spawn_worker_locked()

        return future

    def _maybe_spawn_worker_locked(self) -> None:
        self._workers = [worker for worker in self._workers if worker.is_alive()]

        if len(self._workers) >= self._max_workers:
            return

        if self._active_count + self._pending_count <= len(self._workers):
            return

        worker_id = next(self._worker_counter)
        worker = threading.Thread(
            target=self._worker_loop, name=f'{self._thread_name_prefix}-{worker_id}', daemon=True
        )
        self._workers.append(worker)
        worker.start()

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()

            if item is None:
                return

            future, captured_context, callable_, args, kwargs = item
            with self._lock:
                self._pending_count = max(0, self._pending_count - 1)
                if not future.set_running_or_notify_cancel():
                    continue
                self._active_count += 1

            try:
                result = captured_context.run(callable_, *args, **kwargs)
            except BaseException as error:
                # Declared worker-thread boundary: forward any task failure to the caller's Future.
                future.set_exception(error)
            else:
                future.set_result(result)
            finally:
                with self._lock:
                    self._active_count -= 1

    def cancel_queued(self) -> int:
        """Cancel all work items currently waiting in the queue."""
        cancelled = 0
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break

            if item is None:
                continue

            with self._lock:
                self._pending_count = max(0, self._pending_count - 1)

            future = item[0]
            if future.cancel():
                cancelled += 1

        return cancelled

    def drain(self, *, cancel_futures: bool = True, timeout_seconds: float | None = 2.0) -> bool:
        """Optionally cancel queued work and wait up to ``timeout_seconds`` for active jobs.

        Leaves the pool usable for subsequent submissions (ideal for multi-session
        apps and test suites). Returns ``True`` when no active or queued work remains.
        """
        if cancel_futures:
            self.cancel_queued()

        deadline = None if timeout_seconds is None else time.monotonic() + max(0.0, timeout_seconds)

        while True:
            if self.active_count == 0 and self.pending_count == 0:
                return True

            if deadline is not None and time.monotonic() >= deadline:
                return False

            time.sleep(0.01)

    def shutdown(
        self,
        wait: bool = False,
        *,
        cancel_futures: bool = True,
        timeout_seconds: float | None = None,
    ) -> bool:
        """Stop accepting work, wake idle workers, and optionally join within a timeout."""
        with self._lock:
            self._shutdown = True
            workers = list(self._workers)

        if cancel_futures:
            self.cancel_queued()

        for _ in workers:
            self._queue.put(None)

        if not wait:
            return all(not worker.is_alive() for worker in workers)

        deadline = None if timeout_seconds is None else time.monotonic() + max(0.0, timeout_seconds)

        for worker in workers:
            if not worker.is_alive():
                continue

            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            worker.join(timeout=remaining)

        return all(not worker.is_alive() for worker in workers)
