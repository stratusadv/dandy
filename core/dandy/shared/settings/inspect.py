from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from dotenv import dotenv_values

from dandy.shared.env import env_file_candidates
from dandy.shared.paths import DandyPaths
from dandy.shared.settings.json_load import load_merged_json_settings

if TYPE_CHECKING:
    from collections.abc import Sequence

_PLACEHOLDER_API_KEYS: frozenset[str] = frozenset({'', 'test-key', 'placeholder'})
_AGENT_ROLES: tuple[str, ...] = ('CODING', 'THINKING', 'SIMPLE', 'VISION', 'AUDIO')
_OPTIONAL_ROLES: frozenset[str] = frozenset({'VISION', 'AUDIO'})


@dataclass(frozen=True)
class EndpointSummary:
    """One unique LLM endpoint shared by one or more named LLM_CONFIGS entries."""

    host: str
    port: int | None
    api_key_configured: bool
    config_names: tuple[str, ...]

    @property
    def provider(self) -> str:
        if not self.host:
            return 'Unconfigured'
        parsed = urlparse(self.host if '://' in self.host else f'https://{self.host}')
        hostname = parsed.hostname or self.host
        port = self.port or parsed.port
        if port and port not in (80, 443):
            return f'{hostname}:{port}'
        return hostname


@dataclass(frozen=True)
class RuntimeConfigSummary:
    """Resolved effective LLM endpoint, model catalog, role map, and MCP servers for a project."""

    host: str
    api_key_configured: bool
    models: tuple[tuple[str, str], ...]
    mcp_servers: tuple[str, ...]
    effective_env: dict[str, str]
    available_configs: tuple[tuple[str, str], ...] = ()
    agent_config: tuple[tuple[str, str | None], ...] = ()
    config_sources: tuple[str, ...] = ()
    endpoints: tuple[EndpointSummary, ...] = ()

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.api_key_configured)

    @property
    def provider(self) -> str:
        if not self.host:
            return 'Unconfigured'
        parsed = urlparse(self.host if '://' in self.host else f'https://{self.host}')
        return parsed.hostname or self.host


def _effective_env(
    project_root: Path, *, extra_env_paths: Sequence[Path] = ()
) -> tuple[dict[str, str], tuple[Path, ...]]:
    merged: dict[str, str] = {}
    loaded_files: list[Path] = []
    candidates = env_file_candidates(project_root, extra_paths=extra_env_paths)
    for env_path in reversed(candidates):
        if not env_path.is_file():
            continue
        try:
            parsed = dotenv_values(env_path)
        except OSError:
            continue
        merged.update(
            {key: value for key, value in parsed.items() if isinstance(value, str) and value}
        )
        loaded_files.append(env_path)
    merged.update(os.environ)
    return merged, tuple(reversed(loaded_files))


def _usable_json_default(json_settings: dict[str, Any]) -> tuple[str, str, str] | None:
    llm_configs = json_settings.get('LLM_CONFIGS')
    if not isinstance(llm_configs, dict):
        return None
    default_entry = llm_configs.get('DEFAULT')
    if not isinstance(default_entry, dict):
        return None
    json_host = str(default_entry.get('HOST') or '').strip()
    json_key = str(default_entry.get('API_KEY') or '').strip()
    json_model = str(default_entry.get('MODEL') or '').strip()
    if json_host and json_key and json_key not in _PLACEHOLDER_API_KEYS:
        return json_host, json_key, json_model
    return None


def _resolve_endpoint(env: dict[str, str], json_settings: dict[str, Any]) -> tuple[str, str]:
    json_default = _usable_json_default(json_settings)
    if json_default is not None:
        return json_default[0], json_default[1]
    host = env.get('AI_API_HOST', '')
    api_key = env.get('AI_API_KEY', '')
    if host and api_key and api_key not in _PLACEHOLDER_API_KEYS:
        return host, api_key
    return host or env.get('OPENAI_HOST', ''), api_key or env.get('OPENAI_API_KEY', '')


