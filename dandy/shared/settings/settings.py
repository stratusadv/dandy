from __future__ import annotations

import importlib
import types
from typing import TYPE_CHECKING, Any

from dandy.shared.settings.load import check_default_llm_config, get_settings_module_name
from dandy.shared.settings.json_load import (
    get_settings_json_candidates,
    load_settings_from_json_file,
)
from dandy.shared.exceptions import DandyConfigurationError

if TYPE_CHECKING:
    from pathlib import Path


class DandySettings:
    def __init__(self) -> None:
        self._has_loaded_user_settings: bool = False
        from dandy.shared.settings import default_settings  # noqa: PLC0415

        self._settings_module_name: str | None = None
        # Dynamic seam: the user settings module or the SimpleNamespace built from JSON.
        self._user_settings: types.ModuleType | Any | None = None
        self._json_settings_path: Path | None = None

        self._default_settings: types.ModuleType = default_settings

        self.load_user_settings()

    def __getattr__(self, name: str) -> Any:
        # Dynamic seam: setting names and values are defined by the user's settings
        # module, so no fixed type exists for an arbitrary attribute read.
        if self._has_loaded_user_settings:
            if hasattr(self._user_settings, name):
                return getattr(self._user_settings, name)

            if hasattr(self._default_settings, name):
                return getattr(self._default_settings, name)

        else:
            message = (
                f'Failed to import settings module "{self._settings_module_name}", '
                'make sure it exists in your project or python path directory.'
            )
            raise DandyConfigurationError(message)

        message = (
            f'No attribute "{name}" found in settings, '
            f'check your "{self._settings_module_name}" file.'
        )
        raise DandyConfigurationError(message)

    def load_user_settings(self) -> None:
        self._settings_module_name = get_settings_module_name()

        module_settings = self._import_settings_module()

        if module_settings is None:
            self._user_settings = None
            self._json_settings_path = None

            if self._load_user_settings_from_json():
                self._has_loaded_user_settings = True
            return

        unusable_reason = check_default_llm_config(module_settings)

        if unusable_reason is not None:
            # A module that imports but cannot resolve a default LLM config
            # (e.g. MODEL read from an unset environment variable) is unusable,
            # so the dandy.json fallback gets a chance before the CLI scaffolds
            # a new .py on top of it.
            self._user_settings = None
            self._json_settings_path = None

            if self._load_user_settings_from_json():
                self._has_loaded_user_settings = True
            return

        self._user_settings = module_settings
        self._has_loaded_user_settings = True

        if self._default_settings.BASE_PATH is None and module_settings.BASE_PATH is None:
            message = f'You need a BASE_PATH in your "{self._settings_module_name}".'
            raise DandyConfigurationError(message)

    def _import_settings_module(self) -> types.ModuleType | None:
        try:
            if self._user_settings is not None and isinstance(
                self._user_settings, types.ModuleType
            ):
                return importlib.reload(self._user_settings)

            return importlib.import_module(self._settings_module_name)

        except ImportError:
            return None

    def _load_user_settings_from_json(self) -> bool:
        for json_file_path in get_settings_json_candidates():
            if json_file_path.is_file():
                self._user_settings = load_settings_from_json_file(json_file_path)
                self._json_settings_path = json_file_path
                return True

        return False

    def reload_from_os(self) -> None:
        self._default_settings = importlib.reload(self._default_settings)
        self.load_user_settings()


settings = DandySettings()
