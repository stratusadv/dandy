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

from dotenv import load_dotenv

from dandy.shared.paths import DandyPaths

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

PROJECT_ROOT_ENV_FILENAMES: tuple[str, ...] = ('dandy.env', 'development.env', 'dev.env', '.env')

_ENV_REFERENCE_PATTERN = re.compile(
    r'\$\$'
    r'|\{env:([A-Za-z_][A-Za-z0-9_]*)\}'
    r'|\$\{([A-Za-z_][A-Za-z0-9_]*)\}'
    r'|\$([A-Za-z_][A-Za-z0-9_]*)'
)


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


def load_dandy_env(
    project_root: Path | str | None = None, *, extra_paths: Sequence[Path] = ()
) -> list[Path]:
    """Load Dandy ``.env`` files into ``os.environ`` respecting unified precedence.

    Existing process environment variables always win (``override=False``), and
    higher-precedence files win over lower-precedence files. Returns the list
    of files that existed and were loaded.
    """
    loaded: list[Path] = []

    for env_path in env_file_candidates(project_root, extra_paths=extra_paths):
        if env_path.is_file():
            load_dotenv(env_path, override=False)
            loaded.append(env_path)

    return loaded
