from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import threading
import time
from unittest.mock import patch

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.application.terminal_service import TerminalService
from dandy_ide.domain.explorer import GitStatusResult
from dandy_ide.domain.ports import GitActionResult, GitReadResult
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.sentinel_worker import SentinelWorker
from dandy_ide.infrastructure.sqlite_state.repository import SqliteStateRepository
from dandy_ide.infrastructure.terminal import NoopPtySpawner
from dandy_ide.presentation import launcher, mcp_server
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats()


class _FakeClipboard:
    def __init__(self) -> None:
        self.text = ''

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


class _RecordingWorker:
    def __init__(self, *, fail_on_close: bool = False) -> None:
        self.stop_requested = False
        self.closed = False
        self.join_timeouts: list[float] = []
        self._fail_on_close = fail_on_close
        self.pending = False
        self.busy = False
        self.active_label = ''

    def trigger(self, _root: str | Path) -> None:
        pass

    def submit(self, *_args: object, **_kwargs: object) -> int:
        return 1

    def collect(self) -> list[GitStatusResult | GitReadResult | GitActionResult]:
        return []

    def request_stop(self) -> None:
        self.stop_requested = True

    def close(self, join_timeout: float = 2.0) -> None:
        self.join_timeouts.append(join_timeout)
        self.closed = True
        if self._fail_on_close:
            raise RuntimeError('simulated worker close failure')


class _FailingStateRepo:
    def __init__(self) -> None:
        self.closed = False

    def load(self) -> dict[str, object]:
        return {}

    def save(self, _state: dict[str, object]) -> None:
        raise OSError('disk full during shutdown flush')

    def consume_recovery_notice(self) -> str | None:
        return None

    def close(self) -> None:
        self.closed = True


class _TrackingProcess:
    def __init__(self, *, fail_on_close: bool = False) -> None:
        self.request_close_called = False
        self.close_called = False
        self._fail_on_close = fail_on_close
        self.is_alive = True
        self.exit_code: int | None = None

    def write(self, _data: bytes) -> None:
        pass

    def drain_output(self, max_bytes: int = 65536) -> bytes:  # noqa: ARG002
        return b''

    def resize(self, _columns: int, _rows: int) -> None:
        pass

    def request_close(self) -> None:
        self.request_close_called = True

    def close(self) -> None:
        self.close_called = True
        self.is_alive = False
        if self._fail_on_close:
            raise OSError('broken pty')


def _make_app(tmp_path: Path) -> tuple[WorkspaceApp, IdeService]:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStats(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        pty_spawner=NoopPtySpawner(),
    )
    app = WorkspaceApp(size=(1280, 720), fps=0, service=service, clipboard=_FakeClipboard())
    return app, service


def test_ide_service_close_isolates_step_failures_and_fans_out_stops(tmp_path: Path) -> None:
    state_repo = _FailingStateRepo()
    status_worker = _RecordingWorker(fail_on_close=True)
    read_worker = _RecordingWorker()
    action_worker = _RecordingWorker()
    agent = NoopAgentRunner()
    bot = NoopBotRunner()

    agent_closed = False
    bot_closed = False
    original_agent_close = agent.close
    original_bot_close = bot.close

    def _close_agent(wait_timeout: float = 2.0) -> None:
        nonlocal agent_closed
        agent_closed = True
        original_agent_close(wait_timeout=wait_timeout)

    def _close_bot(wait_timeout: float = 1.5) -> None:
        nonlocal bot_closed
        bot_closed = True
        original_bot_close(wait_timeout=wait_timeout)

    agent.close = _close_agent  # type: ignore[method-assign]
    bot.close = _close_bot  # type: ignore[method-assign]

    service = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStats(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=agent,
        bot_runner=bot,
        state_repository=state_repo,  # type: ignore[arg-type]
        status_worker=status_worker,  # type: ignore[arg-type]
        read_worker=read_worker,  # type: ignore[arg-type]
        action_worker=action_worker,  # type: ignore[arg-type]
        pty_spawner=NoopPtySpawner(),
    )
    service.close()

    # Even though state_repo.save() and status_worker.close() raised, every cleanup step still ran
    assert status_worker.stop_requested is True
    assert read_worker.stop_requested is True
    assert action_worker.stop_requested is True
    assert status_worker.closed is True
    assert read_worker.closed is True
    assert action_worker.closed is True
    assert agent_closed is True
    assert bot_closed is True
    assert state_repo.closed is True