def _extract_json_configs(json_settings: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    llm_configs = json_settings.get('LLM_CONFIGS')
    if not isinstance(llm_configs, dict):
        return ()
    pairs: list[tuple[str, str]] = []
    for config_name, config_entry in llm_configs.items():
        if not isinstance(config_entry, dict):
            continue
        model_name = str(config_entry.get('MODEL') or '').strip()
        if model_name:
            pairs.append((str(config_name).upper(), model_name))
    return tuple(pairs)


def _synthesize_env_configs(env: dict[str, str]) -> tuple[tuple[str, str], ...]:
    default_model = env.get('LLM_DEFAULT_MODEL', '').strip() or 'dandy-default'
    thinking_model = env.get('LLM_THINKING_MODEL', '').strip() or default_model
    pairs: list[tuple[str, str]] = [('DEFAULT', default_model)]
    if env.get('LLM_THINKING_MODEL', '').strip() or thinking_model != default_model:
        pairs.append(('THINKING', thinking_model))
    else:
        pairs.append(('THINKING', thinking_model))
    vision_model = env.get('LLM_VISION_MODEL', '').strip()
    if vision_model:
        pairs.append(('VISION', vision_model))
    audio_model = env.get('LLM_AUDIO_MODEL', '').strip()
    if audio_model:
        pairs.append(('AUDIO', audio_model))
    return tuple(pairs)


def _resolve_agent_config(
    json_settings: dict[str, Any], available_names: set[str], *, from_json: bool
) -> tuple[tuple[str, str | None], ...]:
    if from_json:
        defaults: dict[str, str | None] = {
            'CODING': 'DEFAULT',
            'THINKING': 'THINKING' if 'THINKING' in available_names else 'DEFAULT',
            'SIMPLE': 'DEFAULT',
            'VISION': None,
            'AUDIO': None,
        }
        raw_agent_cfg = json_settings.get('AGENT_CONFIG')
        if isinstance(raw_agent_cfg, dict):
            for role in _AGENT_ROLES:
                if role not in raw_agent_cfg:
                    continue
                target = raw_agent_cfg[role]
                if target is None or target == '':
                    defaults[role] = None if role in _OPTIONAL_ROLES else 'DEFAULT'
                elif isinstance(target, str) and target.upper() in available_names:
                    defaults[role] = target.upper()
        return tuple((role, defaults[role]) for role in _AGENT_ROLES)

    return (
        ('CODING', 'THINKING' if 'THINKING' in available_names else 'DEFAULT'),
        ('THINKING', 'THINKING' if 'THINKING' in available_names else 'DEFAULT'),
        ('SIMPLE', 'DEFAULT'),
        ('VISION', 'VISION' if 'VISION' in available_names else None),
        ('AUDIO', 'AUDIO' if 'AUDIO' in available_names else None),
    )


def _resolve_models_for_roles(
    available_configs: tuple[tuple[str, str], ...],
    agent_config: tuple[tuple[str, str | None], ...],
    *,
    from_json: bool,
) -> tuple[tuple[str, str], ...]:
    if from_json:
        return available_configs
    model_map = dict(available_configs)
    role_map = dict(agent_config)
    coding_model = model_map.get(role_map.get('CODING') or 'DEFAULT', 'dandy-default')
    thinking_model = model_map.get(role_map.get('THINKING') or 'DEFAULT', coding_model)
    default_model = model_map.get('DEFAULT', 'dandy-default')
    pairs: list[tuple[str, str]] = [
        ('CODING', coding_model),
        ('THINKING', thinking_model),
        ('DEFAULT', default_model),
    ]
    if 'VISION' in model_map:
        pairs.append(('VISION', model_map['VISION']))
    if 'AUDIO' in model_map:
        pairs.append(('AUDIO', model_map['AUDIO']))
    return tuple(pairs)


def _resolve_mcp_servers(json_settings: dict[str, Any]) -> tuple[str, ...]:
    servers: list[str] = []
    mcp_servers = json_settings.get('MCP_SERVERS') or json_settings.get('MCPSERVERS')
    if isinstance(mcp_servers, dict):
        for server_name, server_entry in mcp_servers.items():
            if isinstance(server_entry, dict) and server_entry.get('disabled'):
                continue
            servers.append(str(server_name))
    return tuple(dict.fromkeys(servers))


def _format_source_label(path: Path, project_root: Path) -> str:
    try:
        user_dir = DandyPaths.user_config_dir().resolve()
        resolved = path.resolve()
        if resolved.is_relative_to(user_dir):
            rel = resolved.relative_to(user_dir)
            return f'~/.config/dandy/{rel.as_posix()}'
        proj = project_root.resolve()
        if resolved.is_relative_to(proj):
            return resolved.relative_to(proj).as_posix()
    except OSError:
        pass
    return str(path)


def _coerce_port(raw_port: Any) -> int | None:
    if isinstance(raw_port, int) and not isinstance(raw_port, bool):
        return raw_port
    if isinstance(raw_port, str) and raw_port.strip().isdigit():
        return int(raw_port.strip())
    return None


def _extract_endpoints(
    json_settings: dict[str, Any],
    default_host: str,
    default_api_key: str,
    available_configs: tuple[tuple[str, str], ...],
) -> tuple[EndpointSummary, ...]:
    llm_configs = json_settings.get('LLM_CONFIGS')
    if isinstance(llm_configs, dict) and llm_configs:
        default_entry = llm_configs.get('DEFAULT')
        base_host = (
            str(default_entry.get('HOST') or '').strip() if isinstance(default_entry, dict) else ''
        ) or default_host
        base_port = (
            _coerce_port(default_entry.get('PORT')) if isinstance(default_entry, dict) else None
        )
        base_key = (
            str(default_entry.get('API_KEY') or '').strip()
            if isinstance(default_entry, dict)
            else ''
        ) or default_api_key

        grouped: dict[tuple[str, int | None], dict[str, Any]] = {}
        for raw_name, entry in llm_configs.items():
            if not isinstance(entry, dict):
                continue
            cfg_name = str(raw_name).upper()
            entry_host = str(entry.get('HOST') or '').strip() or base_host
            entry_port = _coerce_port(entry.get('PORT'))
            if entry_port is None:
                entry_port = base_port
            entry_key = str(entry.get('API_KEY') or '').strip() or base_key
            key_ok = bool(entry_key and entry_key not in _PLACEHOLDER_API_KEYS)

            normalized_host = entry_host.rstrip('/')
            bucket_key = (normalized_host, entry_port)
            if bucket_key not in grouped:
                grouped[bucket_key] = {
                    'host': entry_host,
                    'port': entry_port,
                    'api_key_configured': key_ok,
                    'config_names': [cfg_name],
                }
            else:
                grouped[bucket_key]['config_names'].append(cfg_name)
                grouped[bucket_key]['api_key_configured'] = (
                    grouped[bucket_key]['api_key_configured'] and key_ok
                )

        if grouped:
            return tuple(
                EndpointSummary(
                    host=bucket['host'],
                    port=bucket['port'],
                    api_key_configured=bucket['api_key_configured'],
                    config_names=tuple(bucket['config_names']),
                )
                for bucket in grouped.values()
            )

    if default_host:
        return (
            EndpointSummary(
                host=default_host,
                port=None,
                api_key_configured=bool(
                    default_api_key and default_api_key not in _PLACEHOLDER_API_KEYS
                ),
                config_names=tuple(name for name, _ in available_configs),
            ),
        )
    return ()


def inspect_runtime_config(
    project_root: Path | str | None = None, *, extra_env_paths: Sequence[Path] = ()
) -> RuntimeConfigSummary:
    """Inspect effective LLM credentials, merged model catalog, roles, and MCP servers."""
    root = Path.cwd() if project_root is None else Path(project_root)
    env, env_files = _effective_env(root, extra_env_paths=extra_env_paths)
    json_settings, json_files = load_merged_json_settings(root, env=env)
    host, api_key = _resolve_endpoint(env, json_settings)

    json_configs = _extract_json_configs(json_settings)
    has_json_catalog = bool(json_configs and _usable_json_default(json_settings) is not None)
    if not has_json_catalog and json_configs:
        # JSON defines named models while endpoint credentials come from .env / os.environ.
        has_json_catalog = bool(host and api_key and api_key not in _PLACEHOLDER_API_KEYS)

    available_configs = json_configs if has_json_catalog else _synthesize_env_configs(env)
    available_names = {name for name, _ in available_configs}
    agent_config = _resolve_agent_config(json_settings, available_names, from_json=has_json_catalog)
    models = _resolve_models_for_roles(available_configs, agent_config, from_json=has_json_catalog)
    endpoints = _extract_endpoints(json_settings, host, api_key, available_configs)

    source_paths: list[Path] = [*json_files]
    if not json_files and env_files:
        source_paths.append(env_files[0])
    config_sources = tuple(_format_source_label(p, root) for p in source_paths)

    return RuntimeConfigSummary(
        host=host,
        api_key_configured=bool(api_key and api_key not in _PLACEHOLDER_API_KEYS),
        models=models,
        mcp_servers=_resolve_mcp_servers(json_settings),
        effective_env=env,
        available_configs=available_configs,
        agent_config=agent_config,
        config_sources=config_sources,
        endpoints=endpoints,
    )
