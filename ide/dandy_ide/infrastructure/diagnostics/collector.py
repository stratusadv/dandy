from collections.abc import Callable
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import sys
import threading
import traceback
from typing import Any

from dandy.infrastructure.future.future import thread_pool_executor
from dandy.infrastructure.recorder.flight import save_flight_recording
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.paths import DandyPaths
from dandy_ide import __version__
from dandy_ide.domain.diagnostics.models import (
    ConsoleDebugItem,
    DebugSnapshot,
    DiagnosticRecord,
    FlightEventItem,
    FramePerfSnapshot,
    KeyValueRow,
    ProcessEntry,
)
from dandy_ide.infrastructure.diagnostics.exporter import (
    debug_export_directory,
    export_debug_bundle,
    redact_debug_value,
)
from dandy_ide.infrastructure.diagnostics.sink import DiagnosticSink, get_diagnostic_sink
from dandy_ide.infrastructure.diagnostics.workspace_inspector import collect_workspace_items
from dandy_ide.infrastructure.state_paths import user_cache_directory, workspace_db_path

DETACHED_LOG_FILENAME = 'dandy-ide.log'
APP_LOG_TAIL_BYTES = 48_000
APP_LOG_MAX_LINES = 120
MAX_FLIGHT_DUMPS = 20
MAX_DETAIL_CHARS = 16_000


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f'{size} B'
    if size < 1024 * 1024:
        return f'{size / 1024.0:.1f} KB'
    return f'{size / (1024.0 * 1024.0):.2f} MB'


def _dir_usage(directory: Path, *, max_files: int = 20_000) -> tuple[int, int, bool] | None:
    if not directory.is_dir():
        return None
    count = 0
    total = 0
    truncated = False
    try:
        for entry in directory.rglob('*'):
            if entry.is_file():
                count += 1
                total += entry.stat().st_size
                if count >= max_files:
                    truncated = True
                    break
    except OSError:
        return None
    return total, count, truncated


def _format_usage_tuple(usage: tuple[int, int, bool] | None) -> str:
    if usage is None:
        return '(missing)'
    total_bytes, file_count, truncated = usage
    suffix = '+' if truncated else ''
    return f'{file_count}{suffix} files ({_format_bytes(total_bytes)}{suffix})'


def _dir_size_summary(directory: Path) -> str:
    if not directory.is_dir():
        return '(missing)'
    usage = _dir_usage(directory, max_files=400)
    if usage is None:
        return '(unreadable)'
    return _format_usage_tuple(usage)


def _file_size_summary(path: Path) -> str:
    try:
        if not path.is_file():
            return '(missing)'
        return _format_bytes(path.stat().st_size)
    except OSError:
        return '(unreadable)'


def _read_tail_lines(
    path: Path, *, max_bytes: int = APP_LOG_TAIL_BYTES, max_lines: int = APP_LOG_MAX_LINES
) -> list[str]:
    try:
        if not path.is_file():
            return []
        size = path.stat().st_size
        with path.open('rb') as handle:
            if size > max_bytes:
                handle.seek(size - max_bytes)
            chunk = handle.read(max_bytes)
        text = chunk.decode('utf-8', errors='replace')
        lines = [line for line in text.splitlines() if line.strip()]
        return lines[-max_lines:]
    except OSError:
        return []


def _frame_perf_from_metrics(raw: dict[str, Any] | None) -> FramePerfSnapshot:
    if not raw:
        return FramePerfSnapshot()
    window = raw.get('window_size', (0, 0))
    window_tuple = (
        (int(window[0]), int(window[1]))
        if isinstance(window, (tuple, list)) and len(window) >= 2
        else (0, 0)
    )
    effects = tuple(str(name) for name in (raw.get('active_effects') or ()))
    return FramePerfSnapshot(
        sample_count=int(raw.get('sample_count', 0)),
        avg_frame_ms=float(raw.get('avg_frame_ms', 0.0)),
        p95_frame_ms=float(raw.get('p95_frame_ms', 0.0)),
        max_frame_ms=float(raw.get('max_frame_ms', 0.0)),
        avg_draw_ms=float(raw.get('avg_draw_ms', 0.0)),
        draw_ratio=float(raw.get('draw_ratio', 0.0)),
        glyph_cache_size=int(raw.get('glyph_cache_size', 0)),
        wrap_cache_size=int(raw.get('wrap_cache_size', 0)),
        block_cache_size=int(raw.get('block_cache_size', 0)),
        presenter_backend=str(raw.get('presenter_backend', 'unknown')),
        gpu_accelerated=bool(raw.get('gpu_accelerated', False)),
        window_size=window_tuple,
        active_effects=effects,
    )


