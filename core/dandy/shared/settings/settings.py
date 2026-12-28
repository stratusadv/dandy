from __future__ import annotations

import importlib
import types
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dandy.shared.settings.load import check_default_llm_config, get_settings_module_name
from dandy.shared.settings.json_load import load_merged_json_settings
from dandy.shared.exceptions import DandyConfigurationError


class DandySettings:
    def __init__(self, *, lazy: bool = False) -> None:
        self._has_loaded_user_settings: bool = False
        self._initialized: bool = False
        from dandy.shared.settings import default_settings  # noqa: PLC0415

        self._settings_module_name: str | None = None
        # Dynamic seam: the user settings module or the SimpleNamespace built from JSON/runtime.
        self._user_settings: types.ModuleType | Any | None = None
        self._json_settings_path: Path | None = None
        self._runtime_configured: bool = False

        self._default_settings: types.ModuleType = default_settings

        if not lazy:
            self.load_user_settings()

    def _ensure_loaded(self) -> None:
        if not self._initialized and not self._runtime_configured:
            self.load_user_settings()

    def configure(
        self, config: Mapping[str, Any] | object, *, source_name: str = '<runtime>'
    ) -> None:
        """Explicitly inject runtime settings without mutating ``sys.path``.

        Avoids ``dandy_settings.py`` discovery by accepting either a mapping of
        uppercase setting names (e.g. ``LLM_CONFIGS``, ``BASE_PATH``,
        ``CACHE_SQLITE_DATABASE_PATH``) or an object/module with setting attributes.
        """
        if isinstance(config, Mapping):
            values = dict(config)
            values.setdefault('BASE_PATH', Path.cwd())
            namespace: Any = types.SimpleNamespace(**values)
        else:
            namespace = config

        if (
            self._default_settings.BASE_PATH is None
            and getattr(namespace, 'BASE_PATH', None) is None
        ):
            message = f'You need a BASE_PATH in your "{source_name}".'
            raise DandyConfigurationError(message)

        self._settings_module_name = source_name
        self._user_settings = namespace
        self._json_settings_path = None
        self._runtime_configured = True
        self._has_loaded_user_settings = True
        self._initialized = True

    def clear_runtime_config(self) -> None:
        """Clear explicit runtime settings and re-load from module / ``dandy.json``."""
        self._runtime_configured = False
        self._user_settings = None
        self._json_settings_path = None
        self._has_loaded_user_settings = False
        self._initialized = False
        self.load_user_settings()

    def __getattr__(self, name: str) -> Any:
        # Dynamic seam: setting names and values are defined by the user's settings
        # module, so no fixed type exists for an arbitrary attribute read.
        if not name.startswith('_'):
            self._ensure_loaded()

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
        self._initialized = True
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
            # so the dandy.json fallback gets a chance to supply settings.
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
        merged, loaded_paths = load_merged_json_settings(strict=True)
        if not loaded_paths:
            return False
        merged.setdefault('BASE_PATH', Path.cwd())
        self._user_settings = types.SimpleNamespace(**merged)
        self._json_settings_path = loaded_paths[-1]
        return True

    def reload_from_os(self) -> None:
        self._default_settings = importlib.reload(self._default_settings)
        if not self._runtime_configured:
            self.load_user_settings()


settings = DandySettings(lazy=True)


def configure_settings(
    config: Mapping[str, Any] | object, *, source_name: str = '<runtime>'
) -> None:
    """Configure Dandy's global settings singleton from an explicit runtime object or dict."""
    settings.configure(config, source_name=source_name)
