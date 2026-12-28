from __future__ import annotations

from collections import OrderedDict
import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from dandy.application.agent.exceptions import AgentExternalError, AgentUsageError
from dandy.application.agent.intel import AgentSession, SessionRecord
from dandy.shared.constants import (
    AGENT_WORKING_DIRECTORY,
    DANDY_LOCAL_DIRECTORY_NAME,
    SESSIONS_DIRECTORY_NAME,
)
from dandy.shared.files import read_from_file, remove_file, write_to_file

if TYPE_CHECKING:
    import os

_SESSION_NAME_SLUG_CHARACTER_LIMIT = 100
_SESSION_DATE_FORMAT = '%Y-%m-%d-%H-%M'
_SESSION_DATE_PREFIX_PATTERN = re.compile(
    r'^(?:\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-|\d{4}-\d{2}-\d{2}-(?!\d{2}-\d{2}$))(?=.+)'
)
_CREATED_AT_HEAD_READ_BYTES = 1024
_CREATED_AT_JSON_PATTERN = re.compile(r'"created_at"\s*:\s*"([^"]+)"')
# measured: a long-lived process accumulating sessions held a full deep copy of
# every snapshot (each one a whole conversation) for its lifetime; the cache only
# has to cover the sessions in play.
SESSION_RECORD_CACHE_LIMIT = 16
_StatSignature = tuple[int, int, int, int]


def _stat_signature(stat: os.stat_result) -> _StatSignature:
    return (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)