def _collect_overview_rows(
    service: Any,
    project_root: Path,
    frame_perf: FramePerfSnapshot,
    *,
    error_count: int,
    active_worker_count: int,
    flight_count: int,
    flight_errors: int,
) -> list[KeyValueRow]:
    rows: list[KeyValueRow] = []
    settings = getattr(service, 'settings', None)
    connection = getattr(service, 'connection', None)
    project = getattr(service, 'project', None)
    db_path = workspace_db_path(project_root)
    wal_path = Path(f'{db_path}-wal')

    rows.append(
        KeyValueRow(
            section='Runtime',
            label='Dandy IDE & Python',
            value=f'v{__version__} · Python {platform.python_version()} · {platform.system()} {platform.release()}',
            detail=f'Executable: {sys.executable}\nPID: {os.getpid()}\nCWD: {Path.cwd()}',
        )
    )
    rows.append(
        KeyValueRow(
            section='Renderer',
            label='Display & Backend',
            value=(
                f'{frame_perf.presenter_backend} '
                f'({"GPU" if frame_perf.gpu_accelerated else "CPU"}) · '
                f'{frame_perf.window_size[0]}x{frame_perf.window_size[1]} · '
                f'scale {getattr(settings, "ui_scale", 1.0):.2f}x'
            ),
            detail=(
                f'Backend: {frame_perf.presenter_backend}\n'
                f'GPU Accelerated: {frame_perf.gpu_accelerated}\n'
                f'Theme: {getattr(settings, "theme_mode", "?")}\n'
                f'Effects: {", ".join(frame_perf.active_effects) or "none"}'
            ),
        )
    )
    rows.append(
        KeyValueRow(
            section='Health',
            label='Errors & Workers',
            value=(
                f'{error_count} errors · {active_worker_count} active workers · '
                f'{flight_count} flight ({flight_errors} failures)'
            ),
            severity='error' if (error_count > 0 or flight_errors > 0) else 'ok',
        )
    )
    if frame_perf.sample_count > 0:
        rows.append(
            KeyValueRow(
                section='Perf',
                label='Frame Budget (rolling)',
                value=(
                    f'avg {frame_perf.avg_frame_ms:.2f}ms · p95 {frame_perf.p95_frame_ms:.2f}ms · '
                    f'max {frame_perf.max_frame_ms:.2f}ms · draw {frame_perf.draw_ratio * 100:.0f}%'
                ),
                severity='warn' if frame_perf.p95_frame_ms > 25.0 else 'ok',
            )
        )
    rows.append(
        KeyValueRow(
            section='Project',
            label='Workspace & SQLite',
            value=(
                f'{project_root.name} ({getattr(project, "git_branch", "") or "no git"}) · '
                f'DB {_file_size_summary(db_path)} (WAL {_file_size_summary(wal_path)})'
            ),
            detail=f'Project Root: {project_root}\nDB Path: {db_path}\nWAL Path: {wal_path}',
        )
    )
    if connection is not None:
        status_label = str(getattr(connection, 'status', '?'))
        endpoints = list(getattr(connection, 'endpoints', ()) or ())
        endpoint_lines = [
            f'  - {ep.provider} @ {ep.host} [{ep.status}] ({", ".join(ep.config_names)}): {ep.detail}'
            for ep in endpoints
        ]
        sources = [str(item) for item in (getattr(connection, 'config_sources', ()) or ())]
        mcp_servers = [str(item) for item in (getattr(connection, 'mcp_servers', ()) or ())]
        raw_models = getattr(connection, 'models', ()) or ()
        models = [
            f'{item[0]}={item[1]}' if isinstance(item, tuple) and len(item) == 2 else str(item)
            for item in raw_models
        ]
        configs = [str(item) for item in (getattr(connection, 'available_configs', ()) or ())]
        rows.append(
            KeyValueRow(
                section='LLM',
                label='Connection & Endpoints',
                value=f'{status_label} · {getattr(connection, "provider", "?")} · {getattr(connection, "host", "?")}',
                detail='\n'.join(
                    [
                        f'Detail: {getattr(connection, "detail", "")}',
                        f'Models: {", ".join(models) or "(none)"}',
                        f'Configs: {", ".join(configs) or "(none)"}',
                        f'Config Sources: {", ".join(sources) or "(none)"}',
                        f'MCP Servers: {", ".join(mcp_servers) or "(none)"}',
                        '',
                        'Endpoints:',
                        *(endpoint_lines or ['  (none)']),
                    ]
                ),
                severity='ok' if 'connected' in status_label.lower() else 'warn',
            )
        )
    return rows


