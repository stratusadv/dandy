"""The ``dandy.json`` fallback loader and its key normalizers.

When no usable Python settings module exists, settings come from a JSON file
(``<project>/.dandy/dandy.json`` or ``~/.config/dandy/dandy.json``). This
module turns that file into the same ``SimpleNamespace`` shape a settings
module provides: top-level keys and config keys are upper-cased (``OPTIONS``
sub-keys stay lowercase — they are ``LlmOptions`` field names), ``CLI_CONFIG``
values are upper-cased because they reference ``LLM_CONFIGS`` names, path
settings become absolute ``Path`` objects, and ``MCP_SERVERS`` keeps the exact
shape the file wrote.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dandy.shared.constants import (
    DANDY_HOME_CONFIG_DIRECTORY_NAME,
    DANDY_JSON_FILE_NAME,
    DANDY_LOCAL_DIRECTORY_NAME,
)
from dandy.shared.exceptions import DandyConfigurationError

_PATH_SETTINGS_KEYS = ('BASE_PATH', 'CACHE_SQLITE_DATABASE_PATH')

# MCP_SERVERS is the entry shape every MCP client writes (command/args/url/
# headers), so neither the server names nor the entry keys are upper-cased the
# way the LLM config keys are; the ecosystem spells the key `mcpServers`.
_CASE_PRESERVING_SETTINGS_KEYS = ('MCP_SERVERS',)

_SETTINGS_KEY_ALIASES = {'MCPSERVERS': 'MCP_SERVERS'}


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
        normalized_key = _SETTINGS_KEY_ALIASES.get(normalized_key, normalized_key)

        if normalized_key in _CASE_PRESERVING_SETTINGS_KEYS:
            normalized[normalized_key] = value
            continue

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
