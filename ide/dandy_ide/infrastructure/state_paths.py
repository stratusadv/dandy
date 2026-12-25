import os
from pathlib import Path
import shutil

from dandy.shared.paths import DandyPaths

STATE_DIRECTORY_NAME = '.dandy'
PROJECT_IDE_SUBDIRECTORY = 'ide'
LEGACY_STATE_DIRECTORY_NAME = '.dandy-ide'
LEGACY_USER_CONFIG_DIRECTORY_NAME = 'dandy-ide'
USER_CONFIG_DIRECTORY_NAME = 'dandy'
USER_ENV_FILENAME = '.env'
RECENT_PROJECTS_FILENAME = 'recent_projects.json'
LAST_PROJECT_FILENAME = 'last_project'
SETTINGS_SCHEMA_FILENAME = 'settings.schema.json'
KEYMAP_DEFAULTS_FILENAME = 'keymap.defaults.json'
THEME_FILENAME = 'theme.json'
SETTINGS_VALUES_FILENAME = 'settings.json'
WORKSPACE_FILENAME = 'workspace.json'
WORKSPACE_DB_FILENAME = 'workspace.db'
KEYMAP_FILENAME = 'keymap.json'
ICONS_DIRECTORY_NAME = 'icons'

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
BUNDLED_DEFAULTS_DIRECTORY = _PACKAGE_ROOT / 'assets' / 'defaults'


def resolved_base(base_directory: str | Path | None = None) -> Path:
    return Path.cwd() if base_directory is None else Path(base_directory)


def state_directory(base_directory: str | Path | None = None) -> Path:
    """Project-local IDE state directory (``<project>/.dandy/ide``)."""
    return DandyPaths(base_directory).project_ide_dir


def user_config_directory() -> Path:
    """User-global Dandy config directory (``~/.config/dandy``)."""
    return DandyPaths.user_config_dir()


def user_ide_directory() -> Path:
    """User-global IDE config directory (``~/.config/dandy/ide``)."""
    return DandyPaths.user_ide_dir()


def user_cache_directory() -> Path:
    """Ephemeral Dandy cache directory (``~/.cache/dandy``)."""
    return DandyPaths.user_cache_dir()


def user_env_path() -> Path:
    """Shared user-global LLM ``.env`` file (``~/.config/dandy/.env``)."""
    return DandyPaths.user_env_file()


def recent_projects_path() -> Path:
    return user_ide_directory() / RECENT_PROJECTS_FILENAME


def last_project_path() -> Path:
    return user_ide_directory() / LAST_PROJECT_FILENAME


def bundled_settings_schema_path() -> Path:
    return BUNDLED_DEFAULTS_DIRECTORY / SETTINGS_SCHEMA_FILENAME


def bundled_keymap_defaults_path() -> Path:
    return BUNDLED_DEFAULTS_DIRECTORY / KEYMAP_DEFAULTS_FILENAME


def _shipped_file(filename: str, base_directory: str | Path | None = None) -> Path:
    if base_directory is not None:
        return Path(base_directory) / filename
    candidate = Path.cwd() / filename
    if candidate.exists():
        return candidate
    return BUNDLED_DEFAULTS_DIRECTORY / filename


def settings_schema_path(base_directory: str | Path | None = None) -> Path:
    return _shipped_file(SETTINGS_SCHEMA_FILENAME, base_directory)


def keymap_defaults_path(base_directory: str | Path | None = None) -> Path:
    return _shipped_file(KEYMAP_DEFAULTS_FILENAME, base_directory)


def _user_or_project_ide_dir(base_directory: str | Path | None = None) -> Path:
    if base_directory is None:
        return user_ide_directory()
    return state_directory(base_directory)


def theme_path(base_directory: str | Path | None = None) -> Path:
    return _user_or_project_ide_dir(base_directory) / THEME_FILENAME


def settings_values_path(base_directory: str | Path | None = None) -> Path:
    return _user_or_project_ide_dir(base_directory) / SETTINGS_VALUES_FILENAME


def workspace_state_path(base_directory: str | Path | None = None) -> Path:
    return state_directory(base_directory) / WORKSPACE_FILENAME


def workspace_db_path(base_directory: str | Path | None = None) -> Path:
    """Per-project SQLite WAL workspace store (``<project>/.dandy/ide/workspace.db``)."""
    return state_directory(base_directory) / WORKSPACE_DB_FILENAME


def keymap_path(base_directory: str | Path | None = None) -> Path:
    return _user_or_project_ide_dir(base_directory) / KEYMAP_FILENAME


def icons_directory(base_directory: str | Path | None = None) -> Path:
    return _user_or_project_ide_dir(base_directory) / ICONS_DIRECTORY_NAME


def legacy_state_directory(base_directory: str | Path | None = None) -> Path:
    """Legacy pre-v3.0.0 project IDE state directory (``<project>/.dandy-ide``)."""
    return resolved_base(base_directory) / LEGACY_STATE_DIRECTORY_NAME


def legacy_user_config_directory() -> Path:
    """Legacy pre-v3.0.0 user config directory (``~/.config/dandy-ide``)."""
    if os.name == 'nt':
        appdata = os.getenv('APPDATA')
        if appdata:
            return Path(appdata) / LEGACY_USER_CONFIG_DIRECTORY_NAME
    xdg_config = os.getenv('XDG_CONFIG_HOME')
    if xdg_config:
        return Path(xdg_config) / LEGACY_USER_CONFIG_DIRECTORY_NAME
    return Path.home() / '.config' / LEGACY_USER_CONFIG_DIRECTORY_NAME


def _copy_if_missing(source: Path, destination: Path, *, mode: int | None = None) -> bool:
    if not source.is_file() or destination.exists():
        return False
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if mode is not None and os.name == 'posix':
            destination.chmod(mode)
    except OSError:
        return False
    else:
        return True


def migrate_legacy_ide_state(project_root: str | Path | None = None) -> list[Path]:
    """Non-destructively migrate legacy ``.dandy-ide/`` and ``~/.config/dandy-ide/`` files.

    Copies legacy files into the unified ``.dandy/ide/`` and ``~/.config/dandy/``
    locations only when the destination does not already exist, so existing v3
    files are never overwritten. Returns the list of newly created destinations.
    """
    migrated: list[Path] = []

    legacy_user_dir = legacy_user_config_directory()
    if legacy_user_dir.is_dir():
        if _copy_if_missing(legacy_user_dir / USER_ENV_FILENAME, user_env_path(), mode=0o600):
            migrated.append(user_env_path())
        if _copy_if_missing(legacy_user_dir / RECENT_PROJECTS_FILENAME, recent_projects_path()):
            migrated.append(recent_projects_path())

    if project_root is not None:
        legacy_project_dir = legacy_state_directory(project_root)
        if legacy_project_dir.is_dir():
            target_workspace = workspace_state_path(project_root)
            if _copy_if_missing(legacy_project_dir / WORKSPACE_FILENAME, target_workspace):
                migrated.append(target_workspace)

            for filename, target in (
                (SETTINGS_VALUES_FILENAME, settings_values_path()),
                (THEME_FILENAME, theme_path()),
                (KEYMAP_FILENAME, keymap_path()),
            ):
                if _copy_if_missing(legacy_project_dir / filename, target):
                    migrated.append(target)

            legacy_icons = legacy_project_dir / ICONS_DIRECTORY_NAME
            target_icons = icons_directory()
            if legacy_icons.is_dir() and not target_icons.exists():
                try:
                    target_icons.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(legacy_icons, target_icons)
                    migrated.append(target_icons)
                except OSError:
                    pass

    return migrated
