import codecs
import contextlib
import io
import os
import selectors
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import IO

from dandy.shared.cancellation import StopSignal
from dandy.shared.env import build_subprocess_env
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT, truncate_output_keep_ends

_POLL_INTERVAL_SECONDS = 0.1
_STREAM_READ_CHUNK_SIZE = 8192
_DRAIN_POLL_INTERVAL_SECONDS = 0.05
# measured: enough head + tail characters per stream to support line-aligned
# end-keeping truncation while gigabyte-scale output never OOMs Python.
_STREAM_HEAD_BUFFER_LIMIT = OUTPUT_CHARACTER_LIMIT * 2
_STREAM_TAIL_BUFFER_LIMIT = OUTPUT_CHARACTER_LIMIT * 2


class _BoundedStreamBuffer:
    """Capture a text stream keeping bounded head and tail slices in memory."""

    def __init__(
        self,
        head_limit: int = _STREAM_HEAD_BUFFER_LIMIT,
        tail_limit: int = _STREAM_TAIL_BUFFER_LIMIT,
    ) -> None:
        self._head_limit: int = head_limit
        self._tail_limit: int = tail_limit
        self._head_parts: list[str] = []
        self._head_len = 0
        self._tail_parts: deque[str] = deque()
        self._tail_len = 0
        self._omitted_chars = 0
        self._lock: threading.Lock = threading.Lock()

    def feed(self, chunk: str) -> None:
        if not chunk:
            return

        with self._lock:
            if self._head_len < self._head_limit:
                remaining_head = self._head_limit - self._head_len
                head_slice = chunk[:remaining_head]
                self._head_parts.append(head_slice)
                self._head_len += len(head_slice)
                chunk = chunk[remaining_head:]

                if not chunk:
                    return

            self._tail_parts.append(chunk)
            self._tail_len += len(chunk)

            while (
                len(self._tail_parts) > 1
                and self._tail_len - len(self._tail_parts[0]) >= self._tail_limit
            ):
                dropped = self._tail_parts.popleft()
                self._tail_len -= len(dropped)
                self._omitted_chars += len(dropped)

            if self._tail_len > self._tail_limit:
                oldest = self._tail_parts[0]
                excess = self._tail_len - self._tail_limit
                self._tail_parts[0] = oldest[excess:]
                self._tail_len = self._tail_limit
                self._omitted_chars += excess

    def snapshot_text_and_omitted(self) -> tuple[str, int]:
        with self._lock:
            head = ''.join(self._head_parts)
            tail = ''.join(self._tail_parts)
            omitted = self._omitted_chars

        return head + tail, omitted


def _drain_stream_posix(
    stream: IO[bytes], buffer: _BoundedStreamBuffer, drain_stop: threading.Event
) -> None:
    decoder = io.IncrementalNewlineDecoder(
        codecs.getincrementaldecoder('utf-8')(errors='replace'), translate=True
    )
    file_descriptor = stream.fileno()
    with selectors.DefaultSelector() as selector:
        selector.register(file_descriptor, selectors.EVENT_READ)
        while True:
            if drain_stop.is_set():
                break

            events = selector.select(timeout=_DRAIN_POLL_INTERVAL_SECONDS)
            if not events:
                continue

            raw_chunk = os.read(file_descriptor, _STREAM_READ_CHUNK_SIZE)
            if not raw_chunk:
                tail_text = decoder.decode(b'', final=True)
                if tail_text:
                    buffer.feed(tail_text)
                break

            text_chunk = decoder.decode(raw_chunk, final=False)
            if text_chunk:
                buffer.feed(text_chunk)


def _drain_stream(
    stream: IO[bytes] | None, buffer: _BoundedStreamBuffer, drain_stop: threading.Event
) -> None:
    if stream is None:
        return

    try:
        if os.name == 'posix':
            _drain_stream_posix(stream, buffer, drain_stop)
        else:
            decoder = io.IncrementalNewlineDecoder(
                codecs.getincrementaldecoder('utf-8')(errors='replace'), translate=True
            )
            while not drain_stop.is_set():
                raw_chunk = stream.read(_STREAM_READ_CHUNK_SIZE)
                if not raw_chunk:
                    tail_text = decoder.decode(b'', final=True)
                    if tail_text:
                        buffer.feed(tail_text)
                    break

                text_chunk = decoder.decode(raw_chunk, final=False)
                if text_chunk:
                    buffer.feed(text_chunk)
    except (OSError, ValueError):
        pass
    finally:
        with contextlib.suppress(OSError):
            stream.close()


