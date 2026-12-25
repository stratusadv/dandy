"""Resolving the settings module and the agent-config lookup.

The ``dandy.json`` fallback lives in `dandy.shared.settings.json_load`; this
module re-exports it so `settings.py`, agent hosts, and the settings tests
keep seeing one import path.
"""

import os
import re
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
    'get_agent_llm_config',
    'get_mcp_servers',
    'get_settings_json_candidates',
    'get_settings_module_name',
    'has_agent_llm_config',
    'load_settings_from_json_file',
]


def get_settings_module_name() -> str:
    return os.getenv('DANDY_SETTINGS_MODULE', DEFAULT_SETTINGS_MODULE)


def _agent_config_mapping() -> dict[str, object] | None:
    from dandy.shared.settings.settings import settings  # noqa: PLC0415

    instance_attrs = vars(settings) if hasattr(settings, '__dict__') else {}
    if 'AGENT_CONFIG' in instance_attrs:
        value = instance_attrs['AGENT_CONFIG']
        return value if isinstance(value, dict) else None

    user_settings = getattr(settings, '_user_settings', None)
    if user_settings is not None and hasattr(user_settings, 'AGENT_CONFIG'):
        value = user_settings.AGENT_CONFIG
        return value if isinstance(value, dict) else None

    value = getattr(settings, 'AGENT_CONFIG', None)
    return value if isinstance(value, dict) else None


def get_agent_llm_config(task: str) -> str:
    """Return the LLM config name for an agent task, falling back to 'DEFAULT'."""
    mapping = _agent_config_mapping()
    if mapping is not None:
        config_name = mapping.get(task)
        if isinstance(config_name, str) and config_name:
            return config_name
    return 'DEFAULT'


_ENV_SUBSTITUTION_PATTERN = re.compile(r'\{env:([A-Za-z_][A-Za-z0-9_]*)\}')

_ENV_SUBSTITUTION_ENTRY_KEYS = ('env', 'headers')


def get_mcp_servers() -> dict[str, Any]:
    """The configured MCP servers, keyed by name, with disabled entries dropped.

    Dynamic seam: `MCP_SERVERS` is a user-written dict (a settings module or the
    `dandy.json` fallback), so an entry's shape is whatever the user wrote and
    validating it belongs to the layer that connects to it.

    `{env:NAME}` inside an entry's `env` or `headers` values is replaced from the
    process environment, so a token can travel in the environment instead of the
    settings file.
    """
    from dandy.shared.settings.settings import settings  # noqa: PLC0415

    mcp_servers = getattr(settings, 'MCP_SERVERS', None)

    if not isinstance(mcp_servers, dict):
        return {}

    return {
        name: _expand_mcp_entry(entry)
        for name, entry in mcp_servers.items()
        if isinstance(name, str) and isinstance(entry, dict) and not entry.get('disabled')
    }


def _expand_mcp_entry(entry: dict) -> dict:
    expanded = dict(entry)

    for key in _ENV_SUBSTITUTION_ENTRY_KEYS:
        values = expanded.get(key)

        if not isinstance(values, dict):
            continue

        expanded[key] = {
            value_name: _expand_env_reference(value)
            for value_name, value in values.items()
            if isinstance(value_name, str)
        }

    return expanded


def _expand_env_reference(value: Any) -> Any:
    if not isinstance(value, str) or '{env:' not in value:
        return value

    return _ENV_SUBSTITUTION_PATTERN.sub(lambda match: os.environ.get(match.group(1), ''), value)


def has_agent_llm_config(task: str) -> bool:
    """Return whether an agent task maps to an LLM config with a model assigned."""
    from dandy.shared.settings.settings import settings  # noqa: PLC0415

    mapping = _agent_config_mapping()
    if mapping is None:
        return False

    config_name = mapping.get(task)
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