def _collect_console_items(service: Any) -> list[ConsoleDebugItem]:
    console_svc = getattr(service, 'console', None)
    console_state = getattr(console_svc, 'console', None)
    console_entries = list(getattr(console_state, 'entries', ()) or ())
    items: list[ConsoleDebugItem] = []
    for entry in reversed(console_entries):
        kind_obj = getattr(entry, 'kind', 'system')
        kind_val = str(getattr(kind_obj, 'value', kind_obj))
        badge = str(getattr(kind_obj, 'badge', kind_val.upper()[:6]))
        timestamp = str(getattr(entry, 'timestamp', ''))
        source = str(getattr(entry, 'source', 'console'))
        message = str(redact_debug_value(str(getattr(entry, 'message', ''))))
        plan_id = getattr(entry, 'plan_id', None)
        task_id = getattr(entry, 'task_id', None)
        session_key = getattr(entry, 'session_key', None)
        detail = str(
            redact_debug_value(
                f'[{timestamp}] [{badge}] {source}\n'
                f'Kind: {kind_val}\n'
                f'Plan: {plan_id} · Task: {task_id}\n'
                f'Session: {session_key}\n\n'
                f'{message}'
            )
        )
        items.append(
            ConsoleDebugItem(
                timestamp=timestamp,
                kind=kind_val,
                badge=badge,
                source=source,
                message=message,
                detail=detail,
                plan_id=str(plan_id) if plan_id is not None else None,
                task_id=str(task_id) if task_id is not None else None,
                session_key=str(session_key) if session_key is not None else None,
                is_dangerous=bool(getattr(entry, 'is_dangerous', False)),
            )
        )
    return items


def _collect_log_records(service: Any, sink: DiagnosticSink) -> list[DiagnosticRecord]:
    records: list[DiagnosticRecord] = [
        DiagnosticRecord(
            timestamp=captured.timestamp,
            level=captured.level,
            source=captured.source,
            message=str(redact_debug_value(captured.message)),
            detail=str(redact_debug_value(captured.detail)),
            category=captured.category,
        )
        for captured in reversed(sink.snapshot())
    ]

    console_svc = getattr(service, 'console', None)
    console_state = getattr(console_svc, 'console', None)
    console_entries = list(getattr(console_state, 'entries', ()) or ())
    for entry in reversed(console_entries[-120:]):
        kind_val = str(getattr(entry, 'kind', 'system'))
        level = (
            'ERROR'
            if kind_val == 'error'
            else ('WARN' if kind_val == 'deviation' else kind_val.upper())
        )
        records.append(
            DiagnosticRecord(
                timestamp=str(getattr(entry, 'timestamp', '')),
                level=level,
                source=str(getattr(entry, 'source', 'console')),
                message=str(redact_debug_value(str(getattr(entry, 'message', '')))),
                detail=str(
                    redact_debug_value(
                        f'Kind: {kind_val}\n'
                        f'Plan: {getattr(entry, "plan_id", None)} · Task: {getattr(entry, "task_id", None)}\n'
                        f'Session: {getattr(entry, "session_key", None)}\n\n'
                        f'{getattr(entry, "message", "")}'
                    )
                ),
                category='console',
            )
        )

    app_log_path = user_cache_directory() / DETACHED_LOG_FILENAME
    for line in reversed(_read_tail_lines(app_log_path)):
        lowered = line.lower()
        level = (
            'ERROR'
            if ('traceback' in lowered or 'error' in lowered)
            else ('WARN' if 'warn' in lowered else 'INFO')
        )
        redacted_line = str(redact_debug_value(line))
        records.append(
            DiagnosticRecord(
                timestamp='app.log',
                level=level,
                source=DETACHED_LOG_FILENAME,
                message=redacted_line[:220],
                detail=f'File: {app_log_path}\n\n{redacted_line}',
                category='applog',
            )
        )
    return records


