import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dandy.shared.constants import (
    DANDY_HOME_CONFIG_DIRECTORY_NAME,
    DANDY_JSON_FILE_NAME,
    DANDY_LOCAL_DIRECTORY_NAME,
    DEFAULT_SETTINGS_MODULE,
)
from dandy.shared.exceptions import DandyConfigurationError


def get_settings_module_name() -> str:
    return os.getenv('DANDY_SETTINGS_MODULE', DEFAULT_SETTINGS_MODULE)


def get_cli_llm_config(task: str) -> str:
    """Return the LLM config name for a CLI task, falling back to 'DEFAULT'."""
    from dandy.shared.settings.settings import settings  # noqa: PLC0415

    cli_config = getattr(settings, 'CLI_CONFIG', None)

    if isinstance(cli_config, dict):
        config_name = cli_config.get(task)

        if isinstance(config_name, str) and config_name:
            return config_name

    return 'DEFAULT'


def has_cli_llm_config(task: str) -> bool:
    """Return whether a CLI task maps to an LLM config with a model assigned."""
    from dandy.shared.settings.settings import settings  # noqa: PLC0415

    cli_config = getattr(settings, 'CLI_CONFIG', None)

    if not isinstance(cli_config, dict):
        return False

    config_name = cli_config.get(task)

    if not isinstance(config_name, str) or not config_name:
        return False

    llm_configs = getattr(settings, 'LLM_CONFIGS', None)

    if not isinstance(llm_configs, dict):
        return False

    entry = llm_configs.get(config_name)

    if not isinstance(entry, dict):
        return False

    model = entry.get('MODEL')

    return isinstance(model, str) and bool(model.strip())


_REQUIRED_DEFAULT_CONFIG_KEYS = ('HOST', 'PORT', 'API_KEY', 'MODEL')


def check_default_llm_config(settings_namespace: Any) -> str | None:
    """A reason the loaded settings namespace lacks a usable default LLM config.

    Dynamic seam: the namespace is a user-written module or a SimpleNamespace
    built from JSON, so its attributes are whatever the user defined.

    Returns ``None`` when ``LLM_CONFIGS`` holds a ``DEFAULT`` entry with
    non-empty ``HOST``, ``PORT``, ``API_KEY``, and ``MODEL`` values, otherwise
    a short description of what is missing. A module that imports cleanly but
    cannot resolve those (e.g. it reads ``MODEL`` from an unset environment
    variable) is unusable, so the ``dandy.json`` fallback should take over
    instead of failing at first use.
    """
    llm_configs = getattr(settings_namespace, 'LLM_CONFIGS', None)

    if not isinstance(llm_configs, dict):
        return 'no "LLM_CONFIGS"'

    default_config = llm_configs.get('DEFAULT')

    if not isinstance(default_config, dict):
        return 'no "DEFAULT" entry in "LLM_CONFIGS"'

    missing_keys = [
        key
        for key in _REQUIRED_DEFAULT_CONFIG_KEYS
        if default_config.get(key) is None or default_config.get(key) == ''
    ]

    if missing_keys:
        missing_list = ', '.join(f'"{key}"' for key in missing_keys)
        return f'{missing_list} missing or empty in "LLM_CONFIGS.DEFAULT"'

    return None


def get_settings_json_candidates(dandy_directory: str = DANDY_LOCAL_DIRECTORY_NAME) -> list[Path]:
    home_directory_path = Path('~').expanduser()
    return [
        Path.cwd() / dandy_directory / DANDY_JSON_FILE_NAME,
        home_directory_path / '.config' / DANDY_HOME_CONFIG_DIRECTORY_NAME / DANDY_JSON_FILE_NAME,
    ]


def find_settings_json_file(dandy_directory: str = DANDY_LOCAL_DIRECTORY_NAME) -> Path | None:
    for json_file_path in get_settings_json_candidates(dandy_directory):
        if json_file_path.is_file():
            return json_file_path

    return None


_PATH_SETTINGS_KEYS = ('BASE_PATH', 'CACHE_SQLITE_DATABASE_PATH')


def load_settings_from_json_file(json_file_path: Path) -> SimpleNamespace:
    try:
        with open(json_file_path, encoding='utf-8') as json_file:
            json_data = json.load(json_file)
    except (OSError, json.JSONDecodeError) as error:
        message = f'Failed to load settings from "{json_file_path}".'
        raise DandyConfigurationError(message) from error

    if not isinstance(json_data, dict):
        message = (
            f'The settings file "{json_file_path}" must contain a JSON object of '
            'settings attributes.'
        )
        raise DandyConfigurationError(message)

    normalized_data = _normalize_json_settings_keys(json_data)
    normalized_data.setdefault('BASE_PATH', Path.cwd())

    return SimpleNamespace(**normalized_data)


def _normalize_json_settings_keys(json_data: dict) -> dict:
    normalized = {}

    for key, value in json_data.items():
        normalized_key = key.upper()

        if normalized_key in _PATH_SETTINGS_KEYS and isinstance(value, (str, os.PathLike)):
            value = Path(value).expanduser().absolute()

        elif normalized_key == 'LLM_CONFIGS' and isinstance(value, dict):
            value = {
                config_key.upper(): _normalize_llm_config_settings(config)
                for config_key, config in value.items()
            }

        elif normalized_key == 'CLI_CONFIG' and isinstance(value, dict):
            value = {
                task_key.upper(): task_value.upper() if isinstance(task_value, str) else task_value
                for task_key, task_value in value.items()
            }

        normalized[normalized_key] = value

    return normalized


def _normalize_llm_config_settings(config: Any) -> Any:
    # Dynamic seam: one raw LLM_CONFIGS entry as the user or the JSON file wrote it.
    if not isinstance(config, dict):
        return config

    return {key.upper(): sub_value for key, sub_value in config.items()}
