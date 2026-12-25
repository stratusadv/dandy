import errno
import io
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import TestCase, mock

from dandy.shared.cancellation import stop_signal
from dandy.shared.jobs import BackgroundJob, JobRegistry


class TestBackgroundJob(TestCase):
    def setUp(self) -> None:
        stop_signal.clear()
        self._temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self._temp_dir.name)

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_output_tail_reads_only_tail_lines_from_large_log(self) -> None:
        log_path = self.temp_path / 'large.log'
        with open(log_path, 'w', encoding='utf-8') as f:
            f.writelines(f'line-{i:04d} ' + 'x' * 60 + '\n' for i in range(5000))

        job = BackgroundJob('1', 'echo', log_path)
        tail = job.output_tail(5)
        lines = tail.splitlines()

        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[0].startswith('line-4995 '))
        self.assertTrue(lines[-1].startswith('line-4999 '))

    def test_output_tail_empty_or_missing_returns_placeholder(self) -> None:
        missing = BackgroundJob('1', 'echo', self.temp_path / 'missing.log')
        self.assertEqual(missing.output_tail(5), '(no output recorded yet)')

        empty_path = self.temp_path / 'empty.log'
        empty_path.write_text('', encoding='utf-8')
        empty = BackgroundJob('2', 'echo', empty_path)
        self.assertEqual(empty.output_tail(5), '(no output recorded yet)')

    def test_short_lived_job_drains_final_pipe_output_before_exiting(self) -> None:
        registry = JobRegistry()
        job = registry.start(
            f'"{sys.executable}" -c "print(\'FINAL_LINE_SENTINEL\', flush=True)"', self.temp_path
        )
        self.addCleanup(registry.kill_all)

        deadline = time.monotonic() + 5.0
        while job.running and time.monotonic() < deadline:
            time.sleep(0.02)

        self.assertFalse(job.running)
        self.assertIn('FINAL_LINE_SENTINEL', job.output_tail(5))

    def test_output_tail_joins_copier_after_process_exit(self) -> None:
        log_path = self.temp_path / 'delayed.log'
        job = BackgroundJob('1', 'echo hi', log_path)
        fake_process = mock.MagicMock()
        fake_process.poll.return_value = 0
        job._process = fake_process

        def delayed_write() -> None:
            time.sleep(0.05)
            log_path.write_text('drained line\n', encoding='utf-8')

        copier = threading.Thread(target=delayed_write, daemon=True)
        job._copier = copier
        copier.start()

        self.assertTrue(job.running)
        self.assertEqual(job.output_tail(5), 'drained line')
        self.assertFalse(job.running)

    def test_distinct_registries_use_isolated_log_paths(self) -> None:
        first_registry = JobRegistry()
        second_registry = JobRegistry()
        self.addCleanup(first_registry.kill_all)
        self.addCleanup(second_registry.kill_all)

        first_job = first_registry.start(
            f'"{sys.executable}" -c "print(\'from-first\', flush=True)"', self.temp_path
        )
        second_job = second_registry.start(
            f'"{sys.executable}" -c "print(\'from-second\', flush=True)"', self.temp_path
        )

        self.assertNotEqual(first_job.log_path, second_job.log_path)

        deadline = time.monotonic() + 5.0
        while (first_job.running or second_job.running) and time.monotonic() < deadline:
            time.sleep(0.02)

        first_registry.kill_all()
        self.assertFalse(first_job.log_path.exists())
        self.assertTrue(second_job.log_path.exists())
        self.assertEqual(second_job.output_tail(5), 'from-second')

    def test_registry_start_preserves_os_error_subclass_and_metadata(self) -> None:
        registry = JobRegistry()
        original_error = FileNotFoundError(errno.ENOENT, 'No such file', '/missing/dir')

        with (
            mock.patch.object(BackgroundJob, 'start', side_effect=original_error),
            self.assertRaises(FileNotFoundError) as context,
        ):
            registry.start('echo hi', self.temp_path)

        self.assertIs(context.exception, original_error)
        self.assertEqual(context.exception.errno, errno.ENOENT)
        self.assertEqual(context.exception.filename, '/missing/dir')

    def test_kill_all_stops_jobs_and_removes_log_files(self) -> None:
        registry = JobRegistry()
        job = registry.start(f'"{sys.executable}" -c "import time; time.sleep(30)"', self.temp_path)
        self.addCleanup(registry.kill_all)

        time.sleep(0.1)
        self.assertTrue(job.running)
        log_path = job.log_path

        registry.kill_all()

        self.assertFalse(job.running)
        self.assertFalse(log_path.exists())
        self.assertEqual(registry.list_jobs(), [])

    def test_concurrent_start_and_kill_all_leaves_no_orphan_jobs(self) -> None:
        registry = JobRegistry()
        self.addCleanup(registry.kill_all)
        started_jobs: list[BackgroundJob] = []
        errors: list[BaseException] = []

        def starter() -> None:
            try:
                job = registry.start(
                    f'"{sys.executable}" -c "import time; time.sleep(30)"', self.temp_path
                )
                started_jobs.append(job)
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=starter) for _ in range(3)]
        for thread in threads:
            thread.start()

        time.sleep(0.02)
        registry.kill_all()

        for thread in threads:
            thread.join(timeout=5.0)

        registry.kill_all()

        self.assertEqual(errors, [])
        self.assertEqual(registry.list_jobs(), [])
        for job in started_jobs:
            self.assertFalse(job.running)

    def test_kill_terminates_grandchild_processes_on_posix(self) -> None:
        if os.name != 'posix':
            self.skipTest('POSIX process group check')

        pid_file = self.temp_path / 'child.pid'
        script_path = self.temp_path / 'spawn_child.py'
        script_path.write_text(
            'import subprocess, sys, time\n'
            'p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
            f'open({str(pid_file)!r}, "w", encoding="utf-8").write(str(p.pid))\n'
            'time.sleep(30)\n',
            encoding='utf-8',
        )
        registry = JobRegistry()
        job = registry.start(f'"{sys.executable}" "{script_path}"', self.temp_path)
        self.addCleanup(registry.kill_all)

        deadline = time.monotonic() + 5.0
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)

        self.assertTrue(pid_file.exists())
        child_pid = int(pid_file.read_text(encoding='utf-8').strip())

        job.kill()
        time.sleep(0.1)

        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)

    def test_kill_terminates_surviving_grandchild_after_leader_exits_on_posix(self) -> None:
        if os.name != 'posix':
            self.skipTest('POSIX process group check')

        pid_file = self.temp_path / 'orphan.pid'
        script_path = self.temp_path / 'spawn_and_exit.py'
        script_path.write_text(
            'import subprocess, sys\n'
            'p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])\n'
            f'open({str(pid_file)!r}, "w", encoding="utf-8").write(str(p.pid))\n',
            encoding='utf-8',
        )
        registry = JobRegistry()
        job = registry.start(f'"{sys.executable}" "{script_path}"', self.temp_path)
        self.addCleanup(registry.kill_all)

        deadline = time.monotonic() + 5.0
        while (not pid_file.exists() or job._process_running) and time.monotonic() < deadline:
            time.sleep(0.05)

        self.assertTrue(pid_file.exists())
        self.assertFalse(job._process_running)
        child_pid = int(pid_file.read_text(encoding='utf-8').strip())

        job.kill()
        time.sleep(0.1)

        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)

    def test_kill_closes_stdout_on_non_posix_to_unblock_copier(self) -> None:
        log_path = self.temp_path / 'non_posix.log'
        job = BackgroundJob('1', 'echo hi', log_path)
        unblocked = threading.Event()

        class _BlockingStdout(io.RawIOBase):
            def read(self, size: int = -1) -> bytes:
                unblocked.wait(timeout=5.0)
                raise ValueError('closed')

            def close(self) -> None:
                unblocked.set()
                super().close()

        fake_process = mock.MagicMock()
        fake_process.poll.return_value = None
        fake_process.stdout = _BlockingStdout()
        job._process = fake_process

        with mock.patch('dandy.shared.jobs.os.name', 'nt'):
            copier = threading.Thread(target=job._copy_output, daemon=True)
            job._copier = copier
            copier.start()
            time.sleep(0.02)

            job.kill()

        self.assertTrue(unblocked.is_set())
        self.assertFalse(copier.is_alive())