def _collect_process_entries(service: Any, *, include_thread_stacks: bool) -> list[ProcessEntry]:
    entries: list[ProcessEntry] = []

    pool_active = thread_pool_executor.active_count
    pool_pending = thread_pool_executor.pending_count
    pool_max = thread_pool_executor.max_workers
    entries.append(
        ProcessEntry(
            category='worker',
            name='Core DaemonThreadPool',
            status='ACTIVE' if (pool_active or pool_pending) else 'IDLE',
            summary=f'{pool_active} active · {pool_pending} queued · max {pool_max}',
            detail=f'Shared Dandy futures pool\nActive: {pool_active}\nPending: {pool_pending}\nMax workers: {pool_max}',
            active=bool(pool_active or pool_pending),
        )
    )

    planning = getattr(service, 'planning', None)
    agent_runner = getattr(planning, '_agent', None)
    if agent_runner is not None:
        futures = dict(getattr(agent_runner, '_futures', {}) or {})
        stopping = list(getattr(agent_runner, '_stopping_runs', ()) or ())
        session_scope = getattr(agent_runner, '_active_session_scope', None)
        steering = list(getattr(agent_runner, '_pending_steering', ()) or ())
        is_active = bool(futures or stopping)
        entries.append(
            ProcessEntry(
                category='worker',
                name='DandyAgentRunner',
                status='RUNNING' if futures else ('STOPPING' if stopping else 'IDLE'),
                summary=f'{len(futures)} running · {len(stopping)} stopping · {len(steering)} steering',
                detail=(
                    f'Active run IDs: {list(futures.keys())}\n'
                    f'Stopping runs: {len(stopping)}\n'
                    f'Session scope: {session_scope}\n'
                    f'Pending steering notes: {len(steering)}'
                ),
                active=is_active,
            )
        )

    bot_runner = getattr(planning, '_bot', None) or getattr(
        getattr(service, 'discover', None), '_bot', None
    )
    if bot_runner is not None:
        bot_futures = dict(getattr(bot_runner, '_futures', {}) or {})
        active_agents = getattr(bot_runner, '_active_agents', set()) or set()
        browser_sessions = dict(getattr(bot_runner, '_discover_browser_sessions', {}) or {})
        in_flight = [
            f'{job_id[:8]} ({kind})'
            for job_id, (kind, future) in bot_futures.items()
            if not future.done()
        ]
        entries.append(
            ProcessEntry(
                category='worker',
                name='DandyBotRunner',
                status='RUNNING' if in_flight else 'IDLE',
                summary=f'{len(in_flight)} in-flight · {len(active_agents)} agents · {len(browser_sessions)} browsers',
                detail=(
                    f'In-flight jobs: {", ".join(in_flight) or "none"}\n'
                    f'Active agents: {len(active_agents)}\n'
                    f'Browser sessions: {list(browser_sessions.keys()) or "none"}'
                ),
                active=bool(in_flight or active_agents),
            )
        )

    prep = getattr(planning, '_prep', None)
    if prep is not None:
        prep_counts = {
            'classify': len(getattr(prep, 'classification_jobs', {})),
            'zero_state': len(getattr(prep, 'zero_state_jobs', {})),
            'questions': len(getattr(prep, 'question_jobs', {})),
            'criteria': len(getattr(prep, 'criteria_suggest_jobs', {})),
            'plans_gen': len(getattr(prep, 'plans_gen_jobs', {})),
            'tasks_gen': len(getattr(prep, 'tasks_gen_jobs', {})),
            'dev_fix': len(getattr(prep, 'deviation_fix_jobs', {})),
        }
        total_prep = sum(prep_counts.values())
        entries.append(
            ProcessEntry(
                category='worker',
                name='SpecPrepCoordinator',
                status='RUNNING' if total_prep else 'IDLE',
                summary=f'{total_prep} queued/active prep jobs',
                detail='\n'.join(f'{name}: {count}' for name, count in prep_counts.items()),
                active=total_prep > 0,
            )
        )

    sentinel = getattr(planning, '_sentinel', None)
    if sentinel is not None:
        jobs = dict(getattr(sentinel, '_jobs', {}) or {})
        entries.append(
            ProcessEntry(
                category='worker',
                name='SentinelWorker',
                status='RUNNING' if jobs else 'IDLE',
                summary=f'{len(jobs)} active verification jobs',
                detail='\n'.join(
                    f'job={jid[:8]} pid={getattr(getattr(st, "process", None), "pid", None)} '
                    f'snap={getattr(st, "snapshot_dir", None)}'
                    for jid, st in jobs.items()
                )
                or 'No active sentinel jobs.',
                active=bool(jobs),
            )
        )
        for jid, job_state in jobs.items():
            proc = getattr(job_state, 'process', None)
            if proc is not None:
                poll_val = proc.poll()
                entries.append(
                    ProcessEntry(
                        category='subprocess',
                        name=f'Sentinel PID {proc.pid}',
                        status='RUNNING' if poll_val is None else f'EXIT {poll_val}',
                        summary=f'job {jid[:8]} · snap={getattr(job_state, "snapshot_dir", None)}',
                        detail=f'PID: {proc.pid}\nReturn code: {poll_val}\nSnapshot: {getattr(job_state, "snapshot_dir", None)}',
                        active=poll_val is None,
                    )
                )

    for attr_name, label in (
        ('_status_worker', 'GitStatusWorker'),
        ('_action_worker', 'GitActionWorker'),
        ('_read_worker', 'GitReadWorker'),
    ):
        worker = getattr(service, attr_name, None)
        if worker is None:
            continue
        busy = bool(getattr(worker, 'busy', False) or getattr(worker, 'pending', False))
        active_label = str(getattr(worker, 'active_label', '') or '')
        seq = getattr(worker, 'sequence', None)
        summary = active_label or (
            f'pending · seq={seq}' if seq is not None else ('busy' if busy else 'idle')
        )
        entries.append(
            ProcessEntry(
                category='worker',
                name=label,
                status='BUSY' if busy else 'IDLE',
                summary=summary,
                detail=f'Worker: {label}\nBusy/Pending: {busy}\nActive label: {active_label or "(none)"}',
                active=busy,
            )
        )

    frames_by_tid = sys._current_frames() if include_thread_stacks else {}
    for thread in sorted(threading.enumerate(), key=lambda th: (th.daemon, th.name)):
        tid = thread.ident
        role = 'daemon' if thread.daemon else 'non-daemon'
        status = 'ALIVE' if thread.is_alive() else 'DEAD'
        stack_text = ''
        if include_thread_stacks and tid is not None and tid in frames_by_tid:
            stack_text = ''.join(traceback.format_stack(frames_by_tid[tid]))
        entries.append(
            ProcessEntry(
                category='thread',
                name=thread.name,
                status=status,
                summary=f'tid={tid} · {role}',
                detail=(
                    f'Thread: {thread.name}\nTID: {tid}\nDaemon: {thread.daemon}\nAlive: {thread.is_alive()}'
                    + (f'\n\nStack:\n{stack_text}' if stack_text else '')
                ),
                active=thread.is_alive(),
            )
        )
        if stack_text:
            top_line = next(
                (line.strip() for line in reversed(stack_text.splitlines()) if line.strip()),
                'frame',
            )
            entries.append(
                ProcessEntry(
                    category='stack',
                    name=f'Stack: {thread.name}',
                    status='CAPTURED',
                    summary=top_line[:140],
                    detail=stack_text,
                    active=True,
                )
            )
    return entries


