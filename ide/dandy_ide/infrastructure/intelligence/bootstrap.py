from pathlib import Path

from dandy.shared.env import load_dandy_env
from dandy.shared.settings import configure_settings
from dandy_ide.infrastructure.state_paths import migrate_legacy_ide_state
from dandy_ide.shared.dandy_settings import build_runtime_settings

PACKAGE_DIRECTORY = Path(__file__).resolve().parents[2]
REPOSITORY_ROOT = PACKAGE_DIRECTORY.parent
WORKSPACE_ROOT = REPOSITORY_ROOT.parent
ENVIRONMENT_FILENAME = 'development.env'

_BOOTSTRAP_STATE = {'bootstrapped': False}


def refresh_dandy_settings() -> None:
    """Re-apply runtime settings to Dandy after environment or LLM config updates."""
    configure_settings(build_runtime_settings(), source_name='dandy-ide')


def ensure_dandy_environment() -> None:
    """Load unified Dandy .env files and inject runtime settings without mutating sys.path."""
    if _BOOTSTRAP_STATE['bootstrapped']:
        return
    migrate_legacy_ide_state()
    load_dandy_env(
        extra_paths=(REPOSITORY_ROOT / ENVIRONMENT_FILENAME, WORKSPACE_ROOT / ENVIRONMENT_FILENAME)
    )
    refresh_dandy_settings()
    from dandy.infrastructure.recorder.flight import arm_flight_recording

    arm_flight_recording()
    _BOOTSTRAP_STATE['bootstrapped'] = True