class SessionStore:
    """Reads, writes, and lists named agent sessions under a directory."""

    def __init__(self, sessions_path: Path) -> None:
        self.sessions_path: Path = sessions_path
        self._record_cache: OrderedDict[Path, tuple[_StatSignature, SessionRecord]] = OrderedDict()

    @classmethod
    def for_project(cls, project_base_path: Path) -> SessionStore:
        return cls(
            sessions_path=Path(
                project_base_path,
                DANDY_LOCAL_DIRECTORY_NAME,
                AGENT_WORKING_DIRECTORY,
                SESSIONS_DIRECTORY_NAME,
            )
        )

    def save(self, name: str, session: AgentSession) -> SessionRecord:
        """Write a session under its name, keeping the original created time."""
        self._validate_name(name)
        record_path = self._record_path(name)
        now = datetime.now(UTC)
        record = SessionRecord(
            name=name,
            created_at=self._existing_created_at(record_path, now),
            updated_at=now,
            session=session,
        )

        record_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=record_path.parent, prefix=f'.{record_path.name}.', suffix='.tmp', delete=False
        ) as handle:
            temporary_path = Path(handle.name)

        try:
            write_to_file(temporary_path, record.model_dump_json(indent=2))
            temporary_path.replace(record_path)
        finally:
            temporary_path.unlink(missing_ok=True)

        try:
            stat = record_path.stat()
            self._remember_record(record_path, _stat_signature(stat), record)
        except OSError:
            self._record_cache.pop(record_path, None)

        return record

    def load(self, name: str) -> AgentSession:
        """Load the session stored under this exact name."""
        self._validate_name(name)
        return self._load_record(name).session

    def delete(self, name: str) -> None:
        """Delete the session stored under this exact name."""
        self._validate_name(name)
        record_path = self._record_path(name)

        if not record_path.is_file():
            self._raise_unknown_session(name)

        remove_file(record_path)
        self._record_cache.pop(record_path, None)

    def latest(self) -> str | None:
        """The name of the most recently updated session, or None when empty."""
        records = self.list_sessions()

        if not records:
            return None

        return records[0].name

    def resolve_selection(self, selection: str) -> str | None:
        """Resolve a user-typed resume selection to a session name.

        An empty selection means 'latest' and returns None. A positive
        integer is a 1-based recency number (1 is the most recently updated
        session on the bottom row of `/s`, 2 is the second most recent, and
        so on). Any other value is used as an exact session name. An unknown
        row or name raises `AgentExternalError` listing what is available.
        """
        stripped = selection.strip()

        if not stripped:
            return None

        if stripped.isdigit():
            row_number = int(stripped)
            records = self.list_sessions()

            if 1 <= row_number <= len(records):
                return records[row_number - 1].name

            self._raise_unknown_selection(f'row {row_number}', records)

        return self._resolve_name(stripped)

    @staticmethod
    def display_name(name: str) -> str:
        """Format a stored session name as a title with any leading date stripped."""
        stripped = _SESSION_DATE_PREFIX_PATTERN.sub('', name)
        return stripped.replace('-', ' ').title()

    def _resolve_name(self, name: str) -> str:
        try:
            self._load_record(name)
        except AgentExternalError:
            records = self.list_sessions()
            normalized = self.display_name(name).casefold()

            for record in records:
                if self.display_name(record.name).casefold() == normalized:
                    return record.name

            self._raise_unknown_selection(f'session "{name}"', records)

        return name

    def _raise_unknown_selection(self, what: str, records: list[SessionRecord]) -> None:
        available_str = ', '.join(record.name for record in records) if records else '(none)'

        message = f'{what} does not match a saved session. Available sessions: {available_str}'
        raise AgentExternalError(message)

    def list_sessions(self) -> list[SessionRecord]:
        """Every readable session record, newest first."""
        if not self.sessions_path.is_dir():
            self._record_cache.clear()
            return []

        records: list[SessionRecord] = []
        seen_paths: set[Path] = set()

        for record_path in self.sessions_path.glob('*.json'):
            seen_paths.add(record_path)
            if record_path.is_symlink():
                continue
            try:
                file_stat = record_path.stat()
                if file_stat.st_size > 50 * 1024 * 1024:
                    continue
                signature = _stat_signature(file_stat)
                cached = self._cached_record(record_path, signature)
                if cached is not None:
                    records.append(cached.model_copy(deep=True))
                    continue

                record = SessionRecord.model_validate_json(read_from_file(record_path))
                self._remember_record(record_path, signature, record)
                records.append(record)
            except (OSError, UnicodeDecodeError, ValidationError):
                self._record_cache.pop(record_path, None)
                continue

        stale_paths = set(self._record_cache) - seen_paths
        for stale_path in stale_paths:
            self._record_cache.pop(stale_path, None)

        return sorted(records, key=lambda record: record.updated_at, reverse=True)

    def new_name(self, from_text: str) -> str:
        """A fresh non-colliding name derived from the first request text."""
        slug = self._slugify(from_text)
        base_name = f'{datetime.now(UTC).strftime(_SESSION_DATE_FORMAT)}-{slug or "session"}'
        candidate_name = base_name
        counter = 2

        while self._record_path(candidate_name).is_file():
            candidate_name = f'{base_name}-{counter}'
            counter += 1

        return candidate_name

    def _record_path(self, name: str) -> Path:
        return Path(self.sessions_path, f'{name}.json')

    def _load_record(self, name: str) -> SessionRecord:
        self._validate_name(name)
        record_path = self._record_path(name)

        if not record_path.is_file():
            self._raise_unknown_session(name)

        try:
            signature = _stat_signature(record_path.stat())
            cached = self._cached_record(record_path, signature)
            if cached is not None:
                return cached.model_copy(deep=True)

            record = SessionRecord.model_validate_json(read_from_file(record_path))
            self._remember_record(record_path, signature, record)
        except (OSError, UnicodeDecodeError, ValidationError):
            self._record_cache.pop(record_path, None)
            message = f'Session "{name}" could not be read from {record_path}.'
            raise AgentExternalError(message) from None
        else:
            return record

    def _cached_record(self, record_path: Path, signature: _StatSignature) -> SessionRecord | None:
        cached = self._record_cache.get(record_path)

        if cached is None or cached[0] != signature:
            return None

        self._record_cache.move_to_end(record_path)

        return cached[1]

    def _remember_record(
        self, record_path: Path, signature: _StatSignature, record: SessionRecord
    ) -> None:
        self._record_cache[record_path] = (signature, record.model_copy(deep=True))
        self._record_cache.move_to_end(record_path)

        while len(self._record_cache) > SESSION_RECORD_CACHE_LIMIT:
            self._record_cache.popitem(last=False)

    def _existing_created_at(self, record_path: Path, fallback: datetime) -> datetime:
        try:
            signature = _stat_signature(record_path.stat())
        except OSError:
            return fallback

        cached = self._record_cache.get(record_path)
        if cached is not None and cached[0] == signature:
            return cached[1].created_at

        try:
            with record_path.open('r', encoding='utf-8') as handle:
                head = handle.read(_CREATED_AT_HEAD_READ_BYTES)

            match = _CREATED_AT_JSON_PATTERN.search(head)
            if match is not None:
                return datetime.fromisoformat(match.group(1))

            data = json.loads(read_from_file(record_path))
            if isinstance(data, dict) and isinstance(data.get('created_at'), str):
                return datetime.fromisoformat(data['created_at'])
        except (OSError, ValueError, TypeError):
            return fallback

        return fallback

    def _raise_unknown_session(self, name: str) -> None:
        available_names = [record.name for record in self.list_sessions()]
        available_str = ', '.join(available_names) if available_names else '(none)'

        message = f'Session "{name}" not found. Available sessions: {available_str}'
        raise AgentExternalError(message)

    @staticmethod
    def _validate_name(name: str) -> None:
        if (
            not name
            or name in {'.', '..'}
            or '/' in name
            or '\\' in name
            or '\x00' in name
            or ':' in name
            or any(ord(ch) < 32 for ch in name)
        ):
            message = f'Invalid session name: "{name}"'
            raise AgentUsageError(message)

    @staticmethod
    def _slugify(text: str) -> str:
        slug = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')

        if len(slug) <= _SESSION_NAME_SLUG_CHARACTER_LIMIT:
            return slug

        clipped = slug[:_SESSION_NAME_SLUG_CHARACTER_LIMIT]

        if '-' in clipped and slug[_SESSION_NAME_SLUG_CHARACTER_LIMIT] != '-':
            clipped = clipped.rsplit('-', 1)[0]

        return clipped.rstrip('-')
