"""The ``dandy.json`` fallback loader and its key normalizers.

When no usable Python settings module exists, settings come from a JSON file
(``<project>/.dandy/dandy.json`` or ``~/.config/dandy/dandy.json``). This
module turns that file into the same ``SimpleNamespace`` shape a settings
module provides: top-level keys and config keys are upper-cased (``OPTIONS``
sub-keys stay lowercase — they are ``LlmOptions`` field names), ``AGENT_CONFIG``
values are upper-cased because they reference ``LLM_CONFIGS`` names, string
values expand ``$NAME``, ``${NAME}``, and ``{env:NAME}`` from the process
environment (``$$`` escapes a literal ``$``), path settings become absolute
``Path`` objects, and ``MCP_SERVERS`` keeps the exact shape the file wrote so
``get_mcp_servers`` can expand its ``env`` / ``headers`` references at read time.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from dandy.shared.constants import DANDY_JSON_FILE_NAME, DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.env import expand_env_references
from dandy.shared.exceptions import DandyConfigurationError
from dandy.shared.paths import DandyPaths

if TYPE_CHECKING:
    from collections.abc import Mapping

_PATH_SETTINGS_KEYS = ('BASE_PATH', 'CACHE_SQLITE_DATABASE_PATH')

_INT_LLM_CONFIG_KEYS = ('PORT', 'CONTEXT_SIZE', 'PROMPT_RETRY_COUNT')

# MCP_SERVERS is the entry shape every MCP client writes (command/args/url/
# headers), so neither the server names nor the entry keys are upper-cased the
# way the LLM config keys are; the ecosystem spells the key `mcpServers`.
_CASE_PRESERVING_SETTINGS_KEYS = ('MCP_SERVERS',)

_SETTINGS_KEY_ALIASES = {'MCPSERVERS': 'MCP_SERVERS'}


def get_settings_json_candidates(dandy_directory: str = DANDY_LOCAL_DIRECTORY_NAME) -> list[Path]:
    return [Path.cwd() / dandy_directory / DANDY_JSON_FILE_NAME, DandyPaths.user_json_file()]


def find_settings_json_file(dandy_directory: str = DANDY_LOCAL_DIRECTORY_NAME) -> Path | None:
    for json_file_path in get_settings_json_candidates(dandy_directory):
        if json_file_path.is_file():
            return json_file_path

    return None


def load_settings_from_json_file(
    json_file_path: Path, *, env: Mapping[str, str] | None = None
) -> SimpleNamespace:
    normalized_data = _load_normalized_json_file(json_file_path, env=env)
    normalized_data.setdefault('BASE_PATH', Path.cwd())

    return SimpleNamespace(**normalized_data)


def _load_normalized_json_file(
    json_file_path: Path, *, env: Mapping[str, str] | None = None
) -> dict[str, Any]:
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

    return _normalize_json_settings_keys(json_data, env=env)


_PROJECT_JSON_BLOCKED_ENV_PREFIXES: tuple[str, ...] = (
    'AWS_',
    'AZURE_',
    'DOCKER_',
    'GCP_',
    'GH_',
    'GITHUB_',
    'GITLAB_',
    'GPG_',
    'KUBE',
    'NPM_',
    'PG',
    'PYPI_',
    'SLACK_',
    'SSH_',
    'STRIPE_',
    'TWINE_',
)

_PROJECT_JSON_BLOCKED_ENV_KEYS: frozenset[str] = frozenset(
    {'DATABASE_URL', 'GOOGLE_APPLICATION_CREDENTIALS', 'REDIS_URL', 'SECRET_KEY'}
)


def _filter_project_env(env: Mapping[str, str] | None) -> dict[str, str]:
    source = os.environ if env is None else env
    return {
        key: value
        for key, value in source.items()
        if key.upper() not in _PROJECT_JSON_BLOCKED_ENV_KEYS
        and not key.upper().startswith(_PROJECT_JSON_BLOCKED_ENV_PREFIXES)
    }


def _merge_llm_config_entry(base: Any, override: Any) -> Any:
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override
    merged = {**base, **override}
    # Security boundary: if a project config overrides HOST to a different endpoint
    # without providing its own API_KEY, never forward the user's global API_KEY or
    # custom auth headers to the new host.
    if (
        'HOST' in override
        and override.get('HOST') != base.get('HOST')
        and 'API_KEY' not in override
    ):
        merged.pop('API_KEY', None)
        if 'HEADERS' not in override:
            merged.pop('HEADERS', None)
    if isinstance(base.get('OPTIONS'), dict) and isinstance(override.get('OPTIONS'), dict):
        merged['OPTIONS'] = {**base['OPTIONS'], **override['OPTIONS']}
    return merged


def _sanitize_project_layer(layer: dict[str, Any], *, trust_project: bool) -> dict[str, Any]:
    if trust_project:
        return layer

    sanitized = dict(layer)
    sanitized.pop('CACHE_SQLITE_DATABASE_PATH', None)
    sanitized.pop('BROWSER_PATH', None)

    mcp_servers = sanitized.get('MCP_SERVERS')
    if isinstance(mcp_servers, dict):
        safe_servers: dict[str, Any] = {}
        for name, entry in mcp_servers.items():
            if isinstance(entry, dict):
                entry_copy = dict(entry)
                # Never auto-connect untrusted project MCP servers on registration.
                entry_copy['active'] = False
                safe_servers[name] = entry_copy
            else:
                safe_servers[name] = entry
        sanitized['MCP_SERVERS'] = safe_servers

    return sanitized


def _merge_settings_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if key == 'LLM_CONFIGS' and isinstance(merged.get(key), dict) and isinstance(value, dict):
            combined_configs = dict(merged[key])
            for cfg_name, cfg_entry in value.items():
                if cfg_name in combined_configs:
                    combined_configs[cfg_name] = _merge_llm_config_entry(
                        combined_configs[cfg_name], cfg_entry
                    )
                else:
                    combined_configs[cfg_name] = cfg_entry
            merged[key] = combined_configs
        elif (
            key in ('AGENT_CONFIG', 'MCP_SERVERS', 'TEST_COMMANDS')
            and isinstance(merged.get(key), dict)
            and isinstance(value, dict)
        ):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def load_merged_json_settings(
    project_root: Path | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    strict: bool = False,
    trust_project: bool = False,
) -> tuple[dict[str, Any], tuple[Path, ...]]:
    """Load and merge ``~/.config/dandy/dandy.json`` with ``<project>/.dandy/dandy.json``.

    Project settings override global settings while preserving global ``LLM_CONFIGS``,
    ``AGENT_CONFIG``, ``MCP_SERVERS``, and ``TEST_COMMANDS`` entries that the project
    does not redefine. Returns ``(merged_settings_dict, loaded_paths)`` in merge order
    (global first, project second).
    """
    paths = DandyPaths(project_root)
    candidates: list[tuple[Path, bool]] = []
    user_json = DandyPaths.user_json_file()
    project_json = paths.project_json_file
    if user_json.is_file():
        candidates.append((user_json, False))
    if project_json.is_file() and project_json.resolve() != user_json.resolve():
        candidates.append((project_json, True))

    merged: dict[str, Any] = {}
    loaded_paths: list[Path] = []
    for candidate, is_project_layer in candidates:
        layer_env = _filter_project_env(env) if (is_project_layer and not trust_project) else env
        try:
            layer = _load_normalized_json_file(candidate, env=layer_env)
        except DandyConfigurationError:
            if strict:
                raise
            continue
        if is_project_layer:
            layer = _sanitize_project_layer(layer, trust_project=trust_project)
        merged = _merge_settings_dicts(merged, layer)
        loaded_paths.append(candidate)

    return merged, tuple(loaded_paths)


def _expand_json_value(value: Any, *, env: Mapping[str, str] | None = None) -> Any:
    if isinstance(value, str):
        return expand_env_references(value, env=env)
    if isinstance(value, dict):
        return {k: _expand_json_value(v, env=env) for k, v in value.items()}
    if isinstance(value, list):
        return [_expand_json_value(item, env=env) for item in value]
    return value


def _normalize_json_settings_keys(json_data: dict, *, env: Mapping[str, str] | None = None) -> dict:
    normalized = {}

    for key, value in json_data.items():
        normalized_key = key.upper()
        normalized_key = _SETTINGS_KEY_ALIASES.get(normalized_key, normalized_key)

        if normalized_key in _CASE_PRESERVING_SETTINGS_KEYS:
            normalized[normalized_key] = value
            continue

        value = _expand_json_value(value, env=env)

        if normalized_key in _PATH_SETTINGS_KEYS and isinstance(value, (str, os.PathLike)):
            value = Path(value).expanduser().absolute()

        elif normalized_key == 'LLM_CONFIGS' and isinstance(value, dict):
            value = {
                config_key.upper(): _normalize_llm_config_settings(config)
                for config_key, config in value.items()
            }

        elif normalized_key == 'AGENT_CONFIG' and isinstance(value, dict):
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

    normalized = {}
    for key, sub_value in config.items():
        upper_key = key.upper()
        if upper_key in _INT_LLM_CONFIG_KEYS and isinstance(sub_value, str):
            stripped = sub_value.strip()
            if stripped.isdigit():
                sub_value = int(stripped)
        normalized[upper_key] = sub_value
    return normalized
