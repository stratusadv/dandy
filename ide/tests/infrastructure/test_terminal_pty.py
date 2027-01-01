import os
from pathlib import Path
import sys
import time
from types import ModuleType

import pytest

from dandy_ide.domain.terminal.session import TerminalPane
from dandy_ide.infrastructure.terminal.posix_pty import PosixPtyProcess
from dandy_ide.infrastructure.terminal.shell_resolver import (
    build_terminal_environment,
    detect_project_venv,
    discover_shell_profiles,
)
from dandy_ide.infrastructure.terminal.win_pty import WinPtyProcess


def _wait_for_text(
    proc: PosixPtyProcess, pane: TerminalPane, needle: str, timeout: float = 4.0
) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = proc.drain_output()
        if chunk:
            for reply in pane.feed_bytes(chunk):
                if proc.is_alive:
                    proc.write(reply)
        rendered = '\n'.join(pane.screen.plain_text_lines())
        if needle in rendered:
            return rendered
        time.sleep(0.02)
    return '\n'.join(pane.screen.plain_text_lines())


def test_discover_shell_profiles_returns_at_least_one() -> None:
    profiles = discover_shell_profiles()
    assert len(profiles) >= 1
    assert all(profile.command for profile in profiles)


def test_detect_project_venv_and_env(tmp_path: Path) -> None:
    bin_dir = tmp_path / '.venv' / ('Scripts' if sys.platform == 'win32' else 'bin')
    bin_dir.mkdir(parents=True)
    py_exe = bin_dir / ('python.exe' if sys.platform == 'win32' else 'python')
    py_exe.write_text('', encoding='utf-8')

    detected = detect_project_venv(str(tmp_path))
    assert detected == tmp_path / '.venv'

    env = build_terminal_environment(activate_venv=True, project_root=str(tmp_path))
    assert env['VIRTUAL_ENV'] == str(tmp_path / '.venv')
    assert env['PATH'].startswith(str(bin_dir))
    assert env['TERM'] == 'xterm-256color'
    assert env['COLORTERM'] == 'truecolor'
    assert env['TERM_PROGRAM'] == 'DandyIDE'


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX PTY integration test')
def test_posix_pty_roundtrip_resize_and_clean_exit(tmp_path: Path) -> None:
    woke: list[bool] = []
    proc = PosixPtyProcess(
        command=['/bin/sh', '-c', 'printf "HELLO_PTY\\n"; stty size; exit 0'],
        cwd=str(tmp_path),
        columns=92,
        rows=31,
        env=build_terminal_environment(),
        wake_callback=lambda: woke.append(True),
    )
    try:
        collected = bytearray()
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            chunk = proc.drain_output()
            if chunk:
                collected.extend(chunk)
            if not proc.is_alive and b'HELLO_PTY' in collected:
                break
            time.sleep(0.02)
        text = collected.decode('utf-8', errors='replace')
        assert 'HELLO_PTY' in text
        assert '31 92' in text
        assert woke
    finally:
        proc.close()
        assert proc.is_alive is False


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX PTY integration test')
def test_posix_pty_interactive_commands_dynamic_resize_and_sigint(tmp_path: Path) -> None:
    pane = TerminalPane(columns=80, rows=24, cwd=str(tmp_path))
    proc = PosixPtyProcess(
        command=['/bin/sh'],
        cwd=str(tmp_path),
        columns=80,
        rows=24,
        env=build_terminal_environment(),
    )
    child_pid = proc._process.pid
    try:
        # 1. Interactive echo + OSC title (split token so local TTY echo never matches early)
        proc.write(b'printf "\\033]0;live-sh\\007"; echo "READY_"ONE\n')
        text = _wait_for_text(proc, pane, 'READY_ONE')
        assert 'READY_ONE' in text
        assert "can't access tty" not in text
        assert pane.title == 'live-sh'

        # 2. Dynamic resize updates kernel PTY size via TIOCSWINSZ
        pane.screen.resize(110, 35)
        proc.resize(110, 35)
        proc.write(b'stty size; echo "RESIZED_"OK\n')
        text = _wait_for_text(proc, pane, 'RESIZED_OK')
        assert '35 110' in text

        # 3. Ctrl+C (SIGINT) interrupts a running foreground command without killing the shell
        proc.write(b'sleep 30\n')
        time.sleep(0.15)
        proc.write(b'\x03')
        time.sleep(0.15)
        proc.write(b'echo "AFTER_"SIGINT\n')
        text = _wait_for_text(proc, pane, 'AFTER_SIGINT')
        assert 'AFTER_SIGINT' in text
        assert proc.is_alive is True
    finally:
        proc.close()

    # Verify child process exited cleanly (no orphan left behind)
    assert proc.is_alive is False
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX PTY integration test')
def test_posix_pty_handles_large_output_burst_within_frame_budget(tmp_path: Path) -> None:
    # Produce ~150 KB of output quickly and drain in bounded 32 KB slices
    proc = PosixPtyProcess(
        command=[
            '/bin/sh',
            '-c',
            'awk "BEGIN { for (i=1; i<=3000; i++) printf \\"ROW_%04d_XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX\\n\\", i }"',
        ],
        cwd=str(tmp_path),
        columns=80,
        rows=24,
        env=build_terminal_environment(),
    )
    pane = TerminalPane(columns=80, rows=24, max_scrollback=5000)
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            chunk = proc.drain_output(max_bytes=32768)
            assert len(chunk) <= 32768
            if chunk:
                pane.feed_bytes(chunk)
            if not proc.is_alive and not chunk:
                break
            time.sleep(0.01)
        lines = pane.screen.plain_text_lines()
        assert any('ROW_3000_' in line for line in lines)
    finally:
        proc.close()


