from dataclasses import asdict

from dandy_ide.domain.diagnostics.models import DebugSnapshot


def format_debug_report_markdown(snapshot: DebugSnapshot) -> str:
    """Format a compact, issue-ready Markdown summary from a diagnostic snapshot."""
    perf = snapshot.frame_perf
    lines: list[str] = [
        f'# Dandy IDE Diagnostics Report ({snapshot.captured_at})',
        '',
        '## Environment',
        f'- **IDE**: v{snapshot.ide_version}',
        f'- **Python**: {snapshot.python_version} ({snapshot.platform_label})',
        f'- **Project**: `{snapshot.project_root}`',
        (
            f'- **Renderer**: {perf.presenter_backend} '
            f'({"GPU" if perf.gpu_accelerated else "CPU"}) '
            f'{perf.window_size[0]}x{perf.window_size[1]}'
        ),
        (
            f'- **Frame Perf** ({perf.sample_count} frames): '
            f'avg {perf.avg_frame_ms:.2f}ms · p95 {perf.p95_frame_ms:.2f}ms · '
            f'max {perf.max_frame_ms:.2f}ms · draw {perf.draw_ratio * 100:.0f}%'
        ),
        (
            f'- **Counters**: {snapshot.error_count} errors · '
            f'{snapshot.active_worker_count} active workers · '
            f'{snapshot.thread_count} threads · '
            f'{snapshot.flight_event_count} flight events ({snapshot.flight_error_count} failures)'
        ),
        '',
    ]

    if snapshot.overview_rows:
        lines.append('## Overview')
        lines.extend(
            f'- **{row.section} / {row.label}**: {row.value}' for row in snapshot.overview_rows[:20]
        )
        lines.append('')

    errors = [rec for rec in snapshot.log_records if rec.category == 'error']
    if errors:
        lines.append(f'## Recent Errors ({len(errors)})')
        lines.extend(
            f'- `[{rec.timestamp}]` **{rec.source}**: {rec.message}' for rec in errors[:10]
        )
        lines.append('')

    active_workers = [
        entry for entry in snapshot.process_entries if entry.category == 'worker' and entry.active
    ]
    if active_workers:
        lines.append(f'## Active Workers ({len(active_workers)})')
        lines.extend(
            f'- **{entry.name}** (`{entry.status}`): {entry.summary}'
            for entry in active_workers[:15]
        )
        lines.append('')

    recent_flight = snapshot.flight_items[:15]
    if recent_flight:
        lines.append(f'## Recent LLM Flight Events ({len(recent_flight)})')
        lines.extend(
            (
                f'- `[{item.event_type}]` {item.object_name}.{item.callable_name} '
                f'({item.run_time_seconds:.2f}s, {item.token_usage} tok): {item.summary}'
            )
            for item in recent_flight
        )
        lines.append('')

    recent_logs = snapshot.log_records[:15]
    if recent_logs:
        lines.append(f'## Recent Logs ({len(recent_logs)})')
        lines.extend(
            f'- `[{rec.timestamp}] [{rec.level}]` {rec.source}: {rec.message}'
            for rec in recent_logs
        )
        lines.append('')

    return '\n'.join(lines).strip() + '\n'


def serialize_debug_bundle(snapshot: DebugSnapshot) -> dict[str, object]:
    """Serialize the complete snapshot into a JSON-ready dictionary for export."""
    return asdict(snapshot)
