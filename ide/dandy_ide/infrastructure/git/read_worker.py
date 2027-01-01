from collections.abc import Callable
import queue
import threading

from dandy_ide.domain.ports import GitReadResult
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception


class GitReadWorker:
    """Runs read-only git queries (history, commit diffs, blame, stash diff) off the UI thread."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[tuple[str, int, Callable[[], object]] | None] = queue.Queue()
        self._results: queue.Queue[GitReadResult] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._sequence: int = 0
        self._latest_by_key: dict[str, int] = {}
        self._pending_count: int = 0

    @property
    def pending(self) -> bool:
        with self._lock:
            return self._pending_count > 0

    def submit(self, key: str, work: Callable[[], object]) -> int:
        with self._lock:
            self._sequence += 1
            seq = self._sequence
            self._latest_by_key[key] = seq
            self._pending_count += 1
            self._jobs.put((key, seq, work))
            self._ensure_thread()
            return seq

    def collect(self) -> list[GitReadResult]:
        collected: list[GitReadResult] = []
        while True:
            try:
                collected.append(self._results.get_nowait())
            except queue.Empty:
                break
        return collected

    def request_stop(self) -> None:
        with self._lock:
            if self._thread is None:
                return
            self._jobs.put(None)

    def close(self, join_timeout: float = 2.0) -> None:
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is None:
            return
        self._jobs.put(None)
        thread.join(max(0.0, join_timeout))

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name='dandy-git-reads', daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            key, seq, work = item
            with self._lock:
                superseded = self._latest_by_key.get(key, 0) > seq
            if superseded:
                with self._lock:
                    self._pending_count = max(0, self._pending_count - 1)
                continue
            try:
                payload = work()
                result = GitReadResult(key=key, sequence=seq, payload=payload)
            except Exception as error:
                # Declared worker boundary (verified-live): git read thread reports errors as results instead of terminating.
                record_diagnostic_exception('GitReadWorker', error, context=key)
                result = GitReadResult(
                    key=key,
                    sequence=seq,
                    payload=None,
                    error=str(error).strip() or type(error).__name__,
                )
            self._results.put(result)
            with self._lock:
                self._pending_count = max(0, self._pending_count - 1)
