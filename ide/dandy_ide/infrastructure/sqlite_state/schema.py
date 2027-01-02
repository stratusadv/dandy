"""SQLite schema and WAL connection setup for per-project IDE workspaces."""

from __future__ import annotations

import contextlib
import os
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

SCHEMA_VERSION = 1
BUSY_TIMEOUT_MS = 5000

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workspace_meta (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_meta (
    project_key TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    PRIMARY KEY (project_key, key)
);

CREATE TABLE IF NOT EXISTS specifications (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    end_state TEXT NOT NULL,
    status TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id)
);
CREATE INDEX IF NOT EXISTS idx_specifications_project_archived
    ON specifications (project_key, archived, position);

CREATE TABLE IF NOT EXISTS plans (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    spec_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    status TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id),
    FOREIGN KEY (project_key, spec_id)
        REFERENCES specifications (project_key, id)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_plans_spec
    ON plans (project_key, spec_id, position);

CREATE TABLE IF NOT EXISTS tasks (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    status TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id),
    FOREIGN KEY (project_key, plan_id)
        REFERENCES plans (project_key, id)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tasks_plan
    ON tasks (project_key, plan_id, position);

CREATE TABLE IF NOT EXISTS deviations (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id),
    FOREIGN KEY (project_key, task_id)
        REFERENCES tasks (project_key, id)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_deviations_task
    ON deviations (project_key, task_id, position);

CREATE TABLE IF NOT EXISTS questions (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    spec_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    answered INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id),
    FOREIGN KEY (project_key, spec_id)
        REFERENCES specifications (project_key, id)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_questions_spec
    ON questions (project_key, spec_id, position);

CREATE TABLE IF NOT EXISTS chats (
    project_key TEXT NOT NULL,
    id TEXT NOT NULL,
    position INTEGER NOT NULL,
    title TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0.0,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, id)
);
CREATE INDEX IF NOT EXISTS idx_chats_project_archived
    ON chats (project_key, archived, position);

CREATE TABLE IF NOT EXISTS chat_messages (
    project_key TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (project_key, chat_id, position),
    FOREIGN KEY (project_key, chat_id)
        REFERENCES chats (project_key, id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS agent_metrics (
    project_key TEXT NOT NULL,
    metric_key TEXT NOT NULL,
    metric_value INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_key, metric_key)
);
"""


def connect_workspace_db(db_path: Path) -> sqlite3.Connection:
    """Open a WAL-mode SQLite connection configured for safe concurrent GUI + MCP access."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'posix':
        with contextlib.suppress(OSError):
            db_path.parent.chmod(0o700)
    connection = sqlite3.connect(
        str(db_path),
        timeout=BUSY_TIMEOUT_MS / 1000.0,
        isolation_level=None,
        check_same_thread=False,
    )
    if os.name == 'posix':
        with contextlib.suppress(OSError):
            db_path.chmod(0o600)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA trusted_schema=OFF;')
    connection.execute('PRAGMA journal_mode=WAL;')
    connection.execute('PRAGMA synchronous=NORMAL;')
    connection.execute('PRAGMA foreign_keys=ON;')
    connection.execute(f'PRAGMA busy_timeout={BUSY_TIMEOUT_MS};')
    return connection


_REQUIRED_TABLES: frozenset[str] = frozenset(
    {
        'workspace_meta',
        'project_meta',
        'specifications',
        'plans',
        'tasks',
        'deviations',
        'questions',
        'chats',
        'chat_messages',
        'agent_metrics',
    }
)


def ensure_schema(connection: sqlite3.Connection) -> None:
    """Create all normalized workspace tables and record ``PRAGMA user_version``."""
    current_version = int(connection.execute('PRAGMA user_version;').fetchone()[0])
    existing_tables = {
        str(row[0])
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table';")
    }
    if current_version >= SCHEMA_VERSION and _REQUIRED_TABLES.issubset(existing_tables):
        return
    connection.executescript(_SCHEMA_SQL)
    connection.execute(f'PRAGMA user_version = {SCHEMA_VERSION};')
