"""Per-project WAL-mode SQLite ``StateRepository`` implementation."""

from __future__ import annotations

import contextlib
from pathlib import Path
import threading

from dandy_ide.infrastructure.sqlite_state.codec import (
    read_chat_messages,
    read_specifications,
    read_workspace_state,
    write_workspace_state,
)
from dandy_ide.infrastructure.sqlite_state.migration import migrate_json_into_sqlite
from dandy_ide.infrastructure.sqlite_state.schema import connect_workspace_db, ensure_schema
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.domain.serialization import JsonObject
    import sqlite3

WORKSPACE_DB_FILENAME = 'workspace.db'


class SqliteStateRepository:
    """ACID, WAL-mode SQLite repository backing ``<project>/.dandy/ide/workspace.db``.

    Safe for concurrent reads from ``dandy-ide mcp`` while the GUI writes
    incrementally, and automatically imports an existing ``workspace.json`` on
    first open when ``workspace.db`` does not exist yet.
    """

    def __init__(self, path: str | Path, *, legacy_json_paths: tuple[Path, ...] = ()) -> None:
        self.path = Path(path)
        self._legacy_json_paths = tuple(Path(p) for p in legacy_json_paths)
        self._lock = threading.RLock()
        self.last_recovery_notice: str | None = None
        self._initialized: bool = False

    def _open(self, *, create: bool) -> sqlite3.Connection | None:
        if (
            not create
            and not self.path.is_file()
            and not any(candidate.is_file() for candidate in self._legacy_json_paths)
        ):
            return None

        existed = self.path.is_file()
        connection = connect_workspace_db(self.path)
        ensure_schema(connection)
        if not existed and not self._initialized and self._legacy_json_paths:
            _migrated, notice = migrate_json_into_sqlite(connection, self._legacy_json_paths)
            if notice is not None:
                self.last_recovery_notice = notice
        self._initialized = True
        return connection

    def load(self, *, include_archived: bool = True) -> JsonObject:
        with self._lock:
            connection = self._open(create=False)
            if connection is None:
                return {}
            try:
                return read_workspace_state(connection, include_archived=include_archived)
            finally:
                connection.close()

    def load_archived_specifications(self, project_key: str) -> list[JsonObject]:
        """Lazily fetch only archived specifications for ``project_key``."""
        with self._lock:
            connection = self._open(create=False)
            if connection is None:
                return []
            try:
                return read_specifications(connection, project_key, archived=True)
            finally:
                connection.close()

    def load_chat_messages(self, project_key: str, chat_id: str) -> list[JsonObject]:
        """Lazily fetch messages for one discover chat without loading all chats."""
        with self._lock:
            connection = self._open(create=False)
            if connection is None:
                return []
            try:
                return read_chat_messages(connection, project_key, chat_id)
            finally:
                connection.close()

    def journal_mode(self) -> str:
        """Return the active SQLite journal mode (``wal``)."""
        with self._lock:
            connection = self._open(create=True)
            assert connection is not None
            try:
                row = connection.execute('PRAGMA journal_mode;').fetchone()
                return str(row[0]).lower() if row else ''
            finally:
                connection.close()

    def consume_recovery_notice(self) -> str | None:
        notice = self.last_recovery_notice
        self.last_recovery_notice = None
        return notice

    def save(self, state: JsonObject) -> None:
        with self._lock:
            connection = self._open(create=True)
            assert connection is not None
            try:
                write_workspace_state(connection, state)
            finally:
                connection.close()

    def close(self) -> None:
        """Best-effort WAL checkpoint on clean shutdown so workspace.db stays self-contained."""
        with self._lock:
            if not self.path.is_file():
                return
            connection: sqlite3.Connection | None = None
            try:
                connection = connect_workspace_db(self.path)
                connection.execute('PRAGMA wal_checkpoint(TRUNCATE);')
            except Exception:
                # Declared best-effort boundary (verified-live): WAL is crash-safe if busy or read-only.
                return
            finally:
                if connection is not None:
                    with contextlib.suppress(Exception):
                        connection.close()
