import importlib
import shutil
import sys
import time
from pathlib import Path

from dandy.shared.constants import (
    ARTIFACT_MAX_AGE_DAYS,
    ATTACHMENTS_DIRECTORY_NAME,
    BROWSER_DIRECTORY_NAME,
    BROWSER_SCREENSHOTS_DIRECTORY_NAME,
    DANDY_LOCAL_DIRECTORY_NAME,
    FLIGHT_DUMP_FILE_LIMIT,
    LOGS_DIRECTORY_NAME,
)


def check_or_create_settings(cwd_path: Path, system_exit_on_import_error: bool = True) -> None:
    from dandy.shared.settings.load import (  # noqa: PLC0415
        check_default_llm_config,
        find_settings_json_file,
        get_settings_module_name,
    )

    settings_module_name = get_settings_module_name()

    try:
        settings_module = importlib.import_module(settings_module_name)
    except ImportError:
        settings_module = None

    if settings_module is None or check_default_llm_config(settings_module) is not None:
        json_settings_path = find_settings_json_file()

        if json_settings_path is not None:
            print(f'Loaded settings from "{json_settings_path}".')
            return

        print(f'Could not find "{settings_module_name}" in your project.')

        settings_module_parts = settings_module_name.split('.')
        new_settings_module_file = f'{settings_module_parts[-1]}.py'
        new_settings_module_path = Path(cwd_path, *settings_module_parts[:-1])
        new_settings_module_file_path = Path(new_settings_module_path, new_settings_module_file)

        print(f'Creating "{new_settings_module_file_path}" from the default settings.')

        with open(
            Path(__file__).parent.parent.parent / 'shared' / 'settings' / 'default_settings.py', 'r'
        ) as default_settings:
            new_settings_module_path.mkdir(parents=True, exist_ok=True)

            with open(new_settings_module_file_path, 'w') as user_settings:
                user_settings.write(default_settings.read())

        print(
            f'You need to add "DANDY_SETTINGS_MODULE={settings_module_name}" '
            'to your environment variables.'
        )
        print(
            'Setup of "BASE_PATH" and "LLM_CONFIGS" are required in your '
            'new settings before proceeding.'
        )

        if system_exit_on_import_error:
            sys.exit(0)


def ensure_dandy_gitignore(project_base_path: Path) -> None:
    """Ensure a git project's .gitignore ignores dandy's local state directory.

    The .dandy directory holds per-project state (saved agent sessions,
    recordings, local settings) that should never be tracked, so a missing
    .dandy/ entry is appended to the project's .gitignore. Non-git
    directories are left untouched.
    """
    git_dir_path = Path(project_base_path, '.git')

    if not git_dir_path.is_dir() and not git_dir_path.is_file():
        return

    pattern = f'{DANDY_LOCAL_DIRECTORY_NAME}/'
    gitignore_path = Path(project_base_path, '.gitignore')
    existing_text = gitignore_path.read_text() if gitignore_path.is_file() else ''
    existing_lines = {line.strip() for line in existing_text.splitlines()}
    ignored_patterns = {
        pattern,
        f'/{DANDY_LOCAL_DIRECTORY_NAME}/',
        f'{DANDY_LOCAL_DIRECTORY_NAME}/*',
        f'/{DANDY_LOCAL_DIRECTORY_NAME}/*',
        DANDY_LOCAL_DIRECTORY_NAME,
        f'/{DANDY_LOCAL_DIRECTORY_NAME}',
    }

    if existing_lines & ignored_patterns:
        return

    with open(gitignore_path, 'a') as gitignore_file:
        if existing_text and not existing_text.endswith('\n'):
            gitignore_file.write('\n')

        gitignore_file.write(f'{pattern}\n')


def _max_age_seconds(days: float) -> float:
    return days * 24 * 60 * 60


def _is_older_than(path: Path, cutoff: float) -> bool:
    try:
        return path.stat().st_mtime < cutoff
    except OSError:
        return False


def _prune_files(directory: Path, cutoff: float, pattern: str = '*') -> int:
    if not directory.is_dir():
        return 0

    removed = 0

    for candidate in directory.glob(pattern):
        try:
            if candidate.is_file() and _is_older_than(candidate, cutoff):
                candidate.unlink()
                removed += 1
        except OSError:
            continue

    return removed


def _prune_directories(directory: Path, cutoff: float, pattern: str) -> int:
    if not directory.is_dir():
        return 0

    removed = 0

    for candidate in directory.glob(pattern):
        try:
            if candidate.is_dir() and _is_older_than(candidate, cutoff):
                shutil.rmtree(candidate, ignore_errors=True)
                removed += 1
        except OSError:
            continue

    return removed


def _prune_flight_dumps(logs_directory: Path) -> int:
    if not logs_directory.is_dir():
        return 0

    dumps = sorted(
        (path for path in logs_directory.glob('flight-*.json') if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    removed = 0

    for stale_dump in dumps[FLIGHT_DUMP_FILE_LIMIT:]:
        try:
            stale_dump.unlink()
            removed += 1
        except OSError:
            continue

    return removed


def prune_dandy_artifacts(project_base_path: Path) -> dict[str, int]:
    """Drop the project's stale Dandy artifacts, best effort, never raising.

    Attachments, browser profiles, screenshots, and flight dumps accumulate on
    every turn and every failure, so a project driven for weeks would otherwise
    keep every one of them forever. Anything newer than the age limit stays.
    Returns per-kind counts of what was removed, for tests and debugging.
    """
    cutoff = time.time() - _max_age_seconds(ARTIFACT_MAX_AGE_DAYS)
    dandy_directory = Path(project_base_path, DANDY_LOCAL_DIRECTORY_NAME)
    browser_directory = Path(dandy_directory, BROWSER_DIRECTORY_NAME)
    removed: dict[str, int] = {}

    sweeps = {
        'attachments': lambda: _prune_files(
            Path(dandy_directory, ATTACHMENTS_DIRECTORY_NAME), cutoff
        ),
        'browser_profiles': lambda: _prune_directories(browser_directory, cutoff, 'profile-*'),
        'screenshots': lambda: _prune_files(
            Path(browser_directory, BROWSER_SCREENSHOTS_DIRECTORY_NAME), cutoff
        ),
        'flight_dumps': lambda: _prune_flight_dumps(Path(dandy_directory, LOGS_DIRECTORY_NAME)),
    }

    for kind, sweep in sweeps.items():
        try:
            removed[kind] = sweep()
        except Exception:
            # Declared best-effort path: every sweep target is optional, so one
            # unwritable directory contributes 0 instead of failing startup.
            removed[kind] = 0

    return removed
