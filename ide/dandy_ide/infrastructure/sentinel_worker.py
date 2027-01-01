from collections.abc import Callable
from dataclasses import dataclass
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time
import uuid

from dandy.shared.env import build_subprocess_env
from dandy_ide.domain.agent import ActivityBeat, SentinelResult
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception
from dandy_ide.infrastructure.project.checks import VerificationStep, discover_project_checks
from dandy_ide.infrastructure.workspace_snapshot import (
    build_snapshot_env,
    cleanup_snapshot,
    create_workspace_snapshot,
)
import contextlib

MAX_FAILURE_OUTPUT_CHARS = 2600
DEFAULT_STEP_TIMEOUT_SECONDS = 300.0


def trim_failure_output(stdout: str, stderr: str, *, limit: int = MAX_FAILURE_OUTPUT_CHARS) -> str:
    combined_parts = [part.strip() for part in (stdout, stderr) if part and part.strip()]
    combined = '\n'.join(combined_parts).strip()
    if len(combined) <= limit:
        return combined
    return '... (trimmed earlier output)\n' + combined[-limit:].lstrip()


@dataclass
class _SentinelJobState:
    job_id: str
    cancelled: threading.Event
    process: subprocess.Popen[str] | None = None
    snapshot_dir: Path | None = None
    thread: threading.Thread | None = None
    result: SentinelResult | None = None


