import contextlib
import os
import sqlite3
from pathlib import Path
from types import TracebackType

from dandy.shared.settings import settings

_SQLITE_BUSY_TIMEOUT_SECONDS = 30.0


class SqliteConnection:
    def __init__(self, db_name: str) -> None:
        self.db_path: Path = Path(settings.CACHE_SQLITE_DATABASE_PATH, db_name)
        self.connection: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                self.db_path.parent.chmod(0o700)
        connection = sqlite3.connect(self.db_path, timeout=_SQLITE_BUSY_TIMEOUT_SECONDS)
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                self.db_path.chmod(0o600)
        try:
            connection.execute('PRAGMA trusted_schema=OFF')
            connection.execute('PRAGMA journal_mode=WAL')
        except sqlite3.Error:
            connection.close()
            raise
        self.connection = connection
        return self.connection

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self.connection:
            self.connection.close()
            self.connection = None

    def delete_db_file(self) -> None:
        self.db_path.unlink(missing_ok=True)
        for suffix in ('-wal', '-shm'):
            Path(f'{self.db_path}{suffix}').unlink(missing_ok=True)
