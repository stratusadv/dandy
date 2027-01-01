"""Normalized relational <-> workspace JSON codec with incremental diff-aware writes.

Each entity (specification, plan, task, deviation, question, discover chat,
discover message, agent metric, project preference) lives in its own relational
row so:
- unchanged rows are skipped on save (incremental writes instead of rewriting
  the entire workspace document);
- archived specs/chats and message histories can be queried lazily without
  deserializing the whole database; and
- unknown/future fields inside entity payloads survive round-trips losslessly.
"""

from __future__ import annotations

import json
from typing import Any, TYPE_CHECKING


if TYPE_CHECKING:
    from dandy_ide.domain.serialization import JsonObject
    import sqlite3

_STRUCTURAL_PROJECT_KEYS: frozenset[str] = frozenset(
    {'specifications', 'discover', 'agent_metrics'}
)
_STRUCTURAL_SPEC_KEYS: frozenset[str] = frozenset({'plans', 'questions'})
_STRUCTURAL_PLAN_KEYS: frozenset[str] = frozenset({'tasks'})
_STRUCTURAL_TASK_KEYS: frozenset[str] = frozenset({'deviations'})
_STRUCTURAL_CHAT_KEYS: frozenset[str] = frozenset({'messages'})


# Dynamic seam: arbitrary JSON-serializable payloads encoded into SQLite text columns.
def _encode(value: Any) -> str:
    return json.dumps(value, separators=(',', ':'))


def _decode_dict(raw: str) -> JsonObject:
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# Dynamic seam: arbitrary JSON values stored in SQLite meta/payload columns.
def _decode(raw: str) -> Any:
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return None


def _without_keys(mapping: JsonObject, excluded: frozenset[str]) -> JsonObject:
    return {key: value for key, value in mapping.items() if key not in excluded}


def _sync_keyed_table(
    connection: sqlite3.Connection,
    table: str,
    columns: tuple[str, ...],
    project_key: str,
    key_column: str,
    desired_rows: dict[str, tuple[object, ...]],
    *,
    table_cache: dict[str, dict[object, tuple[object, ...]]] | None = None,
) -> None:
    """Incrementally upsert only changed rows and delete removed rows for ``project_key``."""
    col_list = ', '.join(columns)
    cached_existing = table_cache.get(table) if table_cache is not None else None
    if cached_existing is not None:
        existing: dict[object, tuple[object, ...]] = cached_existing
    else:
        existing = {}
        cursor = connection.execute(
            f'SELECT {col_list} FROM {table} WHERE project_key = ?;', (project_key,)
        )
        key_index = columns.index(key_column)
        for row in cursor.fetchall():
            row_tuple = tuple(row)
            existing[str(row_tuple[key_index])] = row_tuple

    removed_keys = [key for key in existing if key not in desired_rows]
    if removed_keys:
        connection.executemany(
            f'DELETE FROM {table} WHERE project_key = ? AND {key_column} = ?;',
            [(project_key, key) for key in removed_keys],
        )

    changed_rows = [
        row_tuple for key, row_tuple in desired_rows.items() if existing.get(key) != row_tuple
    ]
    if changed_rows:
        placeholders = ', '.join('?' for _ in columns)
        update_columns = [column for column in columns if column not in ('project_key', key_column)]
        # verified-live: ON CONFLICT DO UPDATE updates in-place without triggering ON DELETE
        # CASCADE on child tables (unlike INSERT OR REPLACE which deletes before inserting).
        update_clause = ', '.join(f'{column} = excluded.{column}' for column in update_columns)
        connection.executemany(
            f'INSERT INTO {table} ({col_list}) VALUES ({placeholders}) '
            f'ON CONFLICT(project_key, {key_column}) DO UPDATE SET {update_clause};',
            changed_rows,
        )
    if table_cache is not None:
        table_cache[table] = dict(desired_rows)