def _collect_flight_items(project_root: Path) -> list[FlightEventItem]:
    items: list[FlightEventItem] = []
    for event in reversed(Recorder.snapshot_flight_events()):
        ev_type = str(getattr(getattr(event, 'type', ''), 'value', getattr(event, 'type', 'other')))
        attrs = list(getattr(event, 'attributes', ()) or ())
        summary_parts: list[str] = []
        detail_lines: list[str] = [
            f'ID: {getattr(event, "id", "")}',
            f'Type: {ev_type}',
            f'Object: {getattr(event, "object_name", "")}',
            f'Callable: {getattr(event, "callable_name", "")}',
            (
                f'Run time: {float(getattr(event, "run_time_seconds", 0.0)):.3f}s '
                f'(total {float(getattr(event, "complete_run_time_seconds", 0.0)):.3f}s)'
            ),
            f'Tokens: {int(getattr(event, "token_usage", 0))}',
            '',
        ]
        for attr in attrs:
            key = str(getattr(attr, 'key', ''))
            val = redact_debug_value(getattr(attr, 'value', ''), key_hint=key)
            rendered = (
                json.dumps(val, indent=2, default=str)
                if isinstance(val, (dict, list))
                else str(val)
            )
            if len(summary_parts) < 2 and rendered.strip():
                one_line = ' '.join(rendered.splitlines())[:110]
                summary_parts.append(f'{key}={one_line}')
            detail_lines.append(f'--- {key} ---')
            detail_lines.append(rendered[:MAX_DETAIL_CHARS])
        detail_text = '\n'.join(detail_lines)
        if len(detail_text) > MAX_DETAIL_CHARS:
            detail_text = detail_text[:MAX_DETAIL_CHARS] + '\n... (truncated)'
        items.append(
            FlightEventItem(
                event_id=str(getattr(event, 'id', '')),
                event_type=ev_type,
                object_name=str(getattr(event, 'object_name', '')),
                callable_name=str(getattr(event, 'callable_name', '')),
                run_time_seconds=float(getattr(event, 'run_time_seconds', 0.0)),
                token_usage=int(getattr(event, 'token_usage', 0)),
                summary=' · '.join(summary_parts) or ev_type,
                detail=detail_text,
                is_error=ev_type in {'failure', 'warning'},
                is_dump=False,
            )
        )

    logs_dir = DandyPaths(project_root).logs_dir
    if logs_dir.is_dir():
        dump_files = sorted(
            logs_dir.glob('flight-*.json'),
            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
            reverse=True,
        )[:MAX_FLIGHT_DUMPS]
        for dump_path in dump_files:
            try:
                size_str = _format_bytes(dump_path.stat().st_size)
                raw_text = dump_path.read_text(encoding='utf-8', errors='replace')
                preview = str(redact_debug_value(raw_text[:MAX_DETAIL_CHARS]))
            except OSError as error:
                size_str = '?'
                preview = f'Failed to read {dump_path}: {error}'
            items.append(
                FlightEventItem(
                    event_id=dump_path.name,
                    event_type='dump',
                    object_name='SavedFlight',
                    callable_name=dump_path.name,
                    run_time_seconds=0.0,
                    token_usage=0,
                    summary=f'{size_str} · {dump_path}',
                    detail=f'File: {dump_path} ({size_str})\n\n{preview}',
                    is_error=False,
                    is_dump=True,
                )
            )
    return items