class SentinelWorker:
    """Runs deterministic project verification in the background, optionally in a frozen snapshot."""

    def __init__(
        self,
        *,
        checks_discoverer: Callable[[Path], tuple[VerificationStep, ...]] = discover_project_checks,
        timeout_seconds: float = DEFAULT_STEP_TIMEOUT_SECONDS,
        snapshot_base_dir: Path | None = None,
    ) -> None:
        self._discover_checks = checks_discoverer
        self._timeout_seconds = timeout_seconds
        self._snapshot_base_dir = snapshot_base_dir
        self._lock = threading.Lock()
        self._jobs: dict[str, _SentinelJobState] = {}
        self._activity: queue.Queue[ActivityBeat] = queue.Queue()

    def start_verification(
        self, project_root: str, *, use_snapshot: bool = False, label: str = ''
    ) -> str:
        job_id = uuid.uuid4().hex
        state = _SentinelJobState(job_id=job_id, cancelled=threading.Event())
        with self._lock:
            self._jobs[job_id] = state
        thread = threading.Thread(
            target=self._run_job,
            args=(state, Path(project_root).resolve(), use_snapshot, label),
            name=f'dandy-sentinel-{job_id[:8]}',
            daemon=True,
        )
        state.thread = thread
        thread.start()
        return job_id

    def poll(self, job_id: str) -> SentinelResult | None:
        with self._lock:
            state = self._jobs.get(job_id)
            if state is None or state.result is None:
                return None
            result = state.result
            del self._jobs[job_id]
            return result

    def drain_activity(self) -> list[ActivityBeat]:
        beats: list[ActivityBeat] = []
        while True:
            try:
                beats.append(self._activity.get_nowait())
            except queue.Empty:
                return beats

    def cancel(self, job_id: str | None = None) -> None:
        processes: list[subprocess.Popen[str]] = []
        with self._lock:
            targets = (
                [self._jobs[job_id]]
                if job_id is not None and job_id in self._jobs
                else list(self._jobs.values())
            )
            for state in targets:
                state.cancelled.set()
                if state.process is not None and state.process.poll() is None:
                    processes.append(state.process)
        for proc in processes:
            self._terminate_process(proc)

    def close(self, join_timeout: float = 1.5) -> None:
        self.cancel()
        with self._lock:
            threads = [
                state.thread
                for state in self._jobs.values()
                if state.thread is not None and state.thread.is_alive()
            ]
        deadline = time.monotonic() + max(0.0, join_timeout)
        current_thread = threading.current_thread()
        for worker_thread in threads:
            if worker_thread is current_thread:
                continue
            remaining = max(0.0, deadline - time.monotonic())
            worker_thread.join(timeout=remaining)
        with self._lock:
            snapshots: list[Path] = []
            for state in self._jobs.values():
                if state.snapshot_dir is not None:
                    snapshots.append(state.snapshot_dir)
                    state.snapshot_dir = None
        for snap in snapshots:
            with contextlib.suppress(OSError):
                cleanup_snapshot(snap)

    @staticmethod
    def _terminate_process(proc: subprocess.Popen[str]) -> None:
        if os.name != 'nt' and hasattr(os, 'killpg'):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=3.0)
            except ProcessLookupError:
                return
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                else:
                    return
            else:
                return
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except (OSError, subprocess.TimeoutExpired):
            with contextlib.suppress(OSError):
                proc.kill()

    def _run_job(
        self, state: _SentinelJobState, project_root: Path, use_snapshot: bool, label: str
    ) -> None:
        snapshot_dir: Path | None = None
        commands_run: list[str] = []
        try:
            steps = self._discover_checks(project_root)
            if not steps:
                state.result = SentinelResult(
                    success=True,
                    summary='No automated verification commands detected',
                    skipped=True,
                )
                return

            if state.cancelled.is_set():
                state.result = SentinelResult(
                    success=False, summary='Verification cancelled', cancelled=True
                )
                return

            if use_snapshot:
                self._activity.put(
                    ActivityBeat(
                        label='Sentinel',
                        description=f'Creating frozen snapshot for {label or project_root.name}',
                        kind='bot',
                    )
                )
                snapshot_dir = create_workspace_snapshot(
                    project_root, base_dir=self._snapshot_base_dir, label=label or 'verify'
                )
                with self._lock:
                    state.snapshot_dir = snapshot_dir
                work_dir = snapshot_dir
                env = build_snapshot_env(snapshot_dir, base_env=build_subprocess_env())
            else:
                work_dir = project_root
                env = build_subprocess_env()

            for step in steps:
                if state.cancelled.is_set():
                    state.result = SentinelResult(
                        success=False, summary='Verification cancelled', cancelled=True
                    )
                    return

                commands_run.append(step.label)
                self._activity.put(
                    ActivityBeat(
                        label='Sentinel',
                        description=f'Running `{step.label}`'
                        + (' (snapshot)' if use_snapshot else ''),
                        kind='shell',
                    )
                )
                popen_kwargs: dict[str, object] = {}
                if os.name == 'nt':
                    popen_kwargs['creationflags'] = getattr(
                        subprocess, 'CREATE_NEW_PROCESS_GROUP', 0
                    )
                else:
                    popen_kwargs['start_new_session'] = True
                try:
                    proc = subprocess.Popen(
                        list(step.command),
                        cwd=str(work_dir),
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        **popen_kwargs,  # type: ignore[arg-type]
                    )
                except OSError as error:
                    state.result = SentinelResult(
                        success=False,
                        summary=f'Failed to start `{step.label}`: {error}',
                        failure_output=str(error),
                        commands_run=tuple(commands_run),
                    )
                    return

                with self._lock:
                    state.process = proc

                try:
                    stdout, stderr = proc.communicate(timeout=self._timeout_seconds)
                except subprocess.TimeoutExpired:
                    self._terminate_process(proc)
                    state.result = SentinelResult(
                        success=False,
                        summary=f'`{step.label}` timed out after {int(self._timeout_seconds)}s',
                        failure_output=f'Command `{step.label}` exceeded timeout of {int(self._timeout_seconds)}s.',
                        commands_run=tuple(commands_run),
                    )
                    return
                finally:
                    with self._lock:
                        state.process = None

                if state.cancelled.is_set():
                    state.result = SentinelResult(
                        success=False, summary='Verification cancelled', cancelled=True
                    )
                    return

                if proc.returncode != 0:
                    trimmed = trim_failure_output(stdout or '', stderr or '')
                    state.result = SentinelResult(
                        success=False,
                        summary=f'`{step.label}` failed (exit {proc.returncode})',
                        failure_output=trimmed
                        or f'`{step.label}` exited with code {proc.returncode}.',
                        commands_run=tuple(commands_run),
                    )
                    return

            summary_cmds = ', '.join(commands_run)
            state.result = SentinelResult(
                success=True, summary=f'Passed ({summary_cmds})', commands_run=tuple(commands_run)
            )
        except Exception as error:
            # Declared worker boundary (verified-live): sentinel thread reports failures as SentinelResult instead of terminating.
            record_diagnostic_exception('SentinelWorker', error, context=label or state.job_id[:8])
            state.result = SentinelResult(
                success=False,
                summary=f'Sentinel error: {type(error).__name__}: {error}',
                failure_output=f'{type(error).__name__}: {error}',
                commands_run=tuple(commands_run),
            )
        finally:
            if snapshot_dir is not None:
                cleanup_snapshot(snapshot_dir)
                with self._lock:
                    state.snapshot_dir = None
