from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import tempfile
from typing import TYPE_CHECKING

from dotenv import dotenv_values

from dandy.shared.paths import DandyPaths
from dandy_ide.domain.agent import LlmConfigValues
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
        del project_root
        target = self.target_path()
        env = _read_single_env_file(target) if target.is_file() else {}
        host = (
            env.get('AI_API_HOST', '')
            or env.get('OPENAI_HOST', '')
            or os.environ.get('AI_API_HOST', '')
        )
        api_key = (
            env.get('AI_API_KEY', '')
            or env.get('OPENAI_API_KEY', '')
            or os.environ.get('AI_API_KEY', '')
        )
        if api_key == 'test-key':
            api_key = ''
        default_model = env.get('LLM_DEFAULT_MODEL', '') or os.environ.get('LLM_DEFAULT_MODEL', '')
        thinking_model = (
            env.get('LLM_THINKING_MODEL', '')
            or os.environ.get('LLM_THINKING_MODEL', '')
            or default_model
        )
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
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                path.parent.chmod(0o700)
        if path.is_symlink():
            error_message = f'Refusing to write credentials to symlink: {path}'
            raise OSError(error_message)
        content = '\n'.join(output_lines) + ('\n' if output_lines else '')
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                dir=path.parent,
                prefix=f'.{path.name}.',
                suffix='.tmp',
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                if os.name == 'posix':
                    with contextlib.suppress(OSError):
                        tmp_path.chmod(0o600)
                handle.write(content)
                handle.flush()
                with contextlib.suppress(OSError):
                    os.fsync(handle.fileno())
            tmp_path.replace(path)
            tmp_path = None
        finally:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)

        for key, val in updates.items():
            if val:
                os.environ[key] = val
            else:
                os.environ.pop(key, None)

        refresh_dandy_settings()
