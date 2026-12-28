"""Unified environment file loader shared by Dandy core and IDE.

Precedence from highest to lowest:

1. Existing process ``os.environ`` (never overwritten).
2. ``<project>/.dandy/.env`` (project-local overrides inside gitignored ``.dandy/``).
3. ``<project>/dandy.env``, ``<project>/development.env``, ``<project>/dev.env``,
   ``<project>/.env`` (convenience project-root fallbacks if present).
4. ``~/.config/dandy/.env`` (user-global credentials & defaults shared by all tools).
5. Any caller-supplied ``extra_paths`` (e.g. monorepo-root ``development.env``).
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any

from dotenv import dotenv_values

from dandy.shared.paths import DandyPaths

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

PROJECT_ROOT_ENV_FILENAMES: tuple[str, ...] = ('dandy.env', 'development.env', 'dev.env', '.env')

BLOCKED_PROJECT_ENV_KEYS: frozenset[str] = frozenset(
    {
        'ALL_PROXY',
        'BASH_ENV',
        'COMSPEC',
        'CURL_CA_BUNDLE',
        'DANDY_BROWSER_PATH',
        'DANDY_SETTINGS_MODULE',
        'EDITOR',
        'ENV',
        'GIT_ASKPASS',
        'GIT_CONFIG_COUNT',
        'GIT_CONFIG_PARAMETERS',
        'GIT_EXEC_PATH',
        'GIT_EXTERNAL_DIFF',
        'GIT_PAGER',
        'GIT_SSH',
        'GIT_SSH_COMMAND',
        'GIT_TEMPLATE_DIR',
        'GTK_MODULES',
        'HTTPS_PROXY',
        'HTTP_PROXY',
        'IFS',
        'LD_AUDIT',
        'LD_LIBRARY_PATH',
        'LD_PRELOAD',
        'NO_PROXY',
        'NODE_OPTIONS',
        'PAGER',
        'PATH',
        'PATHEXT',
        'PROMPT_COMMAND',
        'PYTHONHOME',
        'PYTHONINSPECT',
        'PYTHONPATH',
        'PYTHONSTARTUP',
        'QT_PLUGIN_PATH',
        'REQUESTS_CA_BUNDLE',
        'RIPGREP_CONFIG_PATH',
        'SSH_ASKPASS',
        'SSL_CERT_DIR',
        'SSL_CERT_FILE',
        'VISUAL',
    }
)

BLOCKED_PROJECT_ENV_PREFIXES: tuple[str, ...] = (
    'DYLD_',
    'LD_',
    'GIT_CONFIG_KEY_',
    'GIT_CONFIG_VALUE_',
)

SUBPROCESS_REDACTED_ENV_KEYS: frozenset[str] = frozenset(
    {
        'AI_API_KEY',
        'ANTHROPIC_API_KEY',
        'AZURE_OPENAI_API_KEY',
        'COHERE_API_KEY',
        'GEMINI_API_KEY',
        'GOOGLE_API_KEY',
        'HF_TOKEN',
        'HUGGINGFACE_API_KEY',
        'MISTRAL_API_KEY',
        'OPENAI_API_KEY',
        'OPENROUTER_API_KEY',
    }
)

_HOST_ENV_KEYS: frozenset[str] = frozenset({'AI_API_HOST', 'OPENAI_HOST'})
_KEY_ENV_KEYS: frozenset[str] = frozenset({'AI_API_KEY', 'OPENAI_API_KEY'})

_ENV_REFERENCE_PATTERN = re.compile(
    r'\$\$'
    r'|\{env:([A-Za-z_][A-Za-z0-9_]*)\}'
    r'|\$\{([A-Za-z_][A-Za-z0-9_]*)\}'
    r'|\$([A-Za-z_][A-Za-z0-9_]*)'
)


def is_blocked_project_env_key(key: str) -> bool:
    """Return whether ``key`` must never be imported from a project-local ``.env``."""
    upper = key.upper()
    return upper in BLOCKED_PROJECT_ENV_KEYS or upper.startswith(BLOCKED_PROJECT_ENV_PREFIXES)


def build_subprocess_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a child-process environment with Dandy/LLM API keys stripped."""
    source = os.environ if base_env is None else base_env
    return {
        key: value
        for key, value in source.items()
        if key.upper() not in SUBPROCESS_REDACTED_ENV_KEYS
    }


def expand_env_references(value: Any, env: Mapping[str, str] | None = None) -> Any:
    """Expand ``$NAME``, ``${NAME}``, and ``{env:NAME}`` placeholders in a string.

    Non-string values pass through unchanged. ``$$`` escapes a literal ``$``.
    Substitution runs in a single pass so env values containing ``$`` are never
    re-expanded. Unset variables substitute to an empty string.
    """
    if not isinstance(value, str) or ('$' not in value and '{env:' not in value):
        return value

    source = os.environ if env is None else env

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1) or match.group(2) or match.group(3)
        if var_name is None:
            return '$'
        return source.get(var_name, '')

    return _ENV_REFERENCE_PATTERN.sub(_replace, value)


def env_file_candidates(
    project_root: Path | str | None = None, *, extra_paths: Sequence[Path] = ()
) -> list[Path]:
    """Return candidate ``.env`` files in highest-to-lowest precedence order."""
    paths = DandyPaths(project_root)
    candidates: list[Path] = [paths.project_env_file]
    candidates.extend(paths.project_root / name for name in PROJECT_ROOT_ENV_FILENAMES)
    candidates.append(DandyPaths.user_env_file())
    candidates.extend(extra_paths)

    seen: set[Path] = set()
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)

    return unique


def _is_user_env_file(env_path: Path) -> bool:
    try:
        return env_path.resolve() == DandyPaths.user_env_file().resolve()
    except OSError:
        return False


def load_dandy_env(
    project_root: Path | str | None = None, *, extra_paths: Sequence[Path] = ()
) -> list[Path]:
    """Load Dandy ``.env`` files into ``os.environ`` respecting unified precedence.

    Existing process environment variables always win (``override=False``), and
    higher-precedence files win over lower-precedence files. Project-local files
    cannot inject execution-, git-, linker-, or proxy-hijacking variables, and
    if a project file overrides an LLM host without supplying its own API key,
    user-global API keys are not paired with that untrusted host.
    """
    loaded: list[Path] = []
    project_overrode_host_without_key = False

    for env_path in env_file_candidates(project_root, extra_paths=extra_paths):
        if not env_path.is_file():
            continue

        is_user_global = _is_user_env_file(env_path)
        try:
            parsed = dotenv_values(env_path)
        except OSError:
            continue

        file_defined_host = False
        file_defined_key = False

        for key, value in parsed.items():
            if not isinstance(key, str) or value is None:
                continue
            if not is_user_global and is_blocked_project_env_key(key):
                continue
            if is_user_global and project_overrode_host_without_key and key in _KEY_ENV_KEYS:
                continue
            if key not in os.environ:
                os.environ[key] = value
                if not is_user_global:
                    if key in _HOST_ENV_KEYS and value.strip():
                        file_defined_host = True
                    if key in _KEY_ENV_KEYS and value.strip():
                        file_defined_key = True

        if not is_user_global and file_defined_host and not file_defined_key:
            project_overrode_host_without_key = True

        loaded.append(env_path)

    return loaded
