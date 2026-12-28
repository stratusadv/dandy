import contextlib
import json
from pathlib import Path

from dandy_ide.infrastructure.atomic_io import atomic_write_text

MAX_RECENT_PROJECTS = 12


def _normalized_path_keys(path: str) -> set[str]:
    expanded = Path(path).expanduser()
    keys = {path, str(expanded)}
    with contextlib.suppress(OSError):
        keys.add(str(expanded.resolve()))
    return keys


class JsonRecentProjectsRepository:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> tuple[str, ...]:
        if not self.path.exists():
            return ()
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return ()
        if not isinstance(raw, list):
            return ()
        seen: set[str] = set()
        items: list[str] = []
        for entry in raw:
            if not isinstance(entry, str) or not entry.strip():
                continue
            normalized = str(Path(entry).expanduser())
            if normalized in seen:
                continue
            seen.add(normalized)
            items.append(normalized)
            if len(items) >= MAX_RECENT_PROJECTS:
                break
        return tuple(items)

    def record(self, path: str) -> tuple[str, ...]:
        cleaned = str(Path(path).expanduser().resolve())
        existing = [item for item in self.load() if item != cleaned]
        updated = tuple([cleaned, *existing][:MAX_RECENT_PROJECTS])
        with contextlib.suppress(OSError):
            atomic_write_text(self.path, json.dumps(list(updated), indent=2), backup=False)
        return updated

    def remove(self, path: str) -> tuple[str, ...]:
        existing = self.load()
        target_keys = _normalized_path_keys(path)
        updated = tuple(
            item for item in existing if _normalized_path_keys(item).isdisjoint(target_keys)
        )
        if updated != existing:
            with contextlib.suppress(OSError):
                atomic_write_text(self.path, json.dumps(list(updated), indent=2), backup=False)
        return updated