def test_win_pty_adapter_contract_with_mocked_winpty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FakeWinBackend:
        instances: list['_FakeWinBackend'] = []

        def __init__(
            self, command: list[str], cwd: str, env: dict[str, str], dimensions: tuple[int, int]
        ) -> None:
            self.command = command
            self.cwd = cwd
            self.env = env
            self.dimensions = dimensions
            self.written: list[str] = []
            self.resized: list[tuple[int, int]] = []
            self._chunks: list[str] = ['PS C:\\repo> ok\r\n']
            self._alive = True
            self.exitstatus: int | None = None
            self.terminated = False
            self.closed = False

        @classmethod
        def spawn(
            cls, command: list[str], *, cwd: str, env: dict[str, str], dimensions: tuple[int, int]
        ) -> '_FakeWinBackend':
            inst = cls(command, cwd, env, dimensions)
            cls.instances.append(inst)
            return inst

        def isalive(self) -> bool:
            return self._alive

        def read(self, _chars: int) -> str:
            if self._chunks:
                return self._chunks.pop(0)
            self._alive = False
            self.exitstatus = 0
            raise EOFError

        def write(self, text: str) -> None:
            self.written.append(text)

        def setwinsize(self, rows: int, cols: int) -> None:
            self.resized.append((rows, cols))

        def terminate(self, *, force: bool = False) -> None:
            self.terminated = force
            self._alive = False
            self.exitstatus = 0

        def close(self) -> None:
            self.closed = True

    fake_mod = ModuleType('winpty')
    fake_mod.PtyProcess = _FakeWinBackend  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, 'winpty', fake_mod)
    monkeypatch.setattr('dandy_ide.infrastructure.terminal.win_pty.sys.platform', 'win32')

    woke: list[bool] = []
    proc = WinPtyProcess(
        command=['pwsh', '-NoLogo'],
        cwd=str(tmp_path),
        columns=100,
        rows=30,
        env={'TERM': 'xterm-256color'},
        wake_callback=lambda: woke.append(True),
    )
    try:
        deadline = time.monotonic() + 2.0
        collected = bytearray()
        while time.monotonic() < deadline:
            chunk = proc.drain_output()
            if chunk:
                collected.extend(chunk)
            if b'PS C:\\repo> ok' in collected:
                break
            time.sleep(0.01)
        assert b'PS C:\\repo> ok' in collected
        assert woke

        proc.write(b'dir\r')
        proc.resize(120, 40)
        backend = _FakeWinBackend.instances[-1]
        assert backend.written == ['dir\r']
        assert backend.resized == [(40, 120)]
    finally:
        proc.close()
        backend = _FakeWinBackend.instances[-1]
        assert backend.terminated is True
        assert backend.closed is True
        assert proc.is_alive is False
