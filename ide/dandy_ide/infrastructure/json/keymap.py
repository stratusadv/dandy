from collections.abc import Mapping
import json
from pathlib import Path

from dandy_ide.domain.keymap import COMMANDS, SerializedChordValue, SerializedKeymap
from dandy_ide.infrastructure.atomic_io import atomic_write_text


def default_chords() -> SerializedKeymap:
    result: SerializedKeymap = {}
    for identifier, spec in COMMANDS.items():
        if not spec.default_chords:
            result[identifier] = ''
        elif len(spec.default_chords) == 1:
            result[identifier] = spec.default_chords[0]
        else:
            result[identifier] = list(spec.default_chords)
    return result


class JsonKeymapRepository:
    def __init__(self, defaults_path: str | Path, user_path: str | Path) -> None:
        self.defaults_path = Path(defaults_path)
        self.user_path = Path(user_path)

    def load(self) -> dict[str, SerializedChordValue | None]:
        command_chords = self._read(self.defaults_path)
        command_chords.update(self._read(self.user_path))
        return command_chords

    def save(self, command_chords: Mapping[str, SerializedChordValue | None]) -> None:
        atomic_write_text(
            self.user_path, json.dumps(dict(command_chords), indent=2) + '\n', backup=False
        )

    def _read(self, path: Path) -> dict[str, SerializedChordValue | None]:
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
