import json
import logging
import os
from pathlib import Path
import subprocess
import sys

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import AgentResult, BotResult, ConnectionInfo
from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.diagnostics.models import (
    DEBUG_TAB_LOGS,
    DEBUG_TAB_PROCESSES,
    DEBUG_TAB_WORKSPACE,
)
from dandy_ide.domain.diagnostics.report import format_debug_report_markdown
from dandy_ide.domain.explorer import FileNode, RepoSearchResult
from dandy_ide.domain.keymap import COMMANDS, Keymap, parse_chord
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.diagnostics.collector import IdeDiagnosticsCollector
from dandy_ide.infrastructure.diagnostics.exporter import export_debug_bundle, redact_debug_value
from dandy_ide.infrastructure.diagnostics.sink import DiagnosticSink
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository
from dandy_ide.infrastructure.state_paths import workspace_db_path
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats()


class _FakeTree:
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(name=Path(path).name or 'repo', path=path, is_dir=True, children=())

    def load_directory(self, directory: str, *, depth_limit: int = 2) -> tuple[FileNode, ...]:
        return ()

    def list_files(self, path: str) -> tuple[str, ...]:
        return ()


class _FakeDocs:
    def read(self, path: str) -> str:
        return ''

    def write(self, path: str, content: str) -> None:
        return None


class _FakeAgent:
    has_pending_workers = False

    def start(self, *args, **kwargs) -> str:
        return 'run-1'

    def poll(self, run_id: str) -> AgentResult | None:
        return None

    def drain_activity(self):
        return []

    def stop(self) -> None:
        return None

    def steer(self, note: str) -> None:
        return None

    def reset_session(self, session_key=None) -> None:
        return None

    def close(self, wait_timeout: float = 2.0) -> None:
        return None


class _FakeBot:
    has_pending_workers = False

    def poll(self, job_id: str) -> BotResult | None:
        return None

    def drain_activity(self, channel: str = 'chat'):
        return []

    def close(self, wait_timeout: float = 2.0) -> None:
        return None


class _FakeSearch:
    def search(
        self, root_path: str, query: str, *, case_sensitive: bool = False, max_matches: int = 200
    ):
        return RepoSearchResult(query=query, matches=())


class _FakeConnection:
    def check(self, project_root: str) -> ConnectionInfo:
        return ConnectionInfo()


class _FakeClipboard:
    def __init__(self) -> None:
        self.text = ''

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> bool:
        self.text = text
        return True


def _make_service(tmp_path: Path, *, sink: DiagnosticSink | None = None) -> IdeService:
    state_repo = SqliteStateRepository(workspace_db_path(tmp_path))

    def _lazy_port():
        return IdeDiagnosticsCollector(sink=sink)

    return IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStats(),
        tree_repository=_FakeTree(),
        document_repository=_FakeDocs(),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
        search_repository=_FakeSearch(),
        connection_monitor=_FakeConnection(),
        state_repository=state_repo,
        diagnostics_factory=_lazy_port,
    )


def test_debug_inspector_chord_registered_in_keymap() -> None:
    assert 'debug_inspector' in COMMANDS
    keymap = Keymap()
    chord = parse_chord('ctrl+alt+shift+d')
    assert chord is not None
    assert keymap.command_for(chord) == 'debug_inspector'


def test_diagnostic_sink_captures_exceptions_and_toggles_debug_logging() -> None:
    sink = DiagnosticSink(maxlen=20)
    try:
        raise RuntimeError('worker kaboom')
    except RuntimeError as exc:
        sink.record_exception('TestWorker', exc, context='job-7')

    records = sink.snapshot()
    assert len(records) == 1
    assert records[0].category == 'error'
    assert 'worker kaboom' in records[0].message
    assert 'RuntimeError: worker kaboom' in records[0].detail
    assert sink.error_count() == 1

    # Verify logging handler defaults to WARNING and toggles cleanly to DEBUG
    sink.install()
    test_logger = logging.getLogger('dandy_ide.test_sink_probe')
    test_logger.debug('hidden-debug-msg')
    assert not any('hidden-debug-msg' in r.message for r in sink.snapshot())

    sink.set_live_debug_logging(True)
    try:
        test_logger.debug('visible-debug-msg')
        assert any('visible-debug-msg' in r.message for r in sink.snapshot())
    finally:
        sink.set_live_debug_logging(False)

    test_logger.debug('hidden-again-msg')
    assert not any('hidden-again-msg' in r.message for r in sink.snapshot())


