import contextlib
import json
from pathlib import Path
import sqlite3
from typing import Any

from dandy_ide.domain.diagnostics.models import WorkspaceInspectItem
from dandy_ide.infrastructure.diagnostics.exporter import redact_debug_value
from dandy_ide.infrastructure.state_paths import workspace_db_path

MAX_RAW_JSON_CHARS = 36_000
SQLITE_RECENT_ROW_LIMIT = 50
SQLITE_CELL_PREVIEW_CHARS = 200


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f'{size} B'
    if size < 1024 * 1024:
        return f'{size / 1024.0:.1f} KB'
    return f'{size / (1024.0 * 1024.0):.2f} MB'


def _format_sqlite_cell(value: object, *, column_name: str) -> str:
    redacted = redact_debug_value(value, key_hint=column_name)
    if redacted is None:
        return 'NULL'
    if isinstance(redacted, (bytes, bytearray)):
        return f'<{len(redacted)} bytes>'
    rendered = ' '.join(str(redacted).splitlines())
    if len(rendered) > SQLITE_CELL_PREVIEW_CHARS:
        return rendered[: SQLITE_CELL_PREVIEW_CHARS - 3] + '...'
    return rendered


def _fetch_recent_table_rows(
    cursor: sqlite3.Cursor, safe_table_name: str, *, limit: int = SQLITE_RECENT_ROW_LIMIT
) -> tuple[list[str], list[str]]:
    try:
        rows = cursor.execute(
            f'SELECT * FROM "{safe_table_name}" ORDER BY rowid DESC LIMIT ?',  # noqa: S608
            (limit,),
        ).fetchall()
    except sqlite3.OperationalError:
        rows = cursor.execute(
            f'SELECT * FROM "{safe_table_name}" LIMIT ?',  # noqa: S608
            (limit,),
        ).fetchall()
    columns = [str(col[0]) for col in (cursor.description or ())]
    formatted_rows: list[str] = []
    for row_index, raw_row in enumerate(rows, start=1):
        pairs = [
            f'{col}={_format_sqlite_cell(val, column_name=col)}'
            for col, val in zip(columns, raw_row, strict=False)
        ]
        formatted_rows.append(f'  [{row_index}] ' + ', '.join(pairs))
    return columns, formatted_rows