def _collect_state_rows(
    service: Any, project_root: Path, frame_perf: FramePerfSnapshot
) -> list[KeyValueRow]:
    workspace = getattr(service, 'workspace', None)
    paths = DandyPaths(project_root)
    rows: list[KeyValueRow] = [
        KeyValueRow(
            section='Perf',
            label='Frame Timing (last 120 frames)',
            value=(
                f'avg {frame_perf.avg_frame_ms:.2f}ms · p95 {frame_perf.p95_frame_ms:.2f}ms · '
                f'max {frame_perf.max_frame_ms:.2f}ms · draw avg {frame_perf.avg_draw_ms:.2f}ms'
            ),
            detail=(
                f'Samples: {frame_perf.sample_count}\n'
                f'Draw ratio: {frame_perf.draw_ratio * 100:.1f}% (rest idle-skipped)\n'
                f'Backend: {frame_perf.presenter_backend} (GPU={frame_perf.gpu_accelerated})'
            ),
            severity='warn' if frame_perf.p95_frame_ms > 25.0 else 'ok',
        ),
        KeyValueRow(
            section='Cache',
            label='Renderer Caches',
            value=(
                f'glyphs={frame_perf.glyph_cache_size} · '
                f'wraps={frame_perf.wrap_cache_size} · '
                f'markdown_blocks={frame_perf.block_cache_size}'
            ),
        ),
        KeyValueRow(
            section='UI',
            label='Active Panel & Overlays',
            value=(
                f'panel={getattr(workspace, "active_panel", "?")} · '
                f'console_open={getattr(getattr(getattr(service, "console", None), "console", None), "open", False)} · '
                f'settings_open={getattr(getattr(service, "settings", None), "open", False)}'
            ),
            detail=(
                f'Spec focus: {getattr(workspace, "spec_focus_area", "?")}\n'
                f'Spec plans expanded: {getattr(workspace, "spec_plans_expanded", False)}\n'
                f'Active effects: {", ".join(frame_perf.active_effects) or "none"}\n'
                f'Diagram modal: {getattr(workspace, "inspected_diagram", None) is not None}\n'
                f'Question modal: {getattr(workspace, "inspected_question_id", None)}\n'
                f'Deviation modal: {getattr(workspace, "inspected_deviation_id", None)}'
            ),
        ),
        KeyValueRow(
            section='Paths',
            label='Project .dandy/ide/workspace.db',
            value=_file_size_summary(workspace_db_path(project_root)),
            detail=str(workspace_db_path(project_root)),
        ),
        KeyValueRow(
            section='Paths',
            label='Project Sessions',
            value=_dir_size_summary(paths.sessions_dir),
            detail=str(paths.sessions_dir),
        ),
        KeyValueRow(
            section='Paths',
            label='Project Logs',
            value=_dir_size_summary(paths.logs_dir),
            detail=str(paths.logs_dir),
        ),
        KeyValueRow(
            section='Paths',
            label='Project Exports',
            value=_dir_size_summary(debug_export_directory(project_root)),
            detail=str(debug_export_directory(project_root)),
        ),
        KeyValueRow(
            section='Paths',
            label='Cache Snapshots',
            value=_dir_size_summary(DandyPaths.snapshots_dir()),
            detail=str(DandyPaths.snapshots_dir()),
        ),
        KeyValueRow(
            section='Paths',
            label='LLM Disk Cache',
            value=_dir_size_summary(DandyPaths.llm_cache_dir()),
            detail=str(DandyPaths.llm_cache_dir()),
        ),
    ]
    project_dandy_usage = _dir_usage(paths.project_dir)
    user_config_usage = _dir_usage(DandyPaths.user_config_dir())
    user_cache_usage = _dir_usage(DandyPaths.user_cache_dir())
    project_bytes = project_dandy_usage[0] if project_dandy_usage is not None else 0
    project_files = project_dandy_usage[1] if project_dandy_usage is not None else 0
    project_truncated = project_dandy_usage[2] if project_dandy_usage is not None else False
    combined_bytes = sum(
        u[0] for u in (project_dandy_usage, user_config_usage, user_cache_usage) if u is not None
    )
    combined_files = sum(
        u[1] for u in (project_dandy_usage, user_config_usage, user_cache_usage) if u is not None
    )
    any_truncated = any(
        u[2] for u in (project_dandy_usage, user_config_usage, user_cache_usage) if u is not None
    )
    project_suffix = '+' if project_truncated else ''
    combined_suffix = '+' if any_truncated else ''
    rows.append(
        KeyValueRow(
            section='Paths',
            label='Total .dandy Space Usage',
            value=(
                f'{_format_bytes(project_bytes)}{project_suffix} '
                f'({project_files}{project_suffix} files)'
            ),
            detail='\n'.join(
                [
                    f'Project .dandy ({paths.project_dir}): {_format_usage_tuple(project_dandy_usage)}',
                    f'User Config ({DandyPaths.user_config_dir()}): {_format_usage_tuple(user_config_usage)}',
                    f'User Cache ({DandyPaths.user_cache_dir()}): {_format_usage_tuple(user_cache_usage)}',
                    (
                        f'Combined Total: {_format_bytes(combined_bytes)}{combined_suffix} '
                        f'({combined_files}{combined_suffix} files)'
                    ),
                ]
            ),
        )
    )
    return rows


