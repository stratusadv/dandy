"""Unified filesystem paths shared across Dandy core and IDE.

Three scopes keep project data, user-global configuration, and ephemeral cache
cleanly separated:

- **Project-local** (``<project>/.dandy/``): project-scoped env/settings,
  skills, sessions, attachments, browser state, logs, and IDE workspace state.
- **User-global** (``~/.config/dandy/`` or ``%APPDATA%/dandy/``): shared LLM
  credentials (``.env``), ``dandy.json``, global ``skills/``, and user-level
  IDE configuration under ``ide/``.
- **Ephemeral cache** (``~/.cache/dandy/`` or ``%LOCALAPPDATA%/dandy/``):
  SQLite LLM cache (``cache/``), IDE log/lock files, and verification
  snapshots (``snapshots/``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dandy.shared.constants import (
    AGENT_WORKING_DIRECTORY,
    ATTACHMENTS_DIRECTORY_NAME,
    BROWSER_DIRECTORY_NAME,
    DANDY_HOME_CONFIG_DIRECTORY_NAME,
    DANDY_JSON_FILE_NAME,
    DANDY_LOCAL_DIRECTORY_NAME,
    LOGS_DIRECTORY_NAME,
    SESSIONS_DIRECTORY_NAME,
    SKILLS_DIRECTORY_NAME,
)

ENV_FILE_NAME = '.env'
IDE_DIRECTORY_NAME = 'ide'
CACHE_DIRECTORY_NAME = 'cache'
SNAPSHOTS_DIRECTORY_NAME = 'snapshots'


class DandyPaths:
    """Resolve unified project-local, user-global, and cache paths for Dandy."""

    def __init__(self, project_root: Path | str | None = None) -> None:
        self._project_root = Path.cwd() if project_root is None else Path(project_root)

    @property
    def project_root(self) -> Path:
        return self._project_root

    @property
    def project_dir(self) -> Path:
        return self._project_root / DANDY_LOCAL_DIRECTORY_NAME

    @property
    def project_env_file(self) -> Path:
        return self.project_dir / ENV_FILE_NAME

    @property
    def project_json_file(self) -> Path:
        return self.project_dir / DANDY_JSON_FILE_NAME

    @property
    def project_skills_dir(self) -> Path:
        return self.project_dir / SKILLS_DIRECTORY_NAME

    @property
    def sessions_dir(self) -> Path:
        return self.project_dir / AGENT_WORKING_DIRECTORY / SESSIONS_DIRECTORY_NAME

    @property
    def attachments_dir(self) -> Path:
        return self.project_dir / ATTACHMENTS_DIRECTORY_NAME

    @property
    def browser_dir(self) -> Path:
        return self.project_dir / BROWSER_DIRECTORY_NAME

    @property
    def logs_dir(self) -> Path:
        return self.project_dir / LOGS_DIRECTORY_NAME

    @property
    def project_ide_dir(self) -> Path:
        return self.project_dir / IDE_DIRECTORY_NAME

    @staticmethod
    def user_config_dir() -> Path:
        """Cross-platform user-global Dandy config directory (``~/.config/dandy``)."""
        if os.name == 'nt':
            appdata = os.getenv('APPDATA')
            if appdata:
                return Path(appdata) / DANDY_HOME_CONFIG_DIRECTORY_NAME

        xdg_config = os.getenv('XDG_CONFIG_HOME')
        if xdg_config:
            return Path(xdg_config) / DANDY_HOME_CONFIG_DIRECTORY_NAME

        return Path.home() / '.config' / DANDY_HOME_CONFIG_DIRECTORY_NAME

    @classmethod
    def user_env_file(cls) -> Path:
        return cls.user_config_dir() / ENV_FILE_NAME

    @classmethod
    def user_json_file(cls) -> Path:
        return cls.user_config_dir() / DANDY_JSON_FILE_NAME

    @classmethod
    def user_skills_dir(cls) -> Path:
        return cls.user_config_dir() / SKILLS_DIRECTORY_NAME

    @classmethod
    def user_ide_dir(cls) -> Path:
        return cls.user_config_dir() / IDE_DIRECTORY_NAME

    @staticmethod
    def user_cache_dir() -> Path:
        """Cross-platform ephemeral cache directory (``~/.cache/dandy``)."""
        if os.name == 'nt':
            local_appdata = os.getenv('LOCALAPPDATA') or os.getenv('TEMP')
            if local_appdata:
                return Path(local_appdata) / DANDY_HOME_CONFIG_DIRECTORY_NAME

        xdg_cache = os.getenv('XDG_CACHE_HOME')
        if xdg_cache:
            return Path(xdg_cache) / DANDY_HOME_CONFIG_DIRECTORY_NAME

        if sys.platform == 'darwin':
            return Path.home() / 'Library' / 'Caches' / DANDY_HOME_CONFIG_DIRECTORY_NAME

        return Path.home() / '.cache' / DANDY_HOME_CONFIG_DIRECTORY_NAME

    @classmethod
    def llm_cache_dir(cls) -> Path:
        return cls.user_cache_dir() / CACHE_DIRECTORY_NAME

    @classmethod
    def snapshots_dir(cls) -> Path:
        return cls.user_cache_dir() / SNAPSHOTS_DIRECTORY_NAME
