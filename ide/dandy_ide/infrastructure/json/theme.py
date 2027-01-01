import json
from pathlib import Path
from typing import Any

from dandy_ide.domain.theme import (
    DEFAULT_MODE,
    Theme,
    build_theme,
    default_theme_state,
    resolve_mode,
)
from dandy_ide.infrastructure.atomic_io import atomic_write_text


class JsonThemeRepository:
    # Any: theme.json is hand-editable and predates this adapter, so its "mode"/"colors" keys are
    # read with .get() rather than promised by a type.
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load_theme(self) -> dict[str, Any]:
        if not self.path.exists():
            return default_theme_state()
        try:
            loaded = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default_theme_state()
        return loaded if isinstance(loaded, dict) else default_theme_state()

    def save_theme(self, theme_state: dict[str, Any]) -> None:
        atomic_write_text(self.path, json.dumps(theme_state, indent=2) + '\n', backup=False)

    def ensure_theme(self) -> dict[str, Any]:
        if not self.path.exists():
            self.save_theme(default_theme_state())
        return self.load_theme()

    def theme(self, mode: str | None = None, detected_mode: str = DEFAULT_MODE) -> Theme:
        theme_state = self.load_theme()
        return build_theme(resolve_mode(mode, detected_mode), theme_state.get('colors'))
