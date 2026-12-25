import json
from pathlib import Path

from dandy_ide.domain.keymap import COMMANDS
from dandy_ide.infrastructure.atomic_io import atomic_write_text


def default_chords() -> dict[str, str]:
    return {identifier: spec.default_chord for identifier, spec in COMMANDS.items()}


class JsonKeymapRepository:
    def __init__(self, defaults_path: str | Path, user_path: str | Path) -> None:
        self.defaults_path = Path(defaults_path)
        self.user_path = Path(user_path)

    def load(self) -> dict[str, str | None]:
        command_chords = self._read(self.defaults_path)
        command_chords.update(self._read(self.user_path))
        return command_chords

    def save(self, command_chords: dict[str, str | None]) -> None:
        atomic_write_text(self.user_path, json.dumps(command_chords, indent=2) + '\n', backup=False)

    def _read(self, path: Path) -> dict[str, str | None]:
        # verified-live: a hand-edited keymap.json truncated mid-write raised JSONDecodeError and an
        # unreadable one OSError, both before the first frame. Declared best-effort boundary: an
        # unreadable, truncated or non-object file is read as empty, leaving commands on defaults.
        if not path.exists():
            return {}
        try:
            content = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return content if isinstance(content, dict) else {}
