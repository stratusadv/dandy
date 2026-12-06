"""Resolving the settings module and the CLI-config lookup.

The ``dandy.json`` fallback lives in `dandy.shared.settings.json_load`; this
module re-exports it so `settings.py`, the CLI bootstrap, and the settings
tests keep seeing one import path.
"""

import os
from typing import Any

from dandy.shared.constants import DEFAULT_SETTINGS_MODULE
from dandy.shared.settings.json_load import (
    find_settings_json_file,
    get_settings_json_candidates,
    load_settings_from_json_file,
)

__all__ = [
    'check_default_llm_config',
    'find_settings_json_file',
    'get_cli_llm_config',
    'get_settings_json_candidates',
    'get_settings_module_name',
    'has_cli_llm_config',
    'load_settings_from_json_file',
]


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
