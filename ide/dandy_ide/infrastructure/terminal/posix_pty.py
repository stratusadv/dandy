from collections import deque
from collections.abc import Callable, Mapping
import contextlib
import errno
import os
from pathlib import Path
import selectors
import signal
import struct
import subprocess
import sys
import threading

from dandy_ide.domain.exceptions import DandyExternalError
from dandy_ide.domain.terminal.session import ShellProfile
from dandy_ide.infrastructure.terminal.shell_resolver import (
    build_terminal_environment,
    discover_shell_profiles,
    resolve_shell_profile,
)

MAX_BUFFERED_OUTPUT_BYTES = 1024 * 1024
READ_CHUNK_BYTES = 8192


def _set_pty_window_size(file_descriptor: int, columns: int, rows: int) -> None:
    if sys.platform == 'win32':
        return
    import fcntl
    import termios

    packed = struct.pack('HHHH', max(1, rows), max(1, columns), 0, 0)
    with contextlib.suppress(OSError):
        fcntl.ioctl(file_descriptor, termios.TIOCSWINSZ, packed)


class PosixPtyProcess:
    """Interactive POSIX PTY child process with bounded non-blocking reader thread."""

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
        if sys.platform == 'win32':
            error_message = 'PosixPtyProcess is unavailable on Windows'
            raise DandyExternalError(error_message)
        import fcntl
        import pty
        import termios

        master_fd, slave_fd = pty.openpty()
        _set_pty_window_size(master_fd, columns, rows)
        resolved_cwd = cwd if cwd and Path(cwd).is_dir() else str(Path.cwd())

        def _attach_controlling_tty() -> None:
            os.setsid()
            fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)

        try:
            self._process = subprocess.Popen(
                command,
                cwd=resolved_cwd,
                env=env,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                # verified-live: Python's subprocess has no TIOCSCTTY flag; calling only setsid +
                # TIOCSCTTY here is required so interactive shells get a controlling TTY and Ctrl+C
                # job control works.
                preexec_fn=_attach_controlling_tty,  # noqa: PLW1509
            )
        except Exception:
            # Declared PTY-cleanup boundary: close both descriptors before re-raising spawn failures.
            os.close(master_fd)
            os.close(slave_fd)
            raise
        finally:
            with contextlib.suppress(OSError):
                os.close(slave_fd)

        os.set_blocking(master_fd, False)
        self._master_fd: int | None = master_fd
        self._wake_callback = wake_callback
        self._lock = threading.Lock()
        self._output_chunks: deque[bytes] = deque()
        self._buffered_bytes: int = 0
        self._wake_notified: bool = False
        self._closed: bool = False
        self._close_signaled: bool = False
        self._exit_code: int | None = None
        self._stop_event = threading.Event()
        self._reader_thread = threading.Thread(
            target=self._read_loop, name=f'dandy-pty-{self._process.pid}', daemon=True
        )
        self._reader_thread.start()

    @property
    def is_alive(self) -> bool:
        if self._exit_code is not None:
            return False
        polled = self._process.poll()
        if polled is not None:
            self._exit_code = polled
            return False
        return not self._closed

    @property
    def exit_code(self) -> int | None:
        if self._exit_code is None:
            polled = self._process.poll()
            if polled is not None:
                self._exit_code = polled
        return self._exit_code

    @property
    def has_foreground_child(self) -> bool:
        if self._closed or self._exit_code is not None:
            return False
        with self._lock:
            file_descriptor = self._master_fd
        if file_descriptor is None:
            return False
        try:
            # verified-live: foreground commands run in a separate process group on the PTY.
            foreground_pgrp = os.tcgetpgrp(file_descriptor)
        except OSError:
            return False
        return foreground_pgrp > 0 and foreground_pgrp != self._process.pid

    def write(self, data: bytes) -> None:
        if not data or self._closed:
            return
        with self._lock:
            file_descriptor = self._master_fd
        if file_descriptor is None:
            return
        view = memoryview(data)
        total_written = 0
        while total_written < len(view):
            try:
                written = os.write(file_descriptor, view[total_written:])
                if written <= 0:
                    break
                total_written += written
            except BlockingIOError:
                selector = selectors.DefaultSelector()
                try:
                    selector.register(file_descriptor, selectors.EVENT_WRITE)
                    ready = selector.select(timeout=0.05)
                    if not ready:
                        break
                finally:
                    selector.close()
            except OSError:
                break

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
        with self._lock:
            file_descriptor = self._master_fd
        if file_descriptor is None or self._closed:
            return
        _set_pty_window_size(file_descriptor, columns, rows)
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(self._process.pid, signal.SIGWINCH)

    def request_close(self) -> None:
        if self._closed or self._close_signaled:
            return
        self._close_signaled = True
        self._stop_event.set()
        if self._process.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(self._process.pid, signal.SIGHUP)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop_event.set()
        if self._process.poll() is None:
            signals_to_send = (
                (signal.SIGTERM,) if self._close_signaled else (signal.SIGHUP, signal.SIGTERM)
            )
            if self._close_signaled:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self._exit_code = self._process.wait(timeout=0.25)
            if self._process.poll() is None:
                for sig in signals_to_send:
                    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                        os.killpg(self._process.pid, sig)
                    try:
                        self._exit_code = self._process.wait(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            if self._process.poll() is None:
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.killpg(self._process.pid, signal.SIGKILL)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self._exit_code = self._process.wait(timeout=0.25)
        else:
            self._exit_code = self._process.returncode

        if self._reader_thread.is_alive() and threading.current_thread() is not self._reader_thread:
            self._reader_thread.join(timeout=0.5)

        with self._lock:
            file_descriptor = self._master_fd
            self._master_fd = None
        if file_descriptor is not None:
            with contextlib.suppress(OSError):
                os.close(file_descriptor)

    def _notify_wake(self) -> None:
        callback = self._wake_callback
        if callback is None:
            return
        with contextlib.suppress(Exception):
            # Declared worker wakeup boundary: callback posts an event to pygame if initialized.
            callback()

    def _read_loop(self) -> None:
        selector = selectors.DefaultSelector()
        try:
            with self._lock:
                file_descriptor = self._master_fd
            if file_descriptor is None:
                return
            selector.register(file_descriptor, selectors.EVENT_READ)
            while not self._stop_event.is_set():
                events = selector.select(timeout=0.05)
                if not events:
                    if self._process.poll() is not None:
                        self._exit_code = self._process.returncode
                        self._notify_wake()
                        break
                    continue
                should_wake = False
                try:
                    chunk = os.read(file_descriptor, READ_CHUNK_BYTES)
                except BlockingIOError:
                    continue
                except OSError as error:
                    if error.errno in (errno.EIO, errno.EBADF):
                        break
                    break
                if not chunk:
                    break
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
            selector.close()
            polled = self._process.poll()
            if polled is not None:
                self._exit_code = polled
            self._notify_wake()


class PosixPtySpawner:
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
    ) -> PosixPtyProcess:
        profile = self.resolve_profile(profile_id)
        command = [profile.command, *profile.args]
        env = build_terminal_environment(
            activate_venv=activate_venv, project_root=project_root, extra_env=extra_env
        )
        return PosixPtyProcess(
            command=command,
            cwd=cwd,
            columns=columns,
            rows=rows,
            env=env,
            wake_callback=wake_callback,
        )