def _inspect_sqlite(db_path: Path) -> list[WorkspaceInspectItem]:
    items: list[WorkspaceInspectItem] = []
    if not db_path.is_file():
        items.append(
            WorkspaceInspectItem(
                category='sqlite',
                title='workspace.db (not yet created)',
                badge='SQLITE',
                summary=str(db_path),
                detail=f'Database file does not exist yet at:\n{db_path}',
            )
        )
        return items

    db_size = db_path.stat().st_size
    wal_path = Path(f'{db_path}-wal')
    wal_size = wal_path.stat().st_size if wal_path.is_file() else 0
    shm_path = Path(f'{db_path}-shm')
    shm_size = shm_path.stat().st_size if shm_path.is_file() else 0

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True, timeout=0.5)
        cur = conn.cursor()
        journal_mode = str(cur.execute('PRAGMA journal_mode').fetchone()[0])
        page_count = int(cur.execute('PRAGMA page_count').fetchone()[0])
        page_size = int(cur.execute('PRAGMA page_size').fetchone()[0])
        user_version = int(cur.execute('PRAGMA user_version').fetchone()[0])
        tables = [
            str(row[0])
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        table_lines: list[str] = []
        summary_table_sections: list[str] = []
        for table in tables:
            safe_name = table.replace('"', '""')
            count = int(cur.execute(f'SELECT COUNT(*) FROM "{safe_name}"').fetchone()[0])  # noqa: S608
            columns, recent_rows = _fetch_recent_table_rows(cur, safe_name)
            table_lines.append(f'{table}: {count} rows')
            row_section_header = (
                f'Last {len(recent_rows)} of {count} rows (newest first):'
                if recent_rows
                else 'Rows: (empty)'
            )
            columns_line = f'Columns: {", ".join(columns)}' if columns else 'Columns: (none)'
            table_detail_lines = [
                f'SQLite table `{table}` in {db_path}',
                f'Total rows: {count}',
                columns_line,
                '',
                row_section_header,
                *recent_rows,
            ]
            items.append(
                WorkspaceInspectItem(
                    category='sqlite',
                    title=f'Table: {table}',
                    badge='TABLE',
                    summary=f'{count} rows · showing last {len(recent_rows)}',
                    detail='\n'.join(table_detail_lines),
                )
            )
            summary_table_sections.append(
                f'=== {table} ({count} total, last {len(recent_rows)}) ==='
            )
            if recent_rows:
                summary_table_sections.extend(recent_rows)
            else:
                summary_table_sections.append('  (empty)')
            summary_table_sections.append('')
        summary_detail = '\n'.join(
            [
                f'Path: {db_path}',
                f'Size: {_format_bytes(db_size)} (WAL: {_format_bytes(wal_size)}, SHM: {_format_bytes(shm_size)})',
                f'Journal mode: {journal_mode}',
                f'Schema user_version: {user_version}',
                f'Pages: {page_count} x {page_size} B ({_format_bytes(page_count * page_size)})',
                '',
                'Tables:',
                *(f'  - {line}' for line in table_lines),
                '',
                f'Recent Rows (up to last {SQLITE_RECENT_ROW_LIMIT} per table):',
                *summary_table_sections,
            ]
        )
        items.insert(
            0,
            WorkspaceInspectItem(
                category='sqlite',
                title='SQLite Store Summary',
                badge='DB',
                summary=(
                    f'{_format_bytes(db_size)} · WAL {_format_bytes(wal_size)} · '
                    f'{len(tables)} tables · {journal_mode}'
                ),
                detail=summary_detail,
            ),
        )
    except Exception as error:
        # Declared diagnostic boundary: read-only DB inspection must never break the debug modal.
        items.append(
            WorkspaceInspectItem(
                category='sqlite',
                title='SQLite Inspection Error',
                badge='ERR',
                summary=str(error),
                detail=f'Failed reading {db_path}:\n{error}',
            )
        )
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
    return items


def collect_workspace_items(service: Any, project_root: Path) -> list[WorkspaceInspectItem]:
    """Collect read-only workspace, planning, discover, SQLite, and JSON inspection items."""
    items: list[WorkspaceInspectItem] = []

    workspace = getattr(service, 'workspace', None)
    planning = getattr(service, 'planning', None)
    library = getattr(planning, 'library', None)
    discover_svc = getattr(service, 'discover', None)
    discover_state = getattr(discover_svc, 'discover', None)
    explorer_svc = getattr(service, 'explorer', None)
    explorer_state = getattr(explorer_svc, 'explorer', None)

    specs = list(getattr(library, 'specs', ()) or ())
    chats = list(getattr(discover_state, 'chats', ()) or ())
    active_specs = [spec for spec in specs if not getattr(spec, 'archived', False)]
    archived_specs = [spec for spec in specs if getattr(spec, 'archived', False)]
    total_plans = sum(len(getattr(spec, 'plans', ())) for spec in specs)
    total_tasks = sum(
        len(getattr(plan, 'tasks', ())) for spec in specs for plan in getattr(spec, 'plans', ())
    )
    total_deviations = sum(
        len(getattr(task, 'deviations', ()))
        for spec in specs
        for plan in getattr(spec, 'plans', ())
        for task in getattr(plan, 'tasks', ())
    )

    selected_spec = getattr(library, 'selected_spec', None)
    selected_plan = getattr(library, 'selected_plan', None)
    selected_task = getattr(library, 'selected_task', None)
    selected_chat = getattr(discover_state, 'selected_chat', None)
    active_file = getattr(explorer_state, 'selected_path', '') or '(none)'

    summary_lines = [
        f'Project Root: {project_root}',
        f'Active Panel: {getattr(workspace, "active_panel", "?")}',
        f'Active File: {active_file}',
        f'Specs: {len(active_specs)} active / {len(archived_specs)} archived ({total_plans} plans, {total_tasks} tasks, {total_deviations} deviations)',
        f'Discover Chats: {len(chats)}',
        f'Selected Spec: {getattr(selected_spec, "id", None)} ({getattr(selected_spec, "title", "-")})',
        f'Selected Plan: {getattr(selected_plan, "id", None)} ({getattr(selected_plan, "name", "-")})',
        f'Selected Task: {getattr(selected_task, "id", None)}',
        f'Selected Chat: {getattr(selected_chat, "id", None)} ({getattr(selected_chat, "title", "-")})',
    ]
    items.append(
        WorkspaceInspectItem(
            category='summary',
            title='Workspace Overview',
            badge='SUMMARY',
            summary=(
                f'{len(active_specs)} specs · {total_plans} plans · '
                f'{total_tasks} tasks · {len(chats)} chats'
            ),
            detail='\n'.join(summary_lines),
        )
    )

    for spec in specs:
        plans = list(getattr(spec, 'plans', ()) or ())
        task_count = sum(len(getattr(plan, 'tasks', ())) for plan in plans)
        criteria = list(getattr(spec, 'criteria', ()) or ())
        zero_state = list(getattr(spec, 'zero_state', ()) or ())
        questions = list(getattr(spec, 'questions', ()) or ())
        status_val = str(getattr(spec, 'status', ''))
        kind_val = str(getattr(spec, 'kind', 'full'))
        archived_tag = ' [archived]' if getattr(spec, 'archived', False) else ''
        spec_detail_lines = [
            f'ID: {getattr(spec, "id", "")}',
            f'Title: {getattr(spec, "title", "")}{archived_tag}',
            f'Kind: {kind_val} · Status: {status_val}',
            f'Plans: {len(plans)} · Tasks: {task_count} · Criteria: {len(criteria)} · Zero State: {len(zero_state)} · Questions: {len(questions)}',
            '',
            'End State:',
            str(getattr(spec, 'end_state', '') or '(empty)'),
        ]
        if plans:
            spec_detail_lines.append('')
            spec_detail_lines.append('Plans:')
            for plan in plans:
                p_tasks = list(getattr(plan, 'tasks', ()) or ())
                spec_detail_lines.append(
                    f'  - [{getattr(plan, "status", "")}] {getattr(plan, "name", "")} '
                    f'({len(p_tasks)} tasks, id={getattr(plan, "id", "")})'
                )
        items.append(
            WorkspaceInspectItem(
                category='specs',
                title=f'{getattr(spec, "title", "Untitled Spec")}{archived_tag}',
                badge=status_val.upper()[:8] or 'SPEC',
                summary=f'{kind_val} · {len(plans)} plans · {task_count} tasks · {len(criteria)} criteria',
                detail='\n'.join(spec_detail_lines),
            )
        )

    for chat in chats:
        messages = list(getattr(chat, 'messages', ()) or ())
        archived_tag = ' [archived]' if getattr(chat, 'archived', False) else ''
        busy_tag = 'BUSY' if getattr(chat, 'busy', False) else 'CHAT'
        chat_lines = [
            f'ID: {getattr(chat, "id", "")}',
            f'Title: {getattr(chat, "title", "")}{archived_tag}',
            f'Messages: {len(messages)} · Busy: {bool(getattr(chat, "busy", False))}',
            f'Linked Spec: {getattr(chat, "linked_spec_id", None) or "(none)"}',
        ]
        if messages:
            last_msg = messages[-1]
            preview = str(getattr(last_msg, 'content', '') or '')[:400]
            chat_lines.extend(['', f'Latest ({getattr(last_msg, "role", "?")}):', preview])
        items.append(
            WorkspaceInspectItem(
                category='chats',
                title=f'{getattr(chat, "title", "Untitled Chat")}{archived_tag}',
                badge=busy_tag,
                summary=f'{len(messages)} messages · id={getattr(chat, "id", "")}',
                detail='\n'.join(chat_lines),
            )
        )

    items.extend(_inspect_sqlite(workspace_db_path(project_root)))

    raw_payload = redact_debug_value(
        {
            'project_root': str(project_root),
            'active_panel': getattr(workspace, 'active_panel', None),
            'selected_spec_id': getattr(selected_spec, 'id', None),
            'selected_plan_id': getattr(selected_plan, 'id', None),
            'selected_task_id': getattr(selected_task, 'id', None),
            'selected_chat_id': getattr(selected_chat, 'id', None),
            'active_file': active_file,
            'specs': [
                {
                    'id': getattr(spec, 'id', ''),
                    'title': getattr(spec, 'title', ''),
                    'kind': str(getattr(spec, 'kind', '')),
                    'status': str(getattr(spec, 'status', '')),
                    'archived': bool(getattr(spec, 'archived', False)),
                    'plan_count': len(getattr(spec, 'plans', ())),
                    'criteria_count': len(getattr(spec, 'criteria', ())),
                }
                for spec in specs
            ],
            'chats': [
                {
                    'id': getattr(chat, 'id', ''),
                    'title': getattr(chat, 'title', ''),
                    'archived': bool(getattr(chat, 'archived', False)),
                    'message_count': len(getattr(chat, 'messages', ())),
                }
                for chat in chats
            ],
        }
    )
    rendered_json = json.dumps(raw_payload, indent=2, default=str)
    if len(rendered_json) > MAX_RAW_JSON_CHARS:
        rendered_json = rendered_json[:MAX_RAW_JSON_CHARS] + '\n... (truncated)'
    items.append(
        WorkspaceInspectItem(
            category='json',
            title='Workspace State JSON (Redacted)',
            badge='JSON',
            summary=f'{len(rendered_json)} chars · {len(specs)} specs · {len(chats)} chats',
            detail=rendered_json,
        )
    )
    return items