def test_sqlite_state_repository_close_checkpoints_wal_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / '.dandy' / 'ide' / 'workspace.db'
    repo = SqliteStateRepository(db_path)
    repo.save(
        {'last_project': str(tmp_path), 'projects': {str(tmp_path): {'active_panel': 'build'}}}
    )
    assert db_path.is_file()

    repo.close()
    repo.close()
    loaded = repo.load()
    assert loaded.get('last_project') == str(tmp_path)


def test_terminal_service_close_fans_out_request_close_and_isolates_failures(
    tmp_path: Path,
) -> None:
    service = TerminalService(project_root=tmp_path, spawner=NoopPtySpawner())
    p1 = _TrackingProcess(fail_on_close=True)
    p2 = _TrackingProcess(fail_on_close=False)
    service._processes['pane-1'] = p1  # type: ignore[assignment]
    service._processes['pane-2'] = p2  # type: ignore[assignment]

    service.close()

    assert p1.request_close_called is True
    assert p2.request_close_called is True
    assert p1.close_called is True
    assert p2.close_called is True
    assert service._processes == {}


def test_sentinel_worker_close_joins_running_thread_before_snapshot_cleanup(tmp_path: Path) -> None:
    started = threading.Event()
    finished = threading.Event()

    def _slow_discover(_root: Path) -> tuple[object, ...]:
        started.set()
        time.sleep(0.12)
        finished.set()
        return ()

    worker = SentinelWorker(checks_discoverer=_slow_discover)  # type: ignore[arg-type]
    worker.start_verification(str(tmp_path), use_snapshot=False)
    assert started.wait(timeout=2.0)

    worker.close(join_timeout=2.0)
    assert finished.is_set() is True


def test_workspace_app_signal_handlers_are_async_signal_safe_and_cover_sighup(
    tmp_path: Path,
) -> None:
    app, _service = _make_app(tmp_path)
    try:
        previous = app._install_signal_handlers()
        try:
            assert int(signal.SIGINT) in previous
            assert int(signal.SIGTERM) in previous
            if hasattr(signal, 'SIGHUP'):
                assert int(signal.SIGHUP) in previous
            if hasattr(signal, 'SIGBREAK'):
                assert int(signal.SIGBREAK) in previous

            sigterm_handler = signal.getsignal(signal.SIGTERM)
            assert callable(sigterm_handler)
            with patch('pygame.event.post') as mock_post:
                sigterm_handler(int(signal.SIGTERM), None)
                assert app._shutdown_requested is True
                mock_post.assert_not_called()
        finally:
            app._restore_signal_handlers(previous)
    finally:
        app.close()
        assert app.service.terminal._wake_callback is None


def test_unsaved_quick_edit_guards_interactive_quit_and_respects_save_discard_cancel(
    tmp_path: Path,
) -> None:
    target = tmp_path / 'notes.txt'
    target.write_text('original\n', encoding='utf-8')

    app, service = _make_app(tmp_path)
    try:
        service.explorer_open_file(str(target))
        service.explorer_begin_edit()
        service.explorer.explorer.edit_insert_text('edited ')
        assert service.explorer.explorer.is_dirty is True
        app.run_frame(0.016)

        # 1. Interactive pygame.QUIT intercepts and surfaces the unsaved-changes prompt
        running = app.run_frame(0.016, pending_events=[pygame.event.Event(pygame.QUIT)])
        assert running is True
        assert service.explorer.explorer.pending_unsaved_action == ('quit', '')
        assert app._last_layout is not None
        unsaved_cancel = app._last_layout['widgets']['explore'].get('unsaved_cancel')
        assert unsaved_cancel is not None

        # 2. Clicking Cancel dismisses prompt and stays open
        running = app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=unsaved_cancel.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=unsaved_cancel.center),
            ],
        )
        assert running is True
        assert service.explorer.explorer.pending_unsaved_action is None

        # 3. Interactive quit again -> clicking Save saves the file and exits
        running = app.run_frame(0.016, pending_events=[pygame.event.Event(pygame.QUIT)])
        assert running is True
        assert service.explorer.explorer.pending_unsaved_action == ('quit', '')
        unsaved_save = app._last_layout['widgets']['explore']['unsaved_save']
        assert unsaved_save is not None
        running = app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=unsaved_save.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=unsaved_save.center),
            ],
        )
        assert running is False
        assert target.read_text(encoding='utf-8').startswith('edited ')
    finally:
        app.close()


