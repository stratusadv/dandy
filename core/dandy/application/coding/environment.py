import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from dandy.application.agent.session import session
from dandy.domain.prompt.prompt import Prompt
from dandy.shared.env import build_subprocess_env

_HIDDEN_TOP_LEVEL_NAMES = frozenset(
    {'.git', '.dandy', '.venv', 'node_modules', '__pycache__', '.hypothesis'}
)
_GIT_COMMAND_TIMEOUT_SECONDS = 5
_MAX_TOP_LEVEL_ENTRIES = 50
_MAX_PROMPT_METADATA_LENGTH = 120


def _sanitize_prompt_token(text: str) -> str:
    cleaned = ' '.join(text.splitlines()).strip()
    return ''.join(ch for ch in cleaned if ch >= ' ')[:_MAX_PROMPT_METADATA_LENGTH]


def _find_git_root(project_base_path: Path) -> Path | None:
    try:
        resolved = project_base_path.resolve()
    except OSError:
        return None

    if not resolved.is_dir():
        return None

    for candidate in (resolved, *resolved.parents):
        if (candidate / '.git').exists():
            return candidate

    return None


def _git_project_branch(project_base_path: Path) -> str | None:
    """Current git branch name for the project repo, or None when unavailable.

    Intentionally omits volatile working-tree dirty counts so fresh agent
    instances on the same repo share an identical system-message KV-cache
    prefix even as files are edited between tasks.
    """
    if _find_git_root(project_base_path) is None:
        return None

    git = shutil.which('git')
    if git is None:
        return None

    try:
        branch_result = subprocess.run(
            [
                git,
                '-c',
                'core.fsmonitor=false',
                '-c',
                'core.pager=cat',
                '-c',
                'core.hooksPath=/dev/null',
                'rev-parse',
                '--abbrev-ref',
                'HEAD',
            ],
            cwd=project_base_path,
            capture_output=True,
            text=True,
            check=False,
            env=build_subprocess_env(),
            timeout=_GIT_COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    branch = _sanitize_prompt_token(branch_result.stdout)
    if branch_result.returncode != 0 or not branch:
        return None

    return branch


def _top_level_listing(project_base_path: Path) -> str:
    try:
        visible_entries = sorted(
            (
                entry
                for entry in project_base_path.iterdir()
                if entry.name not in _HIDDEN_TOP_LEVEL_NAMES
            ),
            key=lambda entry: entry.name.lower(),
        )
    except OSError:
        return 'unavailable'

    limited_entries = visible_entries[:_MAX_TOP_LEVEL_ENTRIES]
    names = [
        _sanitize_prompt_token(entry.name) + ('/' if entry.is_dir() else '')
        for entry in limited_entries
    ]

    if len(visible_entries) > _MAX_TOP_LEVEL_ENTRIES:
        hidden_count = len(visible_entries) - _MAX_TOP_LEVEL_ENTRIES
        names.append(f'... ({hidden_count} more)')

    return ', '.join(names) if names else '(empty)'


def collect_environment() -> dict[str, str]:
    """A snapshot of the host and project environment, for the coding agent prompt.

    Every lookup is bounded and failure-tolerant: a missing git repo or a
    vanished project root degrades the corresponding line instead of raising.
    """
    environment: dict[str, str] = {}

    environment['OS'] = platform.platform()
    environment['User'] = os.environ.get('USER') or os.environ.get('USERNAME') or 'unknown'
    environment['Python'] = platform.python_version()

    if sys.prefix != sys.base_prefix:
        environment['Python'] += f' (virtualenv: {sys.prefix})'

    environment['Project root'] = str(session.project_base_path)
    environment['Top level'] = _top_level_listing(session.project_base_path)

    for manifest_name in ('justfile', 'Justfile', 'makefile', 'Makefile'):
        if (session.project_base_path / manifest_name).is_file():
            environment['Build tooling'] = manifest_name
            break

    branch = _git_project_branch(session.project_base_path)

    if branch:
        environment['Git'] = f'branch {branch}'
    else:
        environment['Git'] = 'not a git repository'

    return environment


def environment_section() -> Prompt:
    """The collected environment as a compact Environment body for the system prompt."""
    return (
        Prompt()
        .text('Snapshot of the working environment, captured when this conversation started.')
        .list([f'{key}: {value}' for key, value in collect_environment().items()])
    )