def _sync_discover_messages(
    connection: sqlite3.Connection,
    project_key: str,
    desired_rows: dict[tuple[str, int], tuple[object, ...]],
    *,
    table_cache: dict[str, dict[object, tuple[object, ...]]] | None = None,
) -> None:
    """Incrementally upsert changed discover messages and delete removed ones."""
    cached_existing = table_cache.get('discover_messages') if table_cache is not None else None
    if cached_existing is not None:
        existing: dict[object, tuple[object, ...]] = cached_existing
    else:
        existing = {}
        cursor = connection.execute(
            'SELECT project_key, chat_id, position, role, content, payload_json '
            'FROM discover_messages WHERE project_key = ?;',
            (project_key,),
        )
        for row in cursor.fetchall():
            row_tuple = tuple(row)
            existing[(str(row_tuple[1]), int(row_tuple[2]))] = row_tuple

    removed = [key for key in existing if key not in desired_rows]
    if removed:
        connection.executemany(
            'DELETE FROM discover_messages WHERE project_key = ? AND chat_id = ? AND position = ?;',
            [
                (project_key, str(key[0]), int(key[1]))
                for key in removed
                if isinstance(key, tuple) and len(key) == 2
            ],
        )

    changed = [
        row_tuple for key, row_tuple in desired_rows.items() if existing.get(key) != row_tuple
    ]
    if changed:
        connection.executemany(
            'INSERT INTO discover_messages '
            '(project_key, chat_id, position, role, content, payload_json) '
            'VALUES (?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(project_key, chat_id, position) DO UPDATE SET '
            'role = excluded.role, content = excluded.content, '
            'payload_json = excluded.payload_json;',
            changed,
        )
    if table_cache is not None:
        table_cache['discover_messages'] = dict(desired_rows)


def write_project_state(
    connection: sqlite3.Connection,
    project_key: str,
    entry: JsonObject,
    *,
    last_project: str | None = None,
    table_cache: dict[str, dict[object, tuple[object, ...]]] | None = None,
) -> None:
    """Persist one project's state atomically without reading or touching sibling projects."""
    connection.execute('BEGIN IMMEDIATE;')
    try:
        if last_project is not None:
            encoded_last = _encode(last_project)
            existing_row = connection.execute(
                "SELECT value_json FROM workspace_meta WHERE key = 'last_project';"
            ).fetchone()
            if existing_row is None or str(existing_row[0]) != encoded_last:
                connection.execute(
                    "INSERT OR REPLACE INTO workspace_meta (key, value_json) VALUES ('last_project', ?);",
                    (encoded_last,),
                )
        _write_single_project(connection, project_key, entry, table_cache=table_cache)
        connection.execute('COMMIT;')
    except BaseException:
        # Declared transaction rollback boundary (verified-live): roll back any mid-write failure before re-raising.
        connection.execute('ROLLBACK;')
        raise


def write_workspace_state(
    connection: sqlite3.Connection,
    state: JsonObject,
    *,
    project_table_caches: dict[str, dict[str, dict[object, tuple[object, ...]]]] | None = None,
) -> None:
    """Persist the workspace state envelope atomically inside one SQLite transaction."""
    projects = state.get('projects')
    project_map: dict[str, JsonObject] = (
        {
            project_key: entry
            for project_key, entry in projects.items()
            if isinstance(project_key, str) and isinstance(entry, dict)
        }
        if isinstance(projects, dict)
        else {}
    )

    workspace_meta = {key: _encode(value) for key, value in state.items() if key != 'projects'}

    connection.execute('BEGIN IMMEDIATE;')
    try:
        existing_meta = {
            str(row['key']): str(row['value_json'])
            for row in connection.execute('SELECT key, value_json FROM workspace_meta;')
        }
        removed_meta = [key for key in existing_meta if key not in workspace_meta]
        if removed_meta:
            connection.executemany(
                'DELETE FROM workspace_meta WHERE key = ?;', [(key,) for key in removed_meta]
            )
        changed_meta = [
            (key, value) for key, value in workspace_meta.items() if existing_meta.get(key) != value
        ]
        if changed_meta:
            connection.executemany(
                'INSERT OR REPLACE INTO workspace_meta (key, value_json) VALUES (?, ?);',
                changed_meta,
            )

        existing_projects = {
            str(row[0])
            for row in connection.execute(
                'SELECT DISTINCT project_key FROM project_meta '
                'UNION SELECT DISTINCT project_key FROM specifications '
                'UNION SELECT DISTINCT project_key FROM discover_chats '
                'UNION SELECT DISTINCT project_key FROM agent_metrics;'
            )
        }
        for stale_project in existing_projects - set(project_map):
            for table in ('project_meta', 'specifications', 'discover_chats', 'agent_metrics'):
                connection.execute(f'DELETE FROM {table} WHERE project_key = ?;', (stale_project,))
            if project_table_caches is not None:
                project_table_caches.pop(stale_project, None)

        for project_key, entry in project_map.items():
            cache = (
                project_table_caches.setdefault(project_key, {})
                if project_table_caches is not None
                else None
            )
            _write_single_project(connection, project_key, entry, table_cache=cache)

        connection.execute('COMMIT;')
    except BaseException:
        # Declared transaction rollback boundary (verified-live): roll back any mid-write failure before re-raising.
        connection.execute('ROLLBACK;')
        raise


