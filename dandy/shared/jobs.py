"""A tiny registry of background shell jobs started by the run_command tool.

The tool loop blocks on subprocesses, so a long test suite forces the model
into nohup/sleep/tail shell gymnastics. Instead, a job spawns here: its
combined output streams to a log file as it runs, and the model polls it with
the job_output tool. Newest-first, capped at JOB_REGISTRY_LIMIT entries; dead
jobs are reaped on access. Process-global like stop_signal, so any tool
instance in any thread sees the same jobs.
"""

import subprocess
import threading
import time
from pathlib import Path
from tempfile import gettempdir

from dandy.shared.cancellation import stop_signal

JOB_REGISTRY_LIMIT = 20


class BackgroundJob:
    def __init__(self, job_id: str, command: str, log_path: Path) -> None:
        self.job_id = job_id
        self.command = command
        self.log_path = log_path
        self.started_at = time.monotonic()
        self._process: subprocess.Popen[bytes] | None = None
        self._copier: threading.Thread | None = None

    def start(self, cwd: Path) -> None:
        use_shell = True

        self._process = subprocess.Popen(
            self.command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, shell=use_shell
        )

        self._copier = threading.Thread(target=self._copy_output, daemon=True)
        self._copier.start()

    def _copy_output(self) -> None:
        if self._process is None or self._process.stdout is None:
            return

        with open(self.log_path, 'wb') as log_file:
            for chunk in iter(lambda: self._process.stdout.read(4096), b''):
                if stop_signal.is_set():
                    self.kill()
                    log_file.write(b'\nJob killed: the run was stopped by the user.\n')
                    break

                log_file.write(chunk)
                log_file.flush()

    @property
    def running(self) -> bool:
        if self._process is None:
            return False

        return self._process.poll() is None

    @property
    def exit_code(self) -> int | None:
        if self._process is None:
            return None

        return self._process.poll()

    def kill(self) -> None:
        if self._process is not None and self.running:
            self._process.kill()
            self._process.wait()

    def output_tail(self, tail_lines: int) -> str:
        try:
            text = self.log_path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            return '(no output recorded yet)'

        lines = text.splitlines()

        return '\n'.join(lines[-tail_lines:]) if lines else '(no output recorded yet)'


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, BackgroundJob] = {}
        self._lock = threading.Lock()
        self._counter = 0

    def _directory(self) -> Path:
        directory = Path(gettempdir()) / 'dandy-jobs'
        directory.mkdir(parents=True, exist_ok=True)

        return directory

    def start(self, command: str, cwd: Path) -> BackgroundJob:
        with self._lock:
            self._counter += 1
            job_id = str(self._counter)

            job = BackgroundJob(job_id, command, self._directory() / f'job-{job_id}.log')

            self._jobs[job_id] = job

            self._evict_oldest()

        try:
            job.start(cwd)
        except OSError as error:
            with self._lock:
                self._jobs.pop(job_id, None)
            raise OSError(error) from error

        return job

    def _evict_oldest(self) -> None:
        while len(self._jobs) > JOB_REGISTRY_LIMIT:
            oldest = next(iter(self._jobs))
            job = self._jobs.pop(oldest)
            job.kill()

    def get(self, job_id: str) -> BackgroundJob | None:
        return self._jobs.get(job_id)

    def list_jobs(self) -> list[BackgroundJob]:
        return list(self._jobs.values())


job_registry = JobRegistry()
