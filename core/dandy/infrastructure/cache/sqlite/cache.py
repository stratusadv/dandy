import sqlite3
from typing import Any

from dandy.infrastructure.cache.cache import BaseCache
from dandy.infrastructure.cache.sqlite.codec import deserialize_cache_value, serialize_cache_value
from dandy.infrastructure.cache.sqlite.connection import SqliteConnection
from dandy.shared.constants import CACHE_DEFAULT_NAME, SQLITE_CACHE_DB_NAME, SQLITE_CACHE_TABLE_NAME

_CACHE_INDEX_NAME = f'idx_{SQLITE_CACHE_TABLE_NAME}_name_created'


def _is_missing_table_error(error: sqlite3.OperationalError) -> bool:
    return 'no such table' in str(error).lower()


class SqliteCache(BaseCache):
    cache_name: str
    limit: int

    def model_post_init(self, __context: Any, /) -> None:
        self._create_table()

    def __len__(self) -> int:
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            return self._count_rows(connection.cursor())

    def _count_rows(self, cursor: sqlite3.Cursor) -> int:
        try:
            cursor.execute(
                f'SELECT COUNT(*) FROM {SQLITE_CACHE_TABLE_NAME} WHERE cache_name = ?',
                (self.cache_name,),
            )
            return cursor.fetchone()[0]
        except sqlite3.OperationalError as error:
            if _is_missing_table_error(error):
                return 0
            raise

    @staticmethod
    def _ensure_table(connection: sqlite3.Connection) -> None:
        cursor = connection.cursor()

        # upstream-bug in the original schema: a single-column PRIMARY KEY (key)
        # let two cache namespaces overwrite each other's rows; existing tables
        # migrate to the composite (key, cache_name) key.
        cursor.execute(f'PRAGMA table_info({SQLITE_CACHE_TABLE_NAME})')
        columns = cursor.fetchall()
        if columns:
            pk_columns = {row[1] for row in columns if row[5] > 0}
            if pk_columns != {'key', 'cache_name'}:
                cursor.execute(f'DROP TABLE {SQLITE_CACHE_TABLE_NAME}')

        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {SQLITE_CACHE_TABLE_NAME} (
                key TEXT NOT NULL,
                value BLOB,
                cache_name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (key, cache_name)
            )
        """)
        cursor.execute(
            f'CREATE INDEX IF NOT EXISTS {_CACHE_INDEX_NAME} '
            f'ON {SQLITE_CACHE_TABLE_NAME} (cache_name, created_at)'
        )

    @classmethod
    def _create_table(cls) -> None:
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            cls._ensure_table(connection)
            connection.commit()

    def get(self, key: str) -> Any | None:
        # Dynamic seam: a cache holds any pickled value a decorated function returned.
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            cursor = connection.cursor()

            try:
                cursor.execute(
                    f'SELECT value FROM {SQLITE_CACHE_TABLE_NAME} WHERE key = ? AND cache_name = ?',
                    (key, self.cache_name),
                )
            except sqlite3.OperationalError as error:
                if _is_missing_table_error(error):
                    return None
                raise

            result = cursor.fetchone()

            if result:
                return deserialize_cache_value(result[0])

            return None

    def set(self, key: str, value: Any) -> None:
        # Dynamic seam: a cache stores any safely serializable value a decorated function returned.
        value_bytes = serialize_cache_value(value)

        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            cursor = connection.cursor()

            try:
                self._upsert(cursor, key, value_bytes)
            except sqlite3.OperationalError as error:
                if not _is_missing_table_error(error):
                    raise
                # measured: destroy_all() can remove the DB file after init, and
                # every later statement failed until the table was re-created.
                self._ensure_table(connection)
                self._upsert(cursor, key, value_bytes)

            self._clean_with_cursor(cursor)
            connection.commit()

    def _upsert(self, cursor: sqlite3.Cursor, key: str, value_bytes: bytes) -> None:
        # upstream-documented (SQLite docs): INSERT OR REPLACE deletes and
        # re-inserts on conflict so both the sub-second timestamp and the rowid
        # advance, refreshing eviction recency even when multiple writes land
        # within the same millisecond.
        cursor.execute(
            f'INSERT OR REPLACE INTO {SQLITE_CACHE_TABLE_NAME} '
            f'(key, value, cache_name, created_at) '
            f"VALUES (?, ?, ?, strftime('%Y-%m-%d %H:%M:%f', 'now'))",
            (key, value_bytes, self.cache_name),
        )

    def _clean_with_cursor(self, cursor: sqlite3.Cursor) -> bool:
        excess_threshold = max(1, int(self.limit * 0.10))
        excess_rows = self._count_rows(cursor) - self.limit

        if excess_rows >= excess_threshold:
            cursor.execute(
                f'DELETE FROM {SQLITE_CACHE_TABLE_NAME} WHERE rowid IN '
                f'(SELECT rowid FROM {SQLITE_CACHE_TABLE_NAME} '
                f'WHERE cache_name = ? ORDER BY created_at ASC, rowid ASC LIMIT ?)',
                (self.cache_name, excess_rows),
            )
            return True

        return False

    def clean(self) -> None:
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            if self._clean_with_cursor(connection.cursor()):
                connection.commit()

    @classmethod
    def clear(cls, cache_name: str = CACHE_DEFAULT_NAME) -> None:
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    f'DELETE FROM {SQLITE_CACHE_TABLE_NAME} WHERE cache_name = ?', (cache_name,)
                )
                connection.commit()
            except sqlite3.OperationalError as error:
                if not _is_missing_table_error(error):
                    raise

    @classmethod
    def clear_all(cls) -> None:
        with SqliteConnection(SQLITE_CACHE_DB_NAME) as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(f'DELETE FROM {SQLITE_CACHE_TABLE_NAME}')
                connection.commit()
            except sqlite3.OperationalError as error:
                if not _is_missing_table_error(error):
                    raise

    @classmethod
    def destroy_all(cls) -> None:
        SqliteConnection(SQLITE_CACHE_DB_NAME).delete_db_file()
