from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import dotenv_values

from dandy.shared.paths import DandyPaths
from dandy.shared.settings.inspect import inspect_runtime_config
from dandy_ide.domain.agent import LlmConfigValues
from dandy_ide.infrastructure.connection_monitor import EXTRA_ENV_PATHS
from dandy_ide.infrastructure.intelligence.bootstrap import refresh_dandy_settings
from dandy_ide.infrastructure.state_paths import user_env_path

if TYPE_CHECKING:
    from collections.abc import Mapping

_MANAGED_KEYS: tuple[str, ...] = (
    'AI_API_HOST',
    'AI_API_KEY',
    'LLM_DEFAULT_MODEL',
    'LLM_THINKING_MODEL',
)


def _format_env_value(value: str) -> str:
    cleaned = value.replace('\r', '').replace('\n', '').strip()
    if any(ch in cleaned for ch in (' ', '#', '"', "'", '=')):
        escaped = cleaned.replace('\\', '\\\\').replace('"', '\\"')
        return f'"{escaped}"'
    return cleaned


def _read_single_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    return {
        key: value for key, value in dotenv_values(path).items() if isinstance(value, str) and value
    }


class EnvLlmConfigRepository:
    """Reads effective LLM env configuration and persists edits to ~/.config/dandy/.env."""

    def __init__(self, env_path: str | Path | None = None) -> None:
        self._env_path = Path(env_path) if env_path is not None else None

    def target_path(self) -> Path:
        return self._env_path if self._env_path is not None else user_env_path()

    def apply_workspace_overrides(
        self, project_root: str, overrides: Mapping[str, str | None]
    ) -> None:
        refresh_dandy_settings(project_root, agent_config_overrides=overrides)

    def ensure_global_json_config(self) -> Path:
        """Return ``~/.config/dandy/dandy.json``, writing a secret-free starter if missing."""
        path = DandyPaths.user_json_file()
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            starter = {
                'llm_configs': {
                    'DEFAULT': {
                        'host': '$AI_API_HOST',
                        'port': 443,
                        'api_key': '$AI_API_KEY',
                        'model': '$LLM_DEFAULT_MODEL',
                        'context_size': 65536,
                    },
                    'THINKING': {'model': '$LLM_THINKING_MODEL', 'context_size': 262144},
                },
                'agent_config': {
                    'CODING': 'THINKING',
                    'THINKING': 'THINKING',
                    'SIMPLE': 'DEFAULT',
                    'VISION': None,
                    'AUDIO': None,
                },
            }
            path.write_text(f'{json.dumps(starter, indent=2)}\n', encoding='utf-8')
        return path

    def load(self, project_root: str) -> LlmConfigValues:
        if self._env_path is not None:
            env = _read_single_env_file(self._env_path)
        else:
            env = inspect_runtime_config(
                project_root, extra_env_paths=EXTRA_ENV_PATHS
            ).effective_env
        host = env.get('AI_API_HOST', '') or env.get('OPENAI_HOST', '')
        api_key = env.get('AI_API_KEY', '') or env.get('OPENAI_API_KEY', '')
        if api_key == 'test-key':
            api_key = ''
        default_model = env.get('LLM_DEFAULT_MODEL', '')
        thinking_model = env.get('LLM_THINKING_MODEL', '') or default_model
        return LlmConfigValues(
            host=host, api_key=api_key, default_model=default_model, thinking_model=thinking_model
        )

    def save(self, values: LlmConfigValues) -> None:
        path = self.target_path()
        updates: dict[str, str] = {
            'AI_API_HOST': values.host.strip(),
            'AI_API_KEY': values.api_key.strip(),
            'LLM_DEFAULT_MODEL': values.default_model.strip(),
            'LLM_THINKING_MODEL': (values.thinking_model.strip() or values.default_model.strip()),
        }

        existing_lines: list[str] = []
        if path.exists():
            try:
                existing_lines = path.read_text(encoding='utf-8').splitlines()
            except OSError:
                existing_lines = []

        written: set[str] = set()
        output_lines: list[str] = []
        for line in existing_lines:
            stripped = line.strip()
            matched_key: str | None = None
            if stripped and not stripped.startswith('#') and '=' in stripped:
                candidate_key = stripped.split('=', 1)[0].strip()
                if candidate_key in updates:
                    matched_key = candidate_key
            if matched_key is not None:
                if matched_key not in written:
                    val = updates[matched_key]
                    if val:
                        output_lines.append(f'{matched_key}={_format_env_value(val)}')
                    written.add(matched_key)
            else:
                output_lines.append(line)

        output_lines.extend(
            f'{key}={_format_env_value(updates[key])}'
            for key in _MANAGED_KEYS
            if key not in written and updates[key]
        )

        path.parent.mkdir(parents=True, exist_ok=True)
        content = '\n'.join(output_lines) + ('\n' if output_lines else '')
        path.write_text(content, encoding='utf-8')
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                path.chmod(0o600)

        for key, val in updates.items():
            if val:
                os.environ[key] = val
            else:
                os.environ.pop(key, None)

        refresh_dandy_settings()
