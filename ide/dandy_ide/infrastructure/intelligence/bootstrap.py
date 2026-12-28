from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from dandy.shared.env import load_dandy_env
from dandy.shared.settings import configure_settings
from dandy_ide.infrastructure.state_paths import migrate_legacy_ide_state
from dandy_ide.shared.dandy_settings import build_runtime_settings

if TYPE_CHECKING:
    from collections.abc import Mapping

PACKAGE_DIRECTORY = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = PACKAGE_DIRECTORY.parent
WORKSPACE_ROOT = REPOSITORY_ROOT.parent
ENVIRONMENT_FILENAME = 'development.env'


def _monorepo_extra_env_paths() -> tuple[Path, ...]:
    pyproject = WORKSPACE_ROOT / 'pyproject.toml'
    try:
        if pyproject.is_file() and '[tool.uv.workspace]' in pyproject.read_text(encoding='utf-8'):
            return (REPOSITORY_ROOT / ENVIRONMENT_FILENAME, WORKSPACE_ROOT / ENVIRONMENT_FILENAME)
    except OSError:
        pass
    return ()


_EXTRA_ENV_PATHS: tuple[Path, ...] = _monorepo_extra_env_paths()

_BOOTSTRAP_STATE: dict[str, object] = {'bootstrapped': False, 'project_root': None}


def refresh_dandy_settings(
    project_root: str | Path | None = None,
    *,
    agent_config_overrides: Mapping[str, str | None] | None = None,
) -> None:
    """Re-apply merged runtime settings to Dandy after project switch or config updates."""
    resolved_root = Path(project_root).resolve() if project_root is not None else None
    previous_root = _BOOTSTRAP_STATE.get('project_root')
    if resolved_root is not None and previous_root is not None and resolved_root != previous_root:
        from dandy.infrastructure.recorder.recorder import Recorder

        Recorder.clear_flight_events()
    if resolved_root is not None:
        _BOOTSTRAP_STATE['project_root'] = resolved_root
    configure_settings(
        build_runtime_settings(
            base_path=resolved_root,
            extra_env_paths=_EXTRA_ENV_PATHS,
            agent_config_overrides=agent_config_overrides,
        ),
        source_name='dandy-ide',
    )


def ensure_dandy_environment(project_root: str | Path | None = None) -> None:
    """Load unified Dandy .env files and inject runtime settings without mutating sys.path."""
    if _BOOTSTRAP_STATE['bootstrapped']:
        if project_root is not None:
            refresh_dandy_settings(project_root)
        return
    migrate_legacy_ide_state()
    load_dandy_env(project_root, extra_paths=_EXTRA_ENV_PATHS)
    refresh_dandy_settings(project_root)
    from dandy.infrastructure.recorder.flight import arm_flight_recording

    arm_flight_recording()
    _BOOTSTRAP_STATE['bootstrapped'] = True