def test_unsaved_quick_edit_second_quit_and_os_signal_bypass_prompt(tmp_path: Path) -> None:
    target = tmp_path / 'draft.txt'
    target.write_text('base\n', encoding='utf-8')

    app, service = _make_app(tmp_path)
    try:
        service.explorer_open_file(str(target))
        service.explorer_begin_edit()
        service.explorer.explorer.edit_insert_text('dirty ')
        app.run_frame(0.016)

        # First quit shows prompt; second quit exits immediately
        assert app.run_frame(0.016, pending_events=[pygame.event.Event(pygame.QUIT)]) is True
        assert service.explorer.explorer.pending_unsaved_action == ('quit', '')
        assert app.run_frame(0.016, pending_events=[pygame.event.Event(pygame.QUIT)]) is False

        # OS signal shutdown bypasses prompt even when dirty
        service.explorer.explorer.pending_unsaved_action = None
        app._shutdown_requested = True
        assert app.run_frame(0.016, pending_events=[pygame.event.Event(pygame.QUIT)]) is False
    finally:
        app.close()


def test_launcher_releases_lock_and_permanently_shuts_down_futures_on_crash(tmp_path: Path) -> None:
    closed_calls: list[str] = []
    shutdown_calls: list[dict[str, object]] = []
    lock_released = False

    class _CrashingApp:
        def __init__(self, **_kwargs: object) -> None:
            self.service = None

        def run(self) -> None:
            raise RuntimeError('boom inside run')

        def close(self) -> None:
            closed_calls.append('closed')

    class _FakeLock:
        holder_pid = None

        def __init__(self, **_kwargs: object) -> None:
            pass

        def acquire(self) -> bool:
            return True

        def release(self) -> None:
            nonlocal lock_released
            lock_released = True

    def _fake_shutdown_futures(**kwargs: object) -> bool:
        shutdown_calls.append(dict(kwargs))
        return True

    with (
        patch.object(launcher, 'resolve_project_target', return_value=tmp_path),
        patch.object(launcher, 'InstanceLock', _FakeLock),
        patch.object(launcher, '_has_stuck_non_daemon_threads', return_value=False),
        patch('dandy_ide.presentation.workspace_app.WorkspaceApp', _CrashingApp),
        patch('dandy.shutdown_futures', _fake_shutdown_futures),
        pytest.raises(RuntimeError, match='boom inside run'),
    ):
        launcher._run_foreground(str(tmp_path))

    assert closed_calls == ['closed']
    assert lock_released is True
    assert shutdown_calls == [{'timeout_seconds': 1.0, 'permanent': True}]


def test_mcp_main_closes_ide_service_and_futures_even_when_server_raises(tmp_path: Path) -> None:
    closed_ide = False
    shutdown_calls: list[dict[str, object]] = []

    class _FakeIde:
        def close(self) -> None:
            nonlocal closed_ide
            closed_ide = True

    class _FakeServer:
        def run(self, **_kwargs: object) -> None:
            raise RuntimeError('transport closed')

    def _fake_shutdown_futures(**kwargs: object) -> bool:
        shutdown_calls.append(dict(kwargs))
        return True

    with (
        patch.object(mcp_server, '_default_mcp_service', return_value=_FakeIde()),
        patch.object(mcp_server, 'build_server', return_value=_FakeServer()),
        patch('dandy.shutdown_futures', _fake_shutdown_futures),
        pytest.raises(RuntimeError, match='transport closed'),
    ):
        mcp_server.main(['--project', str(tmp_path)])

    assert closed_ide is True
    assert shutdown_calls == [{'timeout_seconds': 1.0, 'permanent': True}]


@pytest.mark.skipif(sys.platform == 'win32', reason='POSIX PTY FD test')
def test_posix_pty_close_joins_reader_before_closing_master_fd(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.terminal.posix_pty import PosixPtyProcess

    shell = '/bin/sh' if Path('/bin/sh').exists() else os.environ.get('SHELL', '/bin/sh')
    proc = PosixPtyProcess(
        command=[shell, '-c', 'sleep 30'],
        cwd=str(tmp_path),
        columns=80,
        rows=24,
        env=dict(os.environ),
    )
    proc.request_close()
    proc.close()
    assert proc.is_alive is False
    assert proc._master_fd is None
    assert proc._reader_thread.is_alive() is False