def _write_single_project(
    connection: sqlite3.Connection,
    project_key: str,
    entry: JsonObject,
    *,
    table_cache: dict[str, dict[object, tuple[object, ...]]] | None = None,
) -> None:
    meta_rows: dict[str, tuple[object, ...]] = {}
    for key, value in entry.items():
        if key not in _STRUCTURAL_PROJECT_KEYS:
            meta_rows[key] = (project_key, key, _encode(value))

    raw_discover = entry.get('discover')
    discover_dict = raw_discover if isinstance(raw_discover, dict) else {}
    for discover_key, discover_value in discover_dict.items():
        if discover_key != 'chats':
            meta_key = f'discover.{discover_key}'
            meta_rows[meta_key] = (project_key, meta_key, _encode(discover_value))

    _sync_keyed_table(
        connection,
        'project_meta',
        ('project_key', 'key', 'value_json'),
        project_key,
        'key',
        meta_rows,
        table_cache=table_cache,
    )

    spec_rows: dict[str, tuple[object, ...]] = {}
    plan_rows: dict[str, tuple[object, ...]] = {}
    task_rows: dict[str, tuple[object, ...]] = {}
    deviation_rows: dict[str, tuple[object, ...]] = {}
    question_rows: dict[str, tuple[object, ...]] = {}

    raw_specs = entry.get('specifications')
    for spec_pos, spec in enumerate(raw_specs if isinstance(raw_specs, list) else []):
        if not isinstance(spec, dict):
            continue
        spec_id = str(spec.get('id') or f'spec-{spec_pos}')
        spec_payload = _encode(_without_keys(spec, _STRUCTURAL_SPEC_KEYS))
        spec_rows[spec_id] = (
            project_key,
            spec_id,
            spec_pos,
            str(spec.get('name') or ''),
            str(spec.get('end_state') or ''),
            str(spec.get('status') or ''),
            1 if spec.get('archived') else 0,
            spec_payload,
        )

        raw_questions = spec.get('questions')
        for q_pos, question in enumerate(raw_questions if isinstance(raw_questions, list) else []):
            if not isinstance(question, dict):
                continue
            q_id = str(question.get('id') or f'{spec_id}-q-{q_pos}')
            question_rows[q_id] = (
                project_key,
                q_id,
                spec_id,
                q_pos,
                1 if question.get('answer') else 0,
                _encode(question),
            )

        raw_plans = spec.get('plans')
        for plan_pos, plan in enumerate(raw_plans if isinstance(raw_plans, list) else []):
            if not isinstance(plan, dict):
                continue
            plan_id = str(plan.get('id') or f'{spec_id}-plan-{plan_pos}')
            plan_rows[plan_id] = (
                project_key,
                plan_id,
                spec_id,
                plan_pos,
                str(plan.get('name') or ''),
                str(plan.get('status') or ''),
                1 if plan.get('archived') else 0,
                _encode(_without_keys(plan, _STRUCTURAL_PLAN_KEYS)),
            )

            raw_tasks = plan.get('tasks')
            for task_pos, task in enumerate(raw_tasks if isinstance(raw_tasks, list) else []):
                if not isinstance(task, dict):
                    continue
                task_id = str(task.get('id') or f'{plan_id}-task-{task_pos}')
                task_rows[task_id] = (
                    project_key,
                    task_id,
                    plan_id,
                    task_pos,
                    str(task.get('status') or ''),
                    1 if task.get('archived') else 0,
                    _encode(_without_keys(task, _STRUCTURAL_TASK_KEYS)),
                )

                raw_deviations = task.get('deviations')
                for dev_pos, deviation in enumerate(
                    raw_deviations if isinstance(raw_deviations, list) else []
                ):
                    if not isinstance(deviation, dict):
                        continue
                    dev_id = str(deviation.get('id') or f'{task_id}-dev-{dev_pos}')
                    deviation_rows[dev_id] = (
                        project_key,
                        dev_id,
                        task_id,
                        dev_pos,
                        1 if deviation.get('acknowledged') else 0,
                        _encode(deviation),
                    )

    _sync_keyed_table(
        connection,
        'specifications',
        (
            'project_key',
            'id',
            'position',
            'name',
            'end_state',
            'status',
            'archived',
            'payload_json',
        ),
        project_key,
        'id',
        spec_rows,
        table_cache=table_cache,
    )
    _sync_keyed_table(
        connection,
        'plans',
        ('project_key', 'id', 'spec_id', 'position', 'name', 'status', 'archived', 'payload_json'),
        project_key,
        'id',
        plan_rows,
        table_cache=table_cache,
    )
    _sync_keyed_table(
        connection,
        'tasks',
        ('project_key', 'id', 'plan_id', 'position', 'status', 'archived', 'payload_json'),
        project_key,
        'id',
        task_rows,
        table_cache=table_cache,
    )
    _sync_keyed_table(
        connection,
        'deviations',
        ('project_key', 'id', 'task_id', 'position', 'acknowledged', 'payload_json'),
        project_key,
        'id',
        deviation_rows,
        table_cache=table_cache,
    )
    _sync_keyed_table(
        connection,
        'questions',
        ('project_key', 'id', 'spec_id', 'position', 'answered', 'payload_json'),
        project_key,
        'id',
        question_rows,
        table_cache=table_cache,
    )

    chat_rows: dict[str, tuple[object, ...]] = {}
    message_rows: dict[tuple[str, int], tuple[object, ...]] = {}
    raw_chats = discover_dict.get('chats')
    for chat_pos, chat in enumerate(raw_chats if isinstance(raw_chats, list) else []):
        if not isinstance(chat, dict):
            continue
        chat_id = str(chat.get('id') or f'chat-{chat_pos}')
        raw_updated = chat.get('updated_at')
        updated_at = float(raw_updated) if isinstance(raw_updated, (int, float)) else 0.0
        chat_rows[chat_id] = (
            project_key,
            chat_id,
            chat_pos,
            str(chat.get('title') or ''),
            1 if chat.get('archived') else 0,
            updated_at,
            _encode(_without_keys(chat, _STRUCTURAL_CHAT_KEYS)),
        )
        raw_messages = chat.get('messages')
        for msg_pos, msg in enumerate(raw_messages if isinstance(raw_messages, list) else []):
            if not isinstance(msg, dict):
                continue
            message_rows[(chat_id, msg_pos)] = (
                project_key,
                chat_id,
                msg_pos,
                str(msg.get('role') or ''),
                str(msg.get('content') or ''),
                _encode(msg),
            )

    _sync_keyed_table(
        connection,
        'discover_chats',
        ('project_key', 'id', 'position', 'title', 'archived', 'updated_at', 'payload_json'),
        project_key,
        'id',
        chat_rows,
        table_cache=table_cache,
    )
    _sync_discover_messages(connection, project_key, message_rows, table_cache=table_cache)

    metric_rows: dict[str, tuple[object, ...]] = {}
    raw_metrics = entry.get('agent_metrics')
    if isinstance(raw_metrics, dict):
        for metric_key, metric_value in raw_metrics.items():
            if isinstance(metric_key, str) and isinstance(metric_value, int):
                metric_rows[metric_key] = (project_key, metric_key, metric_value)
    _sync_keyed_table(
        connection,
        'agent_metrics',
        ('project_key', 'metric_key', 'metric_value'),
        project_key,
        'metric_key',
        metric_rows,
        table_cache=table_cache,
    )


