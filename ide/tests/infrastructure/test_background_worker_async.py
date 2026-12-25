import threading
import time

from dandy_ide.infrastructure.background_worker import GitStatusWorker


class FakeCodeRepository:
    def __init__(self) -> None:
        self.call_thread_ids: list[int] = []
        self._record_lock = threading.Lock()

    def _record_call_thread(self) -> None:
        with self._record_lock:
            self.call_thread_ids.append(threading.get_ident())

    def current_branch(self) -> str | None:
        return "main"

    def status(self) -> str:
        self._record_call_thread()
        return "on branch main"

    def porcelain_status(self) -> str | None:
        self._record_call_thread()
        return " M file.txt\n"

    def diff(self, path=None, staged=False) -> str:
        return ""

    def diff_head(self, path: str) -> str:
        return ""

    def read(self, path: str) -> str:
        return "x = 1\n"


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_trigger_runs_repository_status_calls_off_the_main_thread(tmp_path) -> None:
    repository = FakeCodeRepository()
    worker = GitStatusWorker(repository_factory=lambda root: repository)
    try:
        worker.trigger(tmp_path)
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 1
        assert results[0].changes
    finally:
        worker.close(join_timeout=2.0)

    assert repository.call_thread_ids
    main_thread_id = threading.main_thread().ident
    assert all(
        thread_id != main_thread_id for thread_id in repository.call_thread_ids
    )


def test_trigger_returns_immediately_while_slow_status_is_in_flight(tmp_path) -> None:
    started = threading.Event()
    release = threading.Event()

    class _BlockingRepository(FakeCodeRepository):
        def porcelain_status(self) -> str | None:
            self._record_call_thread()
            started.set()
            release.wait(5.0)
            return " M file.txt\n"

    repository = _BlockingRepository()
    worker = GitStatusWorker(repository_factory=lambda root: repository)
    try:
        trigger_started = time.perf_counter()
        worker.trigger(tmp_path)
        trigger_elapsed = time.perf_counter() - trigger_started

        assert started.wait(5.0)
        assert trigger_elapsed < 0.5, (
            f"trigger() blocked the caller for {trigger_elapsed:.3f}s"
        )
        assert worker.pending
        assert repository.call_thread_ids
        assert repository.call_thread_ids[0] != threading.main_thread().ident

        release.set()
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 1
        assert [item.path for item in results[0].changes] == ["file.txt"]
    finally:
        worker.close(join_timeout=2.0)
