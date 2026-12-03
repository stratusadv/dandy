import json
from contextlib import suppress
from pathlib import Path

from dandy.shared.exceptions import FileExternalError, FileUsageError
from dandy.shared.files import read_from_file, write_to_file

INPUT_HISTORY_ENTRY_LIMIT = 500
INPUT_HISTORY_MAX_ENTRY_CHARS = 50_000
INPUT_HISTORY_FILE_NAME = 'input_history.json'


class InputHistory:
    """The recall list for the REPL input line.

    Submitted inputs are pushed; the up and down arrows walk the list. The
    draft the user was typing when they started walking is held so walking back
    down to the bottom restores it. Without storage the history lives for the
    life of the Tui instance (it survives ``/new`` but not a restart);
    `attach_storage` loads a saved list and keeps the file updated on every
    push, so the inputs survive a restart. Both the load and the save are
    best-effort: a missing or broken file never raises.
    """

    def __init__(self) -> None:
        self._entries: list[str] = []
        self._index: int | None = None
        self._draft: str | None = None
        self._storage_path: Path | None = None

    def attach_storage(self, storage_path: Path) -> None:
        """Load the saved entries from `storage_path` and persist future pushes there."""
        self._storage_path = storage_path
        self._entries = self._load()
        self.reset()

    def push(self, text: str) -> None:
        """Record a submitted input and reset the walk to the bottom."""
        stripped = text.strip()

        if not stripped:
            return

        if len(stripped) > INPUT_HISTORY_MAX_ENTRY_CHARS:
            stripped = stripped[:INPUT_HISTORY_MAX_ENTRY_CHARS]

        if self._entries and self._entries[-1] == stripped:
            self.reset()

            return

        self._entries.append(stripped)

        if len(self._entries) > INPUT_HISTORY_ENTRY_LIMIT:
            del self._entries[:-INPUT_HISTORY_ENTRY_LIMIT]

        self.reset()
        self._save()

    def reset(self) -> None:
        self._index = None
        self._draft = None

    @property
    def entries(self) -> list[str]:
        return list(self._entries)

    def previous(self, current: str) -> str | None:
        """Walk one entry older; None when there is nothing older to show."""
        if not self._entries:
            return None

        if self._index is None:
            self._draft = current
            self._index = len(self._entries) - 1
        elif self._index > 0:
            self._index -= 1
        else:
            return None

        return self._entries[self._index]

    def next(self) -> str | None:
        """Walk one entry newer; None when the walk is already at the bottom."""
        if self._index is None:
            return None

        self._index += 1

        if self._index >= len(self._entries):
            draft = self._draft if self._draft is not None else ''
            self.reset()

            return draft

        return self._entries[self._index]

    def _load(self) -> list[str]:
        if self._storage_path is None:
            return []

        try:
            loaded = json.loads(read_from_file(self._storage_path))
        except (OSError, ValueError, FileUsageError):
            return []

        if not isinstance(loaded, list):
            return []

        entries = [
            entry[:INPUT_HISTORY_MAX_ENTRY_CHARS]
            for entry in loaded
            if isinstance(entry, str) and entry.strip()
        ]

        return entries[-INPUT_HISTORY_ENTRY_LIMIT:]

    def _save(self) -> None:
        if self._storage_path is None:
            return

        temporary_path = self._storage_path.with_name(f'{self._storage_path.name}.tmp')

        try:
            write_to_file(temporary_path, json.dumps(self._entries, indent=2))
            temporary_path.replace(self._storage_path)
        except (OSError, FileExternalError):
            pass
        finally:
            with suppress(OSError):
                temporary_path.unlink(missing_ok=True)
