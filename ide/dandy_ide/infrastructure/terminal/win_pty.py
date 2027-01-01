from collections import deque
from collections.abc import Callable, Mapping
import contextlib
from pathlib import Path
import sys
import threading
from typing import Any

from dandy_ide.domain.exceptions import DandyExternalError
from dandy_ide.domain.terminal.session import ShellProfile
from dandy_ide.infrastructure.terminal.shell_resolver import (
    build_terminal_environment,
    discover_shell_profiles,
    resolve_shell_profile,
)

MAX_BUFFERED_OUTPUT_BYTES = 1024 * 1024
WIN_READ_CHUNK_CHARS = 4096


class WinPtyProcess:
    """Interactive Windows ConPTY child process backed by pywinpty."""

    # Dynamic seam: pywinpty is a Windows-only binary package imported lazily at runtime.
    _backend: Any
    _wake_callback: Callable[[], None] | None
    _lock: threading.Lock
    _output_chunks: deque[bytes]
    _buffered_bytes: int
    _wake_notified: bool
    _closed: bool
    _exit_code: int | None
    _stop_event: threading.Event
    _reader_thread: threading.Thread

    def __init__(
        self,
        *,
        command: list[str],
        cwd: str,
        columns: int,
        rows: int,
        env: dict[str, str],
        wake_callback: Callable[[], None] | None = None,
    ) -> None:
        if sys.platform != 'win32':
            error_message = 'WinPtyProcess is only available on Windows'
            raise DandyExternalError(error_message)
        try:
            from winpty import PtyProcess as WinPtyBackend  # type: ignore[import-not-found]
        except ImportError as error:
            error_message = (
                'pywinpty is required for interactive terminals on Windows. '
                'Install with `uv sync --all-packages`.'
            )
            raise DandyExternalError(error_message) from error

        resolved_cwd = cwd if cwd and Path(cwd).is_dir() else str(Path.cwd())
        self._backend = WinPtyBackend.spawn(
            command, cwd=resolved_cwd, env=env, dimensions=(max(1, rows), max(1, columns))
        )
        self._wake_callback = wake_callback
        self._lock = threading.Lock()
        self._output_chunks: deque[bytes] = deque()
        self._buffered_bytes: int = 0
        self._wake_notified: bool = False
        self._closed: bool = False
        self._exit_code: int | None = None
        self._stop_event = threading.Event()
        self._reader_thread = threading.Thread(
            target=self._read_loop, name='dandy-winpty', daemon=True
        )
        self._reader_thread.start()

    @property
    def is_alive(self) -> bool:
        if self._closed or self._exit_code is not None:
            return False
        alive = bool(self._backend.isalive())
        if not alive and self._exit_code is None:
            raw_status = getattr(self._backend, 'exitstatus', None)
            self._exit_code = int(raw_status) if raw_status is not None else 0
        return alive

    @property
    def exit_code(self) -> int | None:
        if self._exit_code is None and not self._backend.isalive():
            raw_status = getattr(self._backend, 'exitstatus', None)
            self._exit_code = int(raw_status) if raw_status is not None else 0
        return self._exit_code

    @property
    def has_foreground_child(self) -> bool:
        return False

    def write(self, data: bytes) -> None:
        if not data or self._closed:
            return
        text = data.decode('utf-8', errors='replace')
        with contextlib.suppress(Exception):
            # Declared ConPTY write boundary: closed pipe raises EOFError/OSError on exit.
            self._backend.write(text)

    def drain_output(self, max_bytes: int = 65536) -> bytes:
        budget = max(1024, max_bytes)
        collected: list[bytes] = []
        taken = 0
        with self._lock:
            while self._output_chunks and taken < budget:
                chunk = self._output_chunks[0]
                remaining = budget - taken
                if len(chunk) <= remaining:
                    self._output_chunks.popleft()
                    collected.append(chunk)
                    taken += len(chunk)
                    self._buffered_bytes -= len(chunk)
                else:
                    collected.append(chunk[:remaining])
                    self._output_chunks[0] = chunk[remaining:]
                    taken += remaining
                    self._buffered_bytes -= remaining
            if not self._output_chunks:
                self._wake_notified = False
        return b''.join(collected)

    def resize(self, columns: int, rows: int) -> None:
        if self._closed:
            return
        with contextlib.suppress(Exception):
            # Declared ConPTY resize boundary: ignore race when process exits mid-resize.
            self._backend.setwinsize(max(1, rows), max(1, columns))

    def request_close(self) -> None:
        if self._closed:
            return
        self._stop_event.set()
        with contextlib.suppress(Exception):
            # Declared best-effort ConPTY teardown boundary.
            self._backend.terminate(force=True)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_event.set()
        with contextlib.suppress(Exception):
            # Declared best-effort ConPTY teardown boundary.
            self._backend.terminate(force=True)
        with contextlib.suppress(Exception):
            self._backend.close()
        raw_status = getattr(self._backend, 'exitstatus', None)
        if self._exit_code is None:
            self._exit_code = int(raw_status) if raw_status is not None else 0
        if self._reader_thread.is_alive() and threading.current_thread() is not self._reader_thread:
            self._reader_thread.join(timeout=0.5)

    def _notify_wake(self) -> None:
        callback = self._wake_callback
        if callback is None:
            return
        with contextlib.suppress(Exception):
            # Declared worker wakeup boundary: callback posts an event to pygame if initialized.
            callback()

    def _read_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    raw = self._backend.read(WIN_READ_CHUNK_CHARS)
                except EOFError:
                    break
                except Exception:
                    # Declared ConPTY reader boundary: handle exit/pipe-close errors cleanly.
                    break
                if not raw:
                    if not self._backend.isalive():
                        break
                    continue
                chunk = (
                    raw.encode('utf-8', errors='replace') if isinstance(raw, str) else bytes(raw)
                )
                should_wake = False
                with self._lock:
                    self._output_chunks.append(chunk)
                    self._buffered_bytes += len(chunk)
                    while self._buffered_bytes > MAX_BUFFERED_OUTPUT_BYTES and self._output_chunks:
                        dropped = self._output_chunks.popleft()
                        self._buffered_bytes -= len(dropped)
                    if not self._wake_notified:
                        self._wake_notified = True
                        should_wake = True
                if should_wake:
                    self._notify_wake()
        finally:
            if not self._backend.isalive():
                raw_status = getattr(self._backend, 'exitstatus', None)
                self._exit_code = int(raw_status) if raw_status is not None else 0
            self._notify_wake()


class WinPtySpawner:
    def available_profiles(self) -> tuple[ShellProfile, ...]:
        return discover_shell_profiles()

    def resolve_profile(self, profile_id: str) -> ShellProfile:
        return resolve_shell_profile(profile_id)

    def spawn(
        self,
        *,
        cwd: str,
        columns: int,
        rows: int,
        profile_id: str = 'auto',
        activate_venv: bool = False,
        project_root: str = '',
        extra_env: Mapping[str, str] | None = None,
        wake_callback: Callable[[], None] | None = None,
    ) -> WinPtyProcess:
        profile = self.resolve_profile(profile_id)
        command = [profile.command, *profile.args]
        env = build_terminal_environment(
            activate_venv=activate_venv, project_root=project_root, extra_env=extra_env
        )
        return WinPtyProcess(
            command=command,
            cwd=cwd,
            columns=columns,
            rows=rows,
            env=env,
            wake_callback=wake_callback,
        )
