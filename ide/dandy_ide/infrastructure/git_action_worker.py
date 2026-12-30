import queue
import threading
from collections.abc import Callable

from dandy_ide.domain.ports import GitActionResult
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception


class GitActionWorker:
    """Runs mutating and network git actions off the pygame UI thread."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[tuple[str, str, Callable[[], GitActionResult]] | None] = (
            queue.Queue()
        )
        self._results: queue.Queue[GitActionResult] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._active_label: str = ''
        self._pending_count: int = 0

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._pending_count > 0

    @property
    def active_label(self) -> str:
        with self._lock:
            return self._active_label

    def submit(self, action: str, label: str, work: Callable[[], GitActionResult]) -> bool:
        with self._lock:
            if self._pending_count > 0:
                return False
            self._pending_count += 1
            self._active_label = label
            self._jobs.put((action, label, work))
            self._ensure_thread()
            return True

    def collect(self) -> list[GitActionResult]:
        collected: list[GitActionResult] = []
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
        self._thread = threading.Thread(target=self._loop, name='dandy-git-actions', daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            action, _label, work = item
            try:
                result = work()
            except Exception as error:
                # Declared worker boundary (verified-live): git worker thread reports failures as GitActionResult instead of terminating.
                record_diagnostic_exception('GitActionWorker', error, context=action)
                result = GitActionResult(
                    action=action, success=False, error=str(error).strip() or type(error).__name__
                )
            self._results.put(result)
            with self._lock:
                self._pending_count = max(0, self._pending_count - 1)
                if self._pending_count == 0:
                    self._active_label = ''
