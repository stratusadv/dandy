"""Per-project WAL-mode SQLite ``StateRepository`` implementation."""

from __future__ import annotations

import contextlib
from pathlib import Path
import threading

from dandy_ide.infrastructure.sqlite_state.codec import (
    read_chat_messages,
    read_project_state,
    read_specifications,
    read_workspace_state,
    write_project_state,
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
        self._connection: sqlite3.Connection | None = None
        self._cached_data_version: int | None = None
        self._table_caches: dict[str, dict[str, dict[object, tuple[object, ...]]]] = {}

    def _invalidate_cache(self) -> None:
        self._cached_data_version = None
        self._table_caches.clear()

    def _close_connection(self) -> None:
        if self._connection is not None:
            with contextlib.suppress(Exception):
                self._connection.close()
            self._connection = None
        self._invalidate_cache()

    def _ensure_connection(self, *, create: bool) -> sqlite3.Connection | None:
        if self._connection is not None:
            if not self.path.is_file():
                self._close_connection()
            else:
                return self._connection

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
        self._connection = connection
        self._invalidate_cache()
        return connection

    def _sync_cache_with_data_version(self, connection: sqlite3.Connection) -> None:
        # measured: PRAGMA data_version increments whenever another connection commits, so
        # matching versions let incremental saves diff against in-memory rows without SELECT *.
        row = connection.execute('PRAGMA data_version;').fetchone()
        version = int(row[0]) if row else -1
        if self._cached_data_version != version:
            self._table_caches.clear()
            self._cached_data_version = version

    def load(self, *, include_archived: bool = True) -> JsonObject:
        with self._lock:
            connection = self._ensure_connection(create=False)
            if connection is None:
                return {}
            return read_workspace_state(connection, include_archived=include_archived)

    def load_project(self, project_key: str, *, include_archived: bool = True) -> JsonObject:
        """Load one project's state directly without scanning sibling projects."""
        with self._lock:
            connection = self._ensure_connection(create=False)
            if connection is None:
                return {}
            return read_project_state(connection, project_key, include_archived=include_archived)

    def load_archived_specifications(self, project_key: str) -> list[JsonObject]:
        """Lazily fetch only archived specifications for ``project_key``."""
        with self._lock:
            connection = self._ensure_connection(create=False)
            if connection is None:
                return []
            return read_specifications(connection, project_key, archived=True)

    def load_chat_messages(self, project_key: str, chat_id: str) -> list[JsonObject]:
        """Lazily fetch messages for one discover chat without loading all chats."""
        with self._lock:
            connection = self._ensure_connection(create=False)
            if connection is None:
                return []
            return read_chat_messages(connection, project_key, chat_id)

    def journal_mode(self) -> str:
        """Return the active SQLite journal mode (``wal``)."""
        with self._lock:
            connection = self._ensure_connection(create=True)
            assert connection is not None
            row = connection.execute('PRAGMA journal_mode;').fetchone()
            return str(row[0]).lower() if row else ''

    def consume_recovery_notice(self) -> str | None:
        notice = self.last_recovery_notice
        self.last_recovery_notice = None
        return notice

    def save(self, state: JsonObject) -> None:
        with self._lock:
            connection = self._ensure_connection(create=True)
            assert connection is not None
            self._sync_cache_with_data_version(connection)
            try:
                write_workspace_state(connection, state, project_table_caches=self._table_caches)
            except BaseException:
                # Declared transaction-cleanup boundary: any failure invalidates the row cache before re-raising.
                self._invalidate_cache()
                raise

    def save_project(
        self, project_key: str, entry: JsonObject, *, last_project: str | None = None
    ) -> None:
        """Incrementally persist one project's state without re-reading the database."""
        with self._lock:
            connection = self._ensure_connection(create=True)
            assert connection is not None
            self._sync_cache_with_data_version(connection)
            cache = self._table_caches.setdefault(project_key, {})
            try:
                write_project_state(
                    connection, project_key, entry, last_project=last_project, table_cache=cache
                )
            except BaseException:
                # Declared transaction-cleanup boundary: any failure invalidates the row cache before re-raising.
                self._invalidate_cache()
                raise

    def close(self) -> None:
        """Best-effort WAL checkpoint on clean shutdown so workspace.db stays self-contained."""
        with self._lock:
            if not self.path.is_file():
                self._close_connection()
                return
            connection = self._connection
            owns_temp = False
            try:
                if connection is None:
                    connection = connect_workspace_db(self.path)
                    owns_temp = True
                connection.execute('PRAGMA wal_checkpoint(TRUNCATE);')
            except Exception:
                # Declared best-effort boundary (verified-live): WAL is crash-safe if busy or read-only.
                return
            finally:
                if owns_temp and connection is not None:
                    with contextlib.suppress(Exception):
                        connection.close()
                self._close_connection()
