import json
from pathlib import Path
from typing import Any

from dandy_ide.infrastructure.atomic_io import atomic_write_text, load_json_object_with_recovery


class JsonSettingsRepository:
    # Any: the two files are the user's own (a shipped schema plus hand-edited values), so a leaf
    # holds whatever the JSON on disk declares rather than anything this repo can promise.
    def __init__(self, schema_path: str | Path, values_path: str | Path) -> None:
        self.schema_path = Path(schema_path)
        self.values_path = Path(values_path)
        self.last_recovery_notice: str | None = None

    def load_schema(self) -> dict[str, Any]:
        if not self.schema_path.exists():
            return {}
        return json.loads(self.schema_path.read_text(encoding='utf-8')).get('properties', {})

    def load_values(self) -> dict[str, Any]:
        data, notice = load_json_object_with_recovery(self.values_path)
        if notice is not None:
            self.last_recovery_notice = notice
        return data

    def consume_recovery_notice(self) -> str | None:
        notice = self.last_recovery_notice
        self.last_recovery_notice = None
        return notice

    def save_values(self, values: dict[str, Any]) -> None:
        atomic_write_text(
            self.values_path, json.dumps(values, indent=2) + '\n', backup=True, fsync=True
        )