def _kill_process_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == 'posix':
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        taskkill = shutil.which('taskkill')
        if taskkill:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    [taskkill, '/F', '/T', '/PID', str(process.pid)],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )

    with contextlib.suppress(OSError):
        process.kill()

    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        process.wait(timeout=5)


def _wait_for_process(
    process: subprocess.Popen[bytes], timeout_seconds: int, stop_signal: StopSignal | None
) -> tuple[bool, bool]:
    if stop_signal is None:
        try:
            process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            _kill_process_tree(process)
            return False, True
        return False, False

    deadline = time.monotonic() + timeout_seconds
    while True:
        if stop_signal.is_set():
            _kill_process_tree(process)
            return True, False

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            _kill_process_tree(process)
            return False, True

        try:
            process.wait(timeout=min(remaining, _POLL_INTERVAL_SECONDS))
        except subprocess.TimeoutExpired:
            continue
        else:
            return False, False


def run_subprocess(
    command: list[str] | str,
    cwd: Path,
    timeout_seconds: int,
    use_shell: bool = False,
    stop_signal: StopSignal | None = None,
) -> str:
    """Run a command and return its output, never raising.

    Output is capped to `OUTPUT_CHARACTER_LIMIT` characters keeping the first
    and last lines (failure summaries land at the end of long output) with an
    omission marker between them, and combined stdout/stderr are prefixed with
    an exit-code line. When a `stop_signal` is given, the command is polled
    instead of blocked on: if the signal is set while it runs, the process is
    killed and a short error line is returned so the caller can notice the
    stop promptly.
    """
    child_env = build_subprocess_env()
    try:
        if os.name == 'posix':
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=use_shell,
                env=child_env,
                start_new_session=True,
            )
        else:
            creationflags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=use_shell,
                env=child_env,
                creationflags=creationflags,
            )
    except OSError as error:
        return f'Error: failed to run command: {error}'

    stdout_buffer = _BoundedStreamBuffer()
    stderr_buffer = _BoundedStreamBuffer()
    drain_stop = threading.Event()
    stdout_thread = threading.Thread(
        target=_drain_stream, args=(process.stdout, stdout_buffer, drain_stop), daemon=True
    )
    stderr_thread = threading.Thread(
        target=_drain_stream, args=(process.stderr, stderr_buffer, drain_stop), daemon=True
    )
    stdout_thread.start()
    stderr_thread.start()

    stopped = False
    timed_out = False
    try:
        stopped, timed_out = _wait_for_process(process, timeout_seconds, stop_signal)
    finally:
        if stopped or timed_out:
            drain_stop.set()
        stdout_thread.join(timeout=1.0)
        stderr_thread.join(timeout=1.0)
        if stdout_thread.is_alive() or stderr_thread.is_alive():
            drain_stop.set()
            stdout_thread.join(timeout=0.5)
            stderr_thread.join(timeout=0.5)

    if stopped:
        return 'Error: command stopped by user.'

    if timed_out:
        return f'Error: command timed out after {timeout_seconds} seconds.'

    output, stdout_omitted = stdout_buffer.snapshot_text_and_omitted()
    error_output, stderr_omitted = stderr_buffer.snapshot_text_and_omitted()

    if output and error_output:
        combined = f'STDOUT:\n{output}\nSTDERR:\n{error_output}'
    elif error_output:
        combined = f'STDERR:\n{error_output}'
    else:
        combined = output

    extra_omitted = stdout_omitted + stderr_omitted
    if len(combined) > OUTPUT_CHARACTER_LIMIT or extra_omitted > 0:
        combined = truncate_output_keep_ends(combined, extra_omitted=extra_omitted)

    return f'Exit code: {process.returncode}\n{combined}'
