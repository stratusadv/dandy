"""One-time non-destructive migration from ``workspace.json`` to ``workspace.db``."""

from __future__ import annotations


from dandy_ide.infrastructure.atomic_io import load_json_object_with_recovery
from dandy_ide.infrastructure.sqlite_state.codec import write_workspace_state
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import sqlite3
    from pathlib import Path


def migrate_json_into_sqlite(
    connection: sqlite3.Connection, json_paths: tuple[Path, ...]
) -> tuple[bool, str | None]:
    """Import the first existing ``workspace.json`` into an empty SQLite database.

    Leaves the source JSON file untouched on disk as a read-only backup.
    Returns ``(migrated, recovery_notice)``.
    """
    for candidate in json_paths:
        if not candidate.is_file():
            continue
        data, notice = load_json_object_with_recovery(candidate)
        if not data:
            return False, notice
        write_workspace_state(connection, data)
        return True, notice
    return False, None