def test_redact_and_export_bundle_to_project_export_dir(tmp_path: Path) -> None:
    sink = DiagnosticSink(maxlen=50)
    sink.record(
        level='ERROR',
        source='TestAuth',
        message='Authorization: Bearer supersecretTOKEN1234567890 sk-abcdefghijklmnop1234',
        detail='api_key=sk-secret999999999999',
        category='error',
    )
    service = _make_service(tmp_path, sink=sink)
    service.console.log(
        ConsoleEntryKind.SYSTEM, 'System', 'Agent console activity should stay in Agent Console tab'
    )
    collector = IdeDiagnosticsCollector(sink=sink)
    snapshot = collector.collect(service, include_thread_stacks=True)

    assert snapshot.error_count == 1
    assert any('Agent console activity' in item.message for item in snapshot.console_items)
    assert not any('Agent console activity' in rec.message for rec in snapshot.log_records)
    assert not any(rec.category == 'console' for rec in snapshot.log_records)
    assert snapshot.thread_stacks_captured is True
    assert any(item.category == 'sqlite' for item in snapshot.workspace_items)
    assert any(item.category == 'json' for item in snapshot.workspace_items)
    assert any(entry.category == 'stack' for entry in snapshot.process_entries)

    markdown = format_debug_report_markdown(snapshot)
    assert '# Dandy IDE Diagnostics Report' in markdown
    assert 'supersecretTOKEN1234567890' not in markdown

    exported = export_debug_bundle(tmp_path, snapshot)
    assert exported.parent == tmp_path / '.dandy' / 'export'
    assert exported.name.startswith('debug-export-')
    assert exported.suffix == '.json'

    payload = json.loads(exported.read_text(encoding='utf-8'))
    raw_dump = json.dumps(payload)
    assert 'supersecretTOKEN1234567890' not in raw_dump
    assert 'sk-abcdefghijklmnop1234' not in raw_dump
    assert '<redacted>' in raw_dump

    # Safe token usage counters remain numeric and unredacted
    redacted_check = redact_debug_value(
        {'api_key': 'secret', 'token_usage': 420, 'input_tokens': 100}
    )
    assert redacted_check['api_key'] == '<redacted>'
    assert redacted_check['token_usage'] == 420
    assert redacted_check['input_tokens'] == 100