def read_project_state(
    connection: sqlite3.Connection, project_key: str, *, include_archived: bool = True
) -> JsonObject:
    """Load one project's state dictionary directly without scanning sibling projects."""
    return _read_single_project(connection, project_key, include_archived=include_archived)


def read_workspace_state(
    connection: sqlite3.Connection, *, include_archived: bool = True
) -> JsonObject:
    """Reconstruct the workspace state envelope from normalized SQLite tables."""
    result: JsonObject = {}
    for row in connection.execute('SELECT key, value_json FROM workspace_meta;'):
        result[str(row['key'])] = _decode(str(row['value_json']))

    project_keys = sorted(
        {
            str(row[0])
            for row in connection.execute(
                'SELECT DISTINCT project_key FROM project_meta '
                'UNION SELECT DISTINCT project_key FROM specifications '
                'UNION SELECT DISTINCT project_key FROM discover_chats '
                'UNION SELECT DISTINCT project_key FROM agent_metrics;'
            )
        }
    )
    if not project_keys:
        return result

    projects: dict[str, JsonObject] = {}
    for project_key in project_keys:
        projects[project_key] = _read_single_project(
            connection, project_key, include_archived=include_archived
        )
    result['projects'] = projects
    return result


def read_specifications(
    connection: sqlite3.Connection, project_key: str, *, archived: bool | None = None
) -> list[JsonObject]:
    """Load specifications (with nested plans, tasks, deviations, questions) for one project."""
    where_clause = 'WHERE project_key = ?'
    params: list[object] = [project_key]
    if archived is not None:
        where_clause += ' AND archived = ?'
        params.append(1 if archived else 0)

    spec_rows = connection.execute(
        f'SELECT id, payload_json FROM specifications {where_clause} ORDER BY position ASC;', params
    ).fetchall()
    if not spec_rows:
        return []

    spec_ids = {str(row['id']) for row in spec_rows}

    questions_by_spec: dict[str, list[JsonObject]] = {}
    for row in connection.execute(
        'SELECT spec_id, payload_json FROM questions WHERE project_key = ? ORDER BY position ASC;',
        (project_key,),
    ):
        spec_id = str(row['spec_id'])
        if spec_id in spec_ids:
            questions_by_spec.setdefault(spec_id, []).append(_decode(str(row['payload_json'])))

    plans_by_spec: dict[str, list[JsonObject]] = {}
    plan_ids: set[str] = set()
    for row in connection.execute(
        'SELECT id, spec_id, payload_json FROM plans WHERE project_key = ? ORDER BY position ASC;',
        (project_key,),
    ):
        spec_id = str(row['spec_id'])
        if spec_id not in spec_ids:
            continue
        plan_id = str(row['id'])
        plan_ids.add(plan_id)
        plan_dict = _decode_dict(str(row['payload_json']))
        plans_by_spec.setdefault(spec_id, []).append(plan_dict)

    tasks_by_plan: dict[str, list[JsonObject]] = {}
    task_ids: set[str] = set()
    if plan_ids:
        for row in connection.execute(
            'SELECT id, plan_id, payload_json FROM tasks WHERE project_key = ? ORDER BY position ASC;',
            (project_key,),
        ):
            plan_id = str(row['plan_id'])
            if plan_id not in plan_ids:
                continue
            task_id = str(row['id'])
            task_ids.add(task_id)
            task_dict = _decode_dict(str(row['payload_json']))
            tasks_by_plan.setdefault(plan_id, []).append(task_dict)

    deviations_by_task: dict[str, list[JsonObject]] = {}
    if task_ids:
        for row in connection.execute(
            'SELECT task_id, payload_json FROM deviations WHERE project_key = ? ORDER BY position ASC;',
            (project_key,),
        ):
            task_id = str(row['task_id'])
            if task_id in task_ids:
                deviations_by_task.setdefault(task_id, []).append(_decode(str(row['payload_json'])))

    for plan_list in plans_by_spec.values():
        for plan_dict in plan_list:
            plan_tasks = tasks_by_plan.get(str(plan_dict.get('id') or ''), [])
            for task_dict in plan_tasks:
                task_dict['deviations'] = deviations_by_task.get(str(task_dict.get('id') or ''), [])
            plan_dict['tasks'] = plan_tasks

    specs: list[JsonObject] = []
    for row in spec_rows:
        spec_id = str(row['id'])
        spec_dict = _decode_dict(str(row['payload_json']))
        spec_dict['plans'] = plans_by_spec.get(spec_id, [])
        spec_dict['questions'] = questions_by_spec.get(spec_id, [])
        specs.append(spec_dict)
    return specs


