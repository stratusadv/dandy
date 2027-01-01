import subprocess
import threading
import time

import pytest

from dandy_ide.domain.explorer import CHANGE_SCOPE_UNSTAGED, GitStatusResult
from dandy_ide.infrastructure.background_worker import GitStatusWorker
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository


@pytest.fixture
def git_repo(tmp_path):
    def git(*args):
        subprocess.run(['git', *args], cwd=tmp_path, check=True, capture_output=True)

    git('init', '-q', '-b', 'main')
    git('config', 'user.email', 'test@example.com')
    git('config', 'user.name', 'Test')
    (tmp_path / 'file.txt').write_text('one\n', encoding='utf-8')
    git('add', '.')
    git('commit', '-q', '-m', 'initial')
    return tmp_path


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _drain_into(results, worker):
    results.extend(worker.collect())
    return results


def test_trigger_computes_changes_with_modified_times_off_the_calling_thread(git_repo):
    (git_repo / 'file.txt').write_text('two\n', encoding='utf-8')
    worker = GitStatusWorker()
    try:
        worker.trigger(git_repo)
        results: list[GitStatusResult] = []
        assert _wait_for(lambda: len(_drain_into(results, worker)) == 1)
        assert len(results) == 1
        result = results[0]
        assert result.root == str(git_repo)
        assert result.is_git_repo
        assert result.changes
        changed = next(item for item in result.changes if item.path == 'file.txt')
        assert changed.scope == CHANGE_SCOPE_UNSTAGED
        assert changed.modified_at is not None
    finally:
        worker.close()


def test_second_trigger_while_in_flight_is_a_no_op(git_repo):
    release = threading.Event()
    started = threading.Event()
    call_count_lock = threading.Lock()
    call_count = 0

    class _SlowRepository(GitCodeRepository):
        def porcelain_status(self):
            nonlocal call_count
            with call_count_lock:
                call_count += 1
            started.set()
            release.wait(5.0)
            return super().porcelain_status()

    worker = GitStatusWorker(repository_factory=_SlowRepository)
    try:
        worker.trigger(git_repo)
        assert started.wait(5.0)
        assert worker.pending
        worker.trigger(git_repo)
        worker.trigger(git_repo)
        release.set()
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 1
        assert call_count == 1
    finally:
        worker.close()


def test_collect_drains_all_and_sorts_by_sequence(git_repo):
    (git_repo / 'a.txt').write_text('one\n', encoding='utf-8')
    worker = GitStatusWorker()
    try:
        worker.trigger(git_repo)
        assert _wait_for(lambda: not worker.pending)
        (git_repo / 'b.txt').write_text('two\n', encoding='utf-8')
        worker.trigger(git_repo)
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 2
        assert [result.sequence for result in results] == [1, 2]
        assert worker.collect() == []
    finally:
        worker.close()


def test_non_git_root_reports_no_git_repo(tmp_path):
    worker = GitStatusWorker()
    try:
        worker.trigger(tmp_path)
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 1
        assert results[0].is_git_repo is False
        assert results[0].changes == ()
    finally:
        worker.close()


def test_failed_job_releases_pending_so_next_trigger_runs(tmp_path):
    attempts = 0
    attempts_lock = threading.Lock()

    class _FailingRepository(GitCodeRepository):
        def porcelain_status(self):
            nonlocal attempts
            with attempts_lock:
                attempts += 1
                current = attempts
            if current == 1:
                raise RuntimeError('simulated crash inside worker')
            return super().porcelain_status()

    worker = GitStatusWorker(repository_factory=_FailingRepository)
    try:
        worker.trigger(tmp_path)
        assert _wait_for(lambda: not worker.pending)
        assert worker.collect() == []
        worker.trigger(tmp_path)
        assert _wait_for(lambda: not worker.pending)
        results = worker.collect()
        assert len(results) == 1
        assert results[0].sequence == 2
    finally:
        worker.close()


def test_close_joins_idle_worker_without_hanging(tmp_path):
    worker = GitStatusWorker()
    worker.trigger(tmp_path)
    assert _wait_for(lambda: not worker.pending)
    worker.collect()
    worker.close(join_timeout=2.0)
    assert not worker.pending


def test_worker_populates_unbounded_file_index_for_git_and_non_git_repos(
    git_repo, tmp_path_factory
):
    (git_repo / '.gitignore').write_text('ignored_dir/\n', encoding='utf-8')
    deep_git = git_repo / 'a' / 'b' / 'c' / 'd' / 'e' / 'f' / 'g' / 'deep.py'
    deep_git.parent.mkdir(parents=True)
    deep_git.write_text('x = 1\n', encoding='utf-8')
    ignored_dir = git_repo / 'ignored_dir'
    ignored_dir.mkdir()
    (ignored_dir / 'secret.txt').write_text('nope\n', encoding='utf-8')

    worker = GitStatusWorker()
    try:
        worker.trigger(git_repo)
        assert _wait_for(lambda: not worker.pending)
        git_results = worker.collect()
        assert len(git_results) == 1
        assert git_results[0].indexed_files is not None
        assert 'a/b/c/d/e/f/g/deep.py' in git_results[0].indexed_files
        assert 'ignored_dir/secret.txt' not in git_results[0].indexed_files

        non_git = tmp_path_factory.mktemp('plain_project')
        deep_plain = non_git / 'x' / 'y' / 'z' / 'w' / 'v' / 'u' / 't' / 'mod.py'
        deep_plain.parent.mkdir(parents=True)
        deep_plain.write_text('y = 2\n', encoding='utf-8')
        (non_git / 'node_modules').mkdir()
        (non_git / 'node_modules' / 'pkg.js').write_text('1\n', encoding='utf-8')
        (non_git / 'x' / 'loop').symlink_to(non_git)

        worker.trigger(non_git)
        assert _wait_for(lambda: not worker.pending)
        plain_results = worker.collect()
        assert len(plain_results) == 1
        assert plain_results[0].is_git_repo is False
        assert plain_results[0].indexed_files is not None
        assert 'x/y/z/w/v/u/t/mod.py' in plain_results[0].indexed_files
        assert 'node_modules/pkg.js' not in plain_results[0].indexed_files
    finally:
        worker.close()