class IdeDiagnosticsCollector:
    """Lazy-instantiated pull collector implementing ``DiagnosticsPort``."""

    def __init__(
        self,
        *,
        sink: DiagnosticSink | None = None,
        runtime_metrics_provider: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self._sink = sink if sink is not None else get_diagnostic_sink()
        self._runtime_metrics_provider = runtime_metrics_provider

    def set_runtime_metrics_provider(self, provider: Callable[[], dict[str, Any]] | None) -> None:
        self._runtime_metrics_provider = provider

    def set_live_debug_logging(self, enabled: bool) -> None:
        self._sink.set_live_debug_logging(enabled)

    def clear_recorded_errors(self) -> None:
        self._sink.clear()

    def export_bundle(self, project_root: Path, snapshot: DebugSnapshot) -> Path:
        return export_debug_bundle(project_root, snapshot)

    def save_flight_now(self, project_root: Path) -> Path | None:
        stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')
        return save_flight_recording(project_root, 'debug-manual', stamp)

    def collect(
        self,
        service: object,
        *,
        include_thread_stacks: bool = False,
        live_debug_logging: bool = False,
    ) -> DebugSnapshot:
        project = getattr(service, 'project', None)
        project_root = Path(getattr(project, 'root_path', Path.cwd())).resolve()

        raw_metrics: dict[str, Any] | None = None
        if self._runtime_metrics_provider is not None:
            try:
                raw_metrics = self._runtime_metrics_provider()
            except Exception as error:
                # Declared diagnostic boundary: runtime metrics read must not break modal open.
                self._sink.record_exception('diagnostics.runtime_metrics', error)
        frame_perf = _frame_perf_from_metrics(raw_metrics)

        log_records = _collect_log_records(service, self._sink)
        console_items = _collect_console_items(service)
        process_entries = _collect_process_entries(
            service, include_thread_stacks=include_thread_stacks
        )
        flight_items = _collect_flight_items(project_root)
        state_rows = _collect_state_rows(service, project_root, frame_perf)
        workspace_items = collect_workspace_items(service, project_root)

        error_count = self._sink.error_count()
        active_worker_count = sum(
            1 for entry in process_entries if entry.category == 'worker' and entry.active
        )
        flight_live_count = sum(1 for item in flight_items if not item.is_dump)
        flight_error_count = sum(1 for item in flight_items if item.is_error)
        thread_count = sum(1 for entry in process_entries if entry.category == 'thread')

        overview_rows = _collect_overview_rows(
            service,
            project_root,
            frame_perf,
            error_count=error_count,
            active_worker_count=active_worker_count,
            flight_count=flight_live_count,
            flight_errors=flight_error_count,
        )

        return DebugSnapshot(
            captured_at=datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S'),
            ide_version=__version__,
            python_version=platform.python_version(),
            platform_label=f'{platform.system()} {platform.release()}',
            project_root=str(project_root),
            error_count=error_count,
            active_worker_count=active_worker_count,
            flight_event_count=flight_live_count,
            flight_error_count=flight_error_count,
            thread_count=thread_count,
            overview_rows=tuple(overview_rows),
            log_records=tuple(log_records),
            process_entries=tuple(process_entries),
            flight_items=tuple(flight_items),
            state_rows=tuple(state_rows),
            workspace_items=tuple(workspace_items),
            frame_perf=frame_perf,
            console_items=tuple(console_items),
            thread_stacks_captured=include_thread_stacks,
            live_debug_logging=live_debug_logging,
        )