def read_chat_messages(
    connection: sqlite3.Connection, project_key: str, chat_id: str
) -> list[JsonObject]:
    """Lazily load all messages for a single discover chat in order."""
    return [
        _decode(str(row['payload_json']))
        for row in connection.execute(
            'SELECT payload_json FROM discover_messages '
            'WHERE project_key = ? AND chat_id = ? ORDER BY position ASC;',
            (project_key, chat_id),
        )
    ]


def _read_single_project(
    connection: sqlite3.Connection, project_key: str, *, include_archived: bool = True
) -> JsonObject:
    entry: JsonObject = {}
    discover_meta: JsonObject = {}

    for row in connection.execute(
        'SELECT key, value_json FROM project_meta WHERE project_key = ?;', (project_key,)
    ):
        key = str(row['key'])
        value = _decode(str(row['value_json']))
        if key.startswith('discover.'):
            discover_meta[key[len('discover.') :]] = value
        else:
            entry[key] = value

    entry['specifications'] = read_specifications(
        connection, project_key, archived=None if include_archived else False
    )

    chat_where = 'WHERE project_key = ?'
    chat_params: list[object] = [project_key]
    if not include_archived:
        chat_where += ' AND archived = 0'
    chat_rows = connection.execute(
        f'SELECT id, payload_json FROM discover_chats {chat_where} ORDER BY position ASC;',
        chat_params,
    ).fetchall()

    messages_by_chat: dict[str, list[JsonObject]] = {}
    if chat_rows:
        chat_ids = {str(row['id']) for row in chat_rows}
        for row in connection.execute(
            'SELECT chat_id, payload_json FROM discover_messages '
            'WHERE project_key = ? ORDER BY position ASC;',
            (project_key,),
        ):
            chat_id = str(row['chat_id'])
            if chat_id in chat_ids:
                messages_by_chat.setdefault(chat_id, []).append(_decode(str(row['payload_json'])))

    chats: list[JsonObject] = []
    for row in chat_rows:
        chat_id = str(row['id'])
        chat_dict = _decode_dict(str(row['payload_json']))
        chat_dict['messages'] = messages_by_chat.get(chat_id, [])
        chats.append(chat_dict)

    if chats or discover_meta:
        discover_entry: JsonObject = {'chats': chats, **discover_meta}
        entry['discover'] = discover_entry

    metrics: dict[str, int] = {
        str(row['metric_key']): int(row['metric_value'])
        for row in connection.execute(
            'SELECT metric_key, metric_value FROM agent_metrics WHERE project_key = ?;',
            (project_key,),
        )
    }
    if metrics:
        entry['agent_metrics'] = metrics

    return entry
