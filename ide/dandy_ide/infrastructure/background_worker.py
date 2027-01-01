from dataclasses import dataclass
import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

from dandy_ide.domain.explorer import (
    GitChangeItem,
    GitRepoState,
    GitStatusResult,
    attach_modified_times,
    parse_branch_list,
    parse_porcelain_status,
    parse_stash_list,
)
from dandy_ide.domain.repositories import CodeRepository
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception
from dandy_ide.infrastructure.file.tree import list_project_files
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository

JOB_CLOSE_SENTINEL = None


@dataclass(frozen=True)
class _StatusJob:
    root: str
    sequence: int


class GitStatusWorker:
    def __init__(
        self, repository_factory: Callable[[str | Path], CodeRepository] = GitCodeRepository
    ) -> None:
        self._repository_factory = repository_factory
        self._jobs: queue.Queue[_StatusJob | None] = queue.Queue()
        self._results: queue.Queue[GitStatusResult] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._in_flight_roots: set[str] = set()
        self._repositories: dict[str, CodeRepository] = {}
        self._sequence = 0

    @property
    def pending(self) -> bool:
        with self._lock:
            return bool(self._in_flight_roots)

    @property
    def sequence(self) -> int:
        with self._lock:
            return self._sequence

    def trigger(self, root: str | Path) -> None:
        root_key = str(root)
        with self._lock:
            if root_key in self._in_flight_roots:
                return
            self._sequence += 1
            job = _StatusJob(root=root_key, sequence=self._sequence)
            self._in_flight_roots.add(root_key)
            self._jobs.put(job)
            self._ensure_thread()

    def collect(self) -> list[GitStatusResult]:
        results: list[GitStatusResult] = []
        while True:
            try:
                results.append(self._results.get_nowait())
            except queue.Empty:
                break
        results.sort(key=lambda result: result.sequence)
        return results

    def request_stop(self) -> None:
        with self._lock:
            if self._thread is None:
                return
            self._jobs.put(JOB_CLOSE_SENTINEL)

    def close(self, join_timeout: float = 2.0) -> None:
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is None:
            return
        self._jobs.put(JOB_CLOSE_SENTINEL)
        thread.join(max(0.0, join_timeout))

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._drain_jobs, name='dandy-git-status', daemon=True
        )
        self._thread.start()

    def _drain_jobs(self) -> None:
        while True:
            job = self._jobs.get()
            if job is JOB_CLOSE_SENTINEL:
                return
            try:
                result = self._compute(job)
            except Exception as error:
                # Declared worker boundary (verified-live): an unhandled raise would kill the worker and
                # wedge `pending` forever, so a failed job is dropped and its root released.
                record_diagnostic_exception('GitStatusWorker', error, context=job.root)
                self._release(job.root)
                continue
            self._publish(result)

    def _compute(self, job: _StatusJob) -> GitStatusResult:
        repository = self._repository_for(job.root)
        porcelain_output = repository.porcelain_status()
        if porcelain_output is None:
            return GitStatusResult(
                sequence=job.sequence,
                timestamp=time.monotonic(),
                changes=(),
                root=job.root,
                is_git_repo=False,
                indexed_files=list_project_files(job.root),
            )
        changes: tuple[GitChangeItem, ...] = attach_modified_times(
            Path(job.root), parse_porcelain_status(porcelain_output)
        )
        branch = repository.current_branch()
        ignored_fn = getattr(repository, 'ignored_paths', None)
        ignored = ignored_fn() if callable(ignored_fn) else frozenset()
        list_files_fn = getattr(repository, 'list_files', None)
        indexed_files = list_files_fn() if callable(list_files_fn) else None
        if indexed_files is None:
            indexed_files = list_project_files(job.root)
        ahead_behind_fn = getattr(repository, 'ahead_behind', None)
        ahead_behind = ahead_behind_fn() if callable(ahead_behind_fn) else None
        list_stashes_fn = getattr(repository, 'list_stashes', None)
        stashes = parse_stash_list(list_stashes_fn()) if callable(list_stashes_fn) else ()
        repo_state_fn = getattr(repository, 'repo_state', None)
        if callable(repo_state_fn):
            try:
                repo_state = repo_state_fn(stash_count=len(stashes))
            except TypeError:
                repo_state = repo_state_fn()
        else:
            repo_state = GitRepoState()
        list_branches_fn = getattr(repository, 'list_branches', None)
        branches = parse_branch_list(list_branches_fn()) if callable(list_branches_fn) else None
        if ahead_behind is not None:
            return GitStatusResult(
                sequence=job.sequence,
                timestamp=time.monotonic(),
                changes=changes,
                root=job.root,
                branch=branch,
                ahead_behind=ahead_behind,
                ignored_paths=ignored,
                indexed_files=indexed_files,
                repo_state=repo_state,
                stashes=stashes,
                branches=branches,
            )
        return GitStatusResult(
            sequence=job.sequence,
            timestamp=time.monotonic(),
            changes=changes,
            root=job.root,
            branch=branch,
            ignored_paths=ignored,
            indexed_files=indexed_files,
            repo_state=repo_state,
            stashes=stashes,
            branches=branches,
        )

    def _repository_for(self, root: str) -> CodeRepository:
        with self._lock:
            cached = self._repositories.get(root)
            if cached is not None:
                return cached
        repository = self._repository_factory(root)
        with self._lock:
            existing = self._repositories.get(root)
            if existing is not None:
                return existing
            self._repositories[root] = repository
            return repository

    def _publish(self, result: GitStatusResult) -> None:
        self._results.put(result)
        self._release(result.root)

    def _release(self, root: str) -> None:
        with self._lock:
            self._in_flight_roots.discard(root)
