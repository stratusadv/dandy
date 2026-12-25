from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from dotenv import dotenv_values

from dandy.shared.env import env_file_candidates
from dandy.shared.paths import DandyPaths

if TYPE_CHECKING:
    from collections.abc import Sequence

_PLACEHOLDER_API_KEYS: frozenset[str] = frozenset({'', 'test-key', 'placeholder'})


@dataclass(frozen=True)
class RuntimeConfigSummary:
    """Resolved effective LLM endpoint, model map, and MCP servers for a project."""

    host: str
    api_key_configured: bool
    models: tuple[tuple[str, str], ...]
    mcp_servers: tuple[str, ...]
    effective_env: dict[str, str]

    @property
    def is_configured(self) -> bool:
        return bool(self.host and self.api_key_configured)

    @property
    def provider(self) -> str:
        if not self.host:
            return 'Unconfigured'
        parsed = urlparse(self.host if '://' in self.host else f'https://{self.host}')
        return parsed.hostname or self.host


def _load_json_settings(project_root: Path) -> dict[str, Any]:
    # Dynamic seam: dandy.json is user-authored JSON with arbitrary LLM_CONFIGS/MCP_SERVERS keys.
    paths = DandyPaths(project_root)
    for candidate in (paths.project_json_file, DandyPaths.user_json_file()):
        if not candidate.is_file():
            continue
        try:
            loaded = json.loads(candidate.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(loaded, dict):
            return {str(key).upper(): value for key, value in loaded.items()}
    return {}


def _effective_env(project_root: Path, *, extra_env_paths: Sequence[Path] = ()) -> dict[str, str]:
    merged: dict[str, str] = {}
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
    merged.update(os.environ)
    return merged


def _resolve_endpoint(env: dict[str, str], json_settings: dict[str, Any]) -> tuple[str, str]:
    host = env.get('AI_API_HOST', '')
    api_key = env.get('AI_API_KEY', '')
    if host and api_key and api_key not in _PLACEHOLDER_API_KEYS:
        return host, api_key
    llm_configs = json_settings.get('LLM_CONFIGS')
    if isinstance(llm_configs, dict):
        normalized = {str(key).upper(): value for key, value in llm_configs.items()}
        default_entry = normalized.get('DEFAULT')
        if isinstance(default_entry, dict):
            entry = {str(key).upper(): value for key, value in default_entry.items()}
            json_host = str(entry.get('HOST') or '')
            json_key = str(entry.get('API_KEY') or '')
            if json_host and json_key:
                return json_host, json_key
    return host or env.get('OPENAI_HOST', ''), api_key or env.get('OPENAI_API_KEY', '')


def _resolve_models(
    env: dict[str, str], json_settings: dict[str, Any]
) -> tuple[tuple[str, str], ...]:
    api_key = env.get('AI_API_KEY', '')
    has_env_llm = bool(
        api_key and api_key not in _PLACEHOLDER_API_KEYS and env.get('LLM_DEFAULT_MODEL')
    )
    if not has_env_llm and isinstance(json_settings.get('LLM_CONFIGS'), dict):
        pairs: list[tuple[str, str]] = []
        for config_name, config_entry in json_settings['LLM_CONFIGS'].items():
            if not isinstance(config_entry, dict):
                continue
            upper_entry = {str(key).upper(): value for key, value in config_entry.items()}
            model_name = str(upper_entry.get('MODEL') or '').strip()
            if model_name:
                pairs.append((str(config_name).upper(), model_name))
        if pairs:
            return tuple(pairs)

    default_model = env.get('LLM_DEFAULT_MODEL', 'dandy-default')
    thinking_model = env.get('LLM_THINKING_MODEL', '') or default_model
    pairs = [('CODING', thinking_model), ('THINKING', thinking_model), ('DEFAULT', default_model)]
    vision_model = env.get('LLM_VISION_MODEL', '')
    if vision_model:
        pairs.append(('VISION', vision_model))
    audio_model = env.get('LLM_AUDIO_MODEL', '')
    if audio_model:
        pairs.append(('AUDIO', audio_model))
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


def inspect_runtime_config(
    project_root: Path | str | None = None, *, extra_env_paths: Sequence[Path] = ()
) -> RuntimeConfigSummary:
    """Inspect effective LLM credentials, models, and MCP servers using Dandy's precedence."""
    root = Path.cwd() if project_root is None else Path(project_root)
    env = _effective_env(root, extra_env_paths=extra_env_paths)
    json_settings = _load_json_settings(root)
    host, api_key = _resolve_endpoint(env, json_settings)
    return RuntimeConfigSummary(
        host=host,
        api_key_configured=bool(api_key and api_key not in _PLACEHOLDER_API_KEYS),
        models=_resolve_models(env, json_settings),
        mcp_servers=_resolve_mcp_servers(json_settings),
        effective_env=env,
    )
