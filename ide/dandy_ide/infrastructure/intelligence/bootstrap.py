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
_EXTRA_ENV_PATHS: tuple[Path, ...] = (
    REPOSITORY_ROOT / ENVIRONMENT_FILENAME,
    WORKSPACE_ROOT / ENVIRONMENT_FILENAME,
)

_BOOTSTRAP_STATE = {'bootstrapped': False}


def refresh_dandy_settings(
    project_root: str | Path | None = None,
    *,
    agent_config_overrides: Mapping[str, str | None] | None = None,
) -> None:
    """Re-apply merged runtime settings to Dandy after project switch or config updates."""
    resolved_root = Path(project_root) if project_root is not None else None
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