def test_debug_inspector_is_strictly_lazy_loaded_until_opened(tmp_path: Path) -> None:
    script = f"""
import os, sys
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'
os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
import pygame
from pathlib import Path
from dandy_ide.presentation.composition import default_service
from dandy_ide.presentation.workspace_app import WorkspaceApp

lazy_modules = [
    'dandy_ide.domain.diagnostics.models',
    'dandy_ide.domain.diagnostics.state',
    'dandy_ide.domain.diagnostics.report',
    'dandy_ide.application.diagnostics_service',
    'dandy_ide.infrastructure.diagnostics.collector',
    'dandy_ide.infrastructure.diagnostics.exporter',
    'dandy_ide.infrastructure.diagnostics.workspace_inspector',
    'dandy_ide.infrastructure.workspace_renderer.debug_inspector.layout',
    'dandy_ide.infrastructure.workspace_renderer.debug_inspector.renderer',
]
svc = default_service(project_arg={str(tmp_path)!r})
app = WorkspaceApp(fps=0, service=svc)
try:
    app.run_frame(0.016)
    loaded_before = [m for m in lazy_modules if m in sys.modules]
    assert loaded_before == [], f'Eagerly loaded debug modules before open: {{loaded_before}}'
    app.service.toggle_debug_inspector()
    app.run_frame(0.016)
    loaded_after = [m for m in lazy_modules if m in sys.modules]
    assert 'dandy_ide.infrastructure.diagnostics.collector' in loaded_after
    assert 'dandy_ide.infrastructure.workspace_renderer.debug_inspector.renderer' in loaded_after
finally:
    app.close()
    pygame.quit()
print('LAZY_OK')
"""
    env = dict(os.environ)
    env['SDL_VIDEODRIVER'] = 'dummy'
    env['SDL_AUDIODRIVER'] = 'dummy'
    result = subprocess.run(
        [sys.executable, '-c', script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, f'stdout={result.stdout}\nstderr={result.stderr}'
    assert 'LAZY_OK' in result.stdout


def test_debug_inspector_global_hotkey_override_and_interactions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    sink = DiagnosticSink(maxlen=50)
    sink.record(level='ERROR', source='UnitProbe', message='sample failure', category='error')
    service = _make_service(tmp_path, sink=sink)
    clipboard = _FakeClipboard()
    app = WorkspaceApp(fps=0, service=service, clipboard=clipboard)
    try:
        app.run_frame(0.016)

        # Open while a text field AND command palette are active (global override!)
        app.active_field = 'explore_search'
        app.buffer = 'abc'
        service.open_command_palette()
        app.run_frame(0.016)

        chord_mods = pygame.KMOD_CTRL | pygame.KMOD_ALT | pygame.KMOD_SHIFT
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, mod=chord_mods))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector is not None
        assert service.workspace.debug_inspector.snapshot is not None
        assert service.workspace.debug_inspector.snapshot.frame_perf.sample_count >= 1

        # Top-bar DEBUG LOGGING toggle works directly from Overview tab
        debug_w = app._last_layout['debug_inspector']
        assert debug_w is not None
        debug_log_pos = debug_w['debug_logging_button'].center
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=debug_log_pos))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=debug_log_pos))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.live_debug_logging is True
        assert sink.live_debug_enabled is True

        # Switch tabs with number keys (2 = Logs, 3 = Agent Console, 4 = Processes, 7 = Workspace)
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.active_tab == DEBUG_TAB_LOGS
        logs_debug_w = app._last_layout['debug_inspector']
        assert logs_debug_w is not None
        assert [action_id for action_id, _lbl, _rect in logs_debug_w['action_buttons']] == [
            'clear_logs'
        ]

        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_3, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.active_tab == 'console'

        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_4, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.active_tab == DEBUG_TAB_PROCESSES

        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_7, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.active_tab == DEBUG_TAB_WORKSPACE

        # Pause toggle ('p') and export ('e')
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_p, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector.paused is True

        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=0))
        app.run_frame(0.016)
        exports = list((tmp_path / '.dandy' / 'export').glob('debug-export-*.json'))
        assert len(exports) == 1
        assert str(exports[0]) == clipboard.text

        # Escape closes Debug Inspector without closing underlying Command Palette
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0))
        app.run_frame(0.016)
        assert service.workspace.debug_inspector is None
        assert service.palette.palette.open is True
    finally:
        app.close()
        pygame.quit()


