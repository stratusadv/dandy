"""A tiny registry of background shell jobs started by the run_command tool.

The tool loop blocks on subprocesses, so a long test suite forces the model
into nohup/sleep/tail shell gymnastics. Instead, a job spawns here: its
combined output streams to a log file as it runs, and the model polls it with
the job_output tool. Newest-first, capped at JOB_REGISTRY_LIMIT entries; dead
jobs are reaped on access. Process-global like stop_signal, so any tool
instance in any thread sees the same jobs.
"""

import atexit
import contextlib
import itertools
import os
import selectors
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import IO

from dandy.shared.cancellation import CancellationToken, current_cancellation_token
from dandy.shared.constants import JOB_LOG_MAX_AGE_HOURS
from dandy.shared.env import build_subprocess_env
from dandy.shared.paths import DandyPaths

JOB_REGISTRY_LIMIT = 20
JOB_LOG_MAX_BYTES = 20 * 1024 * 1024
_MAX_TAIL_SCAN_BYTES = 512 * 1024
_TAIL_READ_CHUNK_BYTES = 8192
_STOP_POLL_INTERVAL_SECONDS = 0.25
_COPIER_JOIN_TIMEOUT_SECONDS = 2.0
_REGISTRY_SEQUENCE = itertools.count(1)


class BackgroundJob:
    def __init__(self, job_id: str, command: str, log_path: Path) -> None:
        self.job_id: str = job_id
        self.command: str = command
        self.log_path: Path = log_path
        self.started_at: float = time.monotonic()
        self._process: subprocess.Popen[bytes] | None = None
        self._pgid: int | None = None
        self._copier: threading.Thread | None = None
        self._cancellation_token: CancellationToken = current_cancellation_token()

    def start(self, cwd: Path) -> None:
        child_env = build_subprocess_env()
        if os.name == 'posix':
            self._process = subprocess.Popen(  # noqa: S602
                self.command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=True,
                env=child_env,
                start_new_session=True,
            )
            self._pgid = self._process.pid
        else:
            creationflags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
            self._process = subprocess.Popen(  # noqa: S602
                self.command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=True,
                env=child_env,
                creationflags=creationflags,
            )

        self._copier = threading.Thread(target=self._copy_output, daemon=True)
        self._copier.start()

    @property
    def _process_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def _copy_output_posix(self, stdout: IO[bytes], log_file: IO[bytes]) -> None:
        file_descriptor = stdout.fileno()
        written_bytes = 0
        truncated = False
        with selectors.DefaultSelector() as selector:
            selector.register(file_descriptor, selectors.EVENT_READ)
            while True:
                if self._cancellation_token.is_set():
                    self.kill()
                    log_file.write(b'\nJob killed: the run was stopped by the user.\n')
                    log_file.flush()
                    break

                events = selector.select(timeout=_STOP_POLL_INTERVAL_SECONDS)
                if not events:
                    if not self._process_running:
                        # verified-live: one final zero-timeout check so bytes
                        # written right before process exit are drained, not dropped.
                        if not selector.select(timeout=0):
                            break
                    else:
                        continue

                chunk = os.read(file_descriptor, 4096)
                if not chunk:
                    break

                if written_bytes < JOB_LOG_MAX_BYTES:
                    allowance = JOB_LOG_MAX_BYTES - written_bytes
                    to_write = chunk[:allowance]
                    log_file.write(to_write)
                    written_bytes += len(to_write)
                    if len(to_write) < len(chunk) and not truncated:
                        truncated = True
                        log_file.write(b'\n[job log truncated at size limit]\n')
                    log_file.flush()

    def _open_private_log_file(self) -> IO[bytes]:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, 'O_NOFOLLOW'):
            flags |= os.O_NOFOLLOW
        file_descriptor = os.open(self.log_path, flags, 0o600)
        return os.fdopen(file_descriptor, 'wb')

    def _copy_output(self) -> None:
        if self._process is None or self._process.stdout is None:
            return

        stdout = self._process.stdout
        try:
            with self._open_private_log_file() as log_file:
                if os.name == 'posix':
                    self._copy_output_posix(stdout, log_file)
                else:
                    written_bytes = 0
                    truncated = False
                    while True:
                        if self._cancellation_token.is_set():
                            self.kill()
                            log_file.write(b'\nJob killed: the run was stopped by the user.\n')
                            log_file.flush()
                            break

                        chunk = stdout.read(4096)
                        if not chunk:
                            break

                        if written_bytes < JOB_LOG_MAX_BYTES:
                            allowance = JOB_LOG_MAX_BYTES - written_bytes
                            to_write = chunk[:allowance]
                            log_file.write(to_write)
                            written_bytes += len(to_write)
                            if len(to_write) < len(chunk) and not truncated:
                                truncated = True
                                log_file.write(b'\n[job log truncated at size limit]\n')
                            log_file.flush()
        except (OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError):
                stdout.close()

    @property
    def running(self) -> bool:
        if self._process is None:
            return False

        if self._process.poll() is None:
            return True

        return self._copier is not None and self._copier.is_alive()

    @property
    def exit_code(self) -> int | None:
        if self._process is None:
            return None

        return self._process.poll()

    def kill(self) -> None:
        process = self._process
        if process is None:
            return

        if os.name == 'posix':
            pgid = self._pgid
            if pgid is not None and pgid != os.getpgrp():
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.killpg(pgid, signal.SIGKILL)

        if process.poll() is None:
            with contextlib.suppress(OSError):
                process.kill()

            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                process.wait(timeout=5)

        self._pgid = None

        if os.name != 'posix' and process.stdout is not None:
            with contextlib.suppress(OSError):
                process.stdout.close()

        copier = self._copier
        if copier is not None and copier.is_alive() and copier is not threading.current_thread():
            copier.join(timeout=_COPIER_JOIN_TIMEOUT_SECONDS)

    def cleanup_log(self) -> None:
        copier = self._copier
        if copier is not None and copier.is_alive() and copier is not threading.current_thread():
            copier.join(timeout=1.0)

        with contextlib.suppress(OSError):
            self.log_path.unlink(missing_ok=True)

    def output_tail(self, tail_lines: int) -> str:
        if tail_lines <= 0:
            return '(no output recorded yet)'

        process = self._process
        copier = self._copier
        if (
            process is not None
            and process.poll() is not None
            and copier is not None
            and copier.is_alive()
            and copier is not threading.current_thread()
        ):
            copier.join(timeout=_COPIER_JOIN_TIMEOUT_SECONDS)

        try:
            with open(self.log_path, 'rb') as log_file:
                log_file.seek(0, os.SEEK_END)
                file_size = log_file.tell()
                if file_size == 0:
                    return '(no output recorded yet)'

                chunks: list[bytes] = []
                position = file_size
                newlines_found = 0
                bytes_scanned = 0

                while (
                    position > 0
                    and newlines_found <= tail_lines
                    and bytes_scanned < _MAX_TAIL_SCAN_BYTES
                ):
                    read_size = min(
                        _TAIL_READ_CHUNK_BYTES, position, _MAX_TAIL_SCAN_BYTES - bytes_scanned
                    )
                    position -= read_size
                    log_file.seek(position)
                    chunk = log_file.read(read_size)
                    chunks.append(chunk)
                    bytes_scanned += len(chunk)
                    newlines_found += chunk.count(b'\n')
        except OSError:
            return '(no output recorded yet)'

        chunks.reverse()
        text = b''.join(chunks).decode('utf-8', errors='replace')
        lines = text.splitlines()

        return '\n'.join(lines[-tail_lines:]) if lines else '(no output recorded yet)'


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, BackgroundJob] = {}
        self._lock: threading.Lock = threading.Lock()
        self._counter: int = 0
        self._generation: int = 0
        self._swept: bool = False
        self._log_prefix: str = f'{os.getpid()}-{id(self)}-{next(_REGISTRY_SEQUENCE)}'

    def _directory(self) -> Path:
        directory = DandyPaths.user_cache_dir() / 'jobs'
        directory.mkdir(parents=True, exist_ok=True)
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                directory.chmod(0o700)
        self._sweep_stale_logs_once(directory)

        return directory

    def _sweep_stale_logs_once(self, directory: Path) -> None:
        """Drop logs left by processes that died before their own cleanup.

        The registry's atexit hook only reaps this process's jobs, so a killed
        process leaves its logs behind in the shared temp directory forever.
        """
        if self._swept:
            return

        self._swept = True
        cutoff = time.time() - JOB_LOG_MAX_AGE_HOURS * 60 * 60

        with contextlib.suppress(OSError):
            for stale_log in directory.glob('*.log'):
                with contextlib.suppress(OSError):
                    if stale_log.is_file() and stale_log.stat().st_mtime < cutoff:
                        stale_log.unlink()

    def start(self, command: str, cwd: Path) -> BackgroundJob:
        with self._lock:
            self._counter += 1
            job_id = str(self._counter)
            generation = self._generation
            job = BackgroundJob(
                job_id, command, self._directory() / f'{self._log_prefix}-job-{job_id}.log'
            )

        job.start(cwd)

        with self._lock:
            if self._generation != generation:
                kill_new_job = True
                evicted: list[BackgroundJob] = []
            else:
                kill_new_job = False
                self._jobs[job_id] = job
                evicted = self._pop_evicted_locked()

        if kill_new_job:
            job.kill()
            job.cleanup_log()
            return job

        for old_job in evicted:
            old_job.kill()
            old_job.cleanup_log()

        return job

    def _pop_evicted_locked(self) -> list[BackgroundJob]:
        evicted: list[BackgroundJob] = []
        while len(self._jobs) > JOB_REGISTRY_LIMIT:
            oldest = next(iter(self._jobs))
            evicted.append(self._jobs.pop(oldest))
        return evicted

    def get(self, job_id: str) -> BackgroundJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list_jobs(self) -> list[BackgroundJob]:
        with self._lock:
            return list(self._jobs.values())

    def kill_all(self) -> None:
        with self._lock:
            self._generation += 1
            jobs = list(self._jobs.values())
            self._jobs.clear()

        for job in jobs:
            job.kill()
            job.cleanup_log()


job_registry = JobRegistry()
atexit.register(job_registry.kill_all)
