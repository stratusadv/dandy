from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dotenv import dotenv_values

from dandy.shared.env import env_file_candidates
from dandy.shared.paths import DandyPaths
from dandy.shared.settings.json_load import load_merged_json_settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_AGENT_ROLES: tuple[str, ...] = ('CODING', 'THINKING', 'SIMPLE', 'VISION', 'AUDIO')
_OPTIONAL_ROLES: frozenset[str] = frozenset({'VISION', 'AUDIO'})


def _effective_env(project_root: Path, *, extra_env_paths: Sequence[Path] = ()) -> dict[str, str]:
    merged: dict[str, str] = {}
    for env_path in reversed(env_file_candidates(project_root, extra_paths=extra_env_paths)):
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


def _synthesize_env_llm_configs(env: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    ai_api = {
        'HOST': env.get('AI_API_HOST', '') or env.get('OPENAI_HOST', ''),
        'PORT': int(env.get('AI_API_PORT', '443') or 443),
        'API_KEY': env.get('AI_API_KEY', '') or env.get('OPENAI_API_KEY', ''),
    }
    default_model = env.get('LLM_DEFAULT_MODEL', '')
    thinking_model = env.get('LLM_THINKING_MODEL', '') or default_model
    # verified-live: frequency_penalty > 0 penalizes repeated JSON/XML tokens in tool calls
    # and causes vLLM Qwen4 tool-parser 500 errors, so all configs omit frequency_penalty.
    return {
        'DEFAULT': {
            **ai_api,
            'MODEL': default_model,
            'CONTEXT_SIZE': int(env.get('LLM_DEFAULT_CONTEXT_SIZE', '65536') or 65536),
            'OPTIONS': {},
        },
        'THINKING': {
            'MODEL': thinking_model,
            'CONTEXT_SIZE': int(env.get('LLM_THINKING_CONTEXT_SIZE', '262144') or 262144),
            'OPTIONS': {'reasoning_effort': env.get('LLM_REASONING_EFFORT', 'medium')},
        },
        'AUDIO': {'MODEL': env.get('LLM_AUDIO_MODEL', '')},
        'VISION': {'MODEL': env.get('LLM_VISION_MODEL', '')},
    }


def _resolve_llm_configs(
    json_settings: Mapping[str, Any], env: Mapping[str, str]
) -> tuple[dict[str, dict[str, Any]], bool]:
    raw_json_configs = json_settings.get('LLM_CONFIGS')
    if not isinstance(raw_json_configs, dict) or not raw_json_configs:
        return _synthesize_env_llm_configs(env), False

    configs: dict[str, dict[str, Any]] = {
        str(name).upper(): dict(entry)
        for name, entry in raw_json_configs.items()
        if isinstance(entry, dict)
    }
    if not configs:
        return _synthesize_env_llm_configs(env), False

    default_entry = dict(configs.get('DEFAULT') or {})
    if not default_entry.get('HOST'):
        default_entry['HOST'] = env.get('AI_API_HOST', '') or env.get('OPENAI_HOST', '')
    if not default_entry.get('PORT'):
        default_entry['PORT'] = int(env.get('AI_API_PORT', '443') or 443)
    if not default_entry.get('API_KEY'):
        default_entry['API_KEY'] = env.get('AI_API_KEY', '') or env.get('OPENAI_API_KEY', '')
    if not default_entry.get('MODEL'):
        default_entry['MODEL'] = env.get('LLM_DEFAULT_MODEL', '')
    configs['DEFAULT'] = default_entry
    return configs, True


def _resolve_agent_config(
    llm_configs: Mapping[str, Mapping[str, Any]],
    json_settings: Mapping[str, Any],
    *,
    from_json: bool,
    overrides: Mapping[str, str | None] | None,
) -> dict[str, str | None]:
    valid_names = {
        name
        for name, entry in llm_configs.items()
        if isinstance(entry.get('MODEL'), str) and bool(str(entry.get('MODEL')).strip())
    }
    if from_json:
        agent_config: dict[str, str | None] = {
            'AUDIO': None,
            'CODING': 'DEFAULT',
            'SIMPLE': 'DEFAULT',
            'THINKING': 'THINKING' if 'THINKING' in valid_names else 'DEFAULT',
            'VISION': None,
        }
        raw_agent = json_settings.get('AGENT_CONFIG')
        if isinstance(raw_agent, dict):
            for role in _AGENT_ROLES:
                if role not in raw_agent:
                    continue
                target = raw_agent[role]
                if target is None or target == '':
                    agent_config[role] = None if role in _OPTIONAL_ROLES else 'DEFAULT'
                elif isinstance(target, str) and target.upper() in valid_names:
                    agent_config[role] = target.upper()
    else:
        agent_config = {
            'AUDIO': 'AUDIO',
            'CODING': 'THINKING',
            'SIMPLE': 'DEFAULT',
            'THINKING': 'THINKING',
            'VISION': 'VISION',
        }

    if overrides:
        for raw_role, raw_target in overrides.items():
            role = str(raw_role).upper()
            if role not in _AGENT_ROLES:
                continue
            if raw_target is None:
                if role in _OPTIONAL_ROLES:
                    agent_config[role] = None
            elif isinstance(raw_target, str):
                candidate = raw_target.strip().upper()
                if candidate in valid_names:
                    agent_config[role] = candidate
    return agent_config


# Dynamic seam: runtime settings dict injected into dandy.shared.settings.configure_settings.
def build_runtime_settings(
    base_path: Path | None = None,
    *,
    extra_env_paths: Sequence[Path] = (),
    agent_config_overrides: Mapping[str, str | None] | None = None,
) -> dict[str, Any]:
    """Build merged runtime settings from global+project dandy.json, .env, and workspace overrides."""
    project_root = Path.cwd() if base_path is None else Path(base_path)
    env = _effective_env(project_root, extra_env_paths=extra_env_paths)
    json_settings, _loaded_paths = load_merged_json_settings(project_root, env=env)
    llm_configs, from_json = _resolve_llm_configs(json_settings, env)
    agent_config = _resolve_agent_config(
        llm_configs, json_settings, from_json=from_json, overrides=agent_config_overrides
    )

    default_entry = llm_configs.get('DEFAULT', {})
    thinking_entry = llm_configs.get(agent_config.get('THINKING') or 'DEFAULT', default_entry)
    ai_api = {
        'HOST': default_entry.get('HOST', ''),
        'PORT': default_entry.get('PORT', 443),
        'API_KEY': default_entry.get('API_KEY', ''),
    }

    settings_dict: dict[str, Any] = {
        'ALLOW_RECORDING_TO_FILE': True,
        'BASE_PATH': project_root,
        'CACHE_SQLITE_DATABASE_PATH': DandyPaths.llm_cache_dir() / f'pid-{os.getpid()}',
        'DEBUG': bool(int(env.get('DEBUG', '0') or 0)),
        'AI_API': ai_api,
        'DEFAULT_MODEL': str(default_entry.get('MODEL') or ''),
        'THINKING_MODEL': str(thinking_entry.get('MODEL') or ''),
        'LLM_CONFIGS': llm_configs,
        'AGENT_CONFIG': agent_config,
        'MCP_SERVERS': (
            dict(json_settings['MCP_SERVERS'])
            if isinstance(json_settings.get('MCP_SERVERS'), dict)
            else {}
        ),
        'MCP_STARTUP_TIMEOUT_SECONDS': int(json_settings.get('MCP_STARTUP_TIMEOUT_SECONDS') or 30),
    }
    for passthrough_key in (
        'BROWSER_HEADED',
        'BROWSER_PATH',
        'TEST_COMMANDS',
        'LLM_STREAM_RESPONSES',
    ):
        if passthrough_key in json_settings:
            settings_dict[passthrough_key] = json_settings[passthrough_key]
    return settings_dict