def test_debug_inspector_preserves_selected_item_across_live_updates(tmp_path: Path) -> None:
    from dandy_ide.domain.diagnostics.models import (
        DEBUG_TAB_CONSOLE,
        DEBUG_TAB_FLIGHT,
        DebugSnapshot,
        FlightEventItem,
        FramePerfSnapshot,
        ProcessEntry,
    )
    from dandy_ide.domain.diagnostics.state import DebugInspectorState

    sink = DiagnosticSink(maxlen=50)
    sink.record(
        level='ERROR', source='WorkerA', message='first error', detail='trace A', category='error'
    )
    sink.record(
        level='WARNING',
        source='WorkerB',
        message='second warning',
        detail='trace B',
        category='pylog',
    )
    sink.record(
        level='ERROR', source='WorkerC', message='third error', detail='trace C', category='error'
    )
    service = _make_service(tmp_path, sink=sink)
    service.console.log(ConsoleEntryKind.TOOL, 'ReadTool', 'read alpha.py')
    service.console.log(ConsoleEntryKind.TOOL, 'WriteTool', 'write beta.py')

    state = service.diagnostics.open()
    service.diagnostics.select_tab(DEBUG_TAB_LOGS)
    rows = state.filtered_rows()
    target_idx = next(idx for idx, row in enumerate(rows) if 'second warning' in row.subtitle)
    service.diagnostics.select_row(target_idx)
    state.clamp_scrolls(500.0, 500.0, row_step=30.0)
    state.scroll_detail(45.0)
    initial_scroll = state.list_scroll

    # New log entries arrive (including duplicate text) and prepend at the top.
    sink.record(
        level='ERROR', source='WorkerD', message='fourth error', detail='trace D', category='error'
    )
    sink.record(
        level='WARNING',
        source='WorkerB',
        message='second warning',
        detail='trace B2',
        category='pylog',
    )
    service.diagnostics.refresh()

    selected = state.selected_row()
    assert selected is not None
    assert 'second warning' in selected.subtitle
    assert 'trace B' in selected.detail
    assert 'trace B2' not in selected.detail
    assert state.selected_index == target_idx + 2
    assert state.detail_scroll == 45.0
    assert state.list_scroll == initial_scroll + 60.0

    # Agent Console tab also follows the originally selected row when new entries arrive.
    service.diagnostics.select_tab(DEBUG_TAB_CONSOLE)
    console_rows = state.filtered_rows()
    alpha_idx = next(idx for idx, row in enumerate(console_rows) if 'read alpha.py' in row.subtitle)
    service.diagnostics.select_row(alpha_idx)
    service.console.log(ConsoleEntryKind.TOOL, 'ShellTool', 'pytest -q')
    service.console.log(ConsoleEntryKind.TOOL, 'ReadTool', 'read gamma.py')
    service.diagnostics.refresh()
    console_selected = state.selected_row()
    assert console_selected is not None
    assert 'read alpha.py' in console_selected.subtitle
    assert state.selected_index == alpha_idx + 2

    # Processes & LLM Flight tabs stay anchored to their identity across prepends and reorders.
    def _make_snapshot(
        processes: tuple[ProcessEntry, ...], flights: tuple[FlightEventItem, ...]
    ) -> DebugSnapshot:
        return DebugSnapshot(
            captured_at='2027-01-01 12:00:00',
            ide_version='3.0.0',
            python_version='3.13',
            platform_label='Linux',
            project_root=str(tmp_path),
            error_count=0,
            active_worker_count=1,
            flight_event_count=len(flights),
            flight_error_count=0,
            thread_count=2,
            overview_rows=(),
            log_records=(),
            process_entries=processes,
            flight_items=flights,
            state_rows=(),
            workspace_items=(),
            frame_perf=FramePerfSnapshot(),
        )

    manual = DebugInspectorState(active_tab=DEBUG_TAB_PROCESSES)
    manual.set_snapshot(
        _make_snapshot(
            (
                ProcessEntry('worker', 'GitWorker', 'idle', 'ok', 'git details'),
                ProcessEntry('worker', 'AgentWorker', 'running', 'step 1', 'agent step 1'),
            ),
            (),
        )
    )
    manual.select_row(1)
    manual.set_snapshot(
        _make_snapshot(
            (
                ProcessEntry('worker', 'NewWorker', 'running', 'boot', 'new details'),
                ProcessEntry('worker', 'GitWorker', 'idle', 'ok', 'git details'),
                ProcessEntry('worker', 'AgentWorker', 'running', 'step 2', 'agent step 2'),
            ),
            (),
        )
    )
    proc_selected = manual.selected_row()
    assert proc_selected is not None
    assert proc_selected.title == 'AgentWorker'
    assert proc_selected.detail == 'agent step 2'
    assert manual.selected_index == 2

    manual.select_tab(DEBUG_TAB_FLIGHT)
    manual.set_snapshot(
        _make_snapshot(
            (),
            (
                FlightEventItem('evt-2', 'response', 'Bot', 'call', 0.2, 50, 'second', 'detail 2'),
                FlightEventItem('evt-1', 'request', 'Bot', 'call', 0.1, 20, 'first', 'detail 1'),
            ),
        )
    )
    manual.select_row(1)
    manual.set_snapshot(
        _make_snapshot(
            (),
            (
                FlightEventItem('evt-3', 'result', 'Bot', 'call', 0.3, 80, 'third', 'detail 3'),
                FlightEventItem('evt-2', 'response', 'Bot', 'call', 0.2, 50, 'second', 'detail 2'),
                FlightEventItem('evt-1', 'request', 'Bot', 'call', 0.1, 20, 'first', 'detail 1'),
            ),
        )
    )
    flight_selected = manual.selected_row()
    assert flight_selected is not None
    assert flight_selected.detail == 'detail 1'
    assert manual.selected_index == 2

    # When the selected row is evicted/cleared, selection clamps cleanly and resets detail scroll.
    manual.clamp_scrolls(200.0, 200.0, row_step=30.0)
    manual.scroll_detail(80.0)
    manual.set_snapshot(
        _make_snapshot(
            (), (FlightEventItem('evt-9', 'result', 'Bot', 'call', 0.1, 10, 'fresh', 'detail 9'),)
        )
    )
    assert manual.selected_index == 0
    assert manual.detail_scroll == 0.0
    assert manual.selected_row() is not None
    assert manual.selected_row().detail == 'detail 9'
