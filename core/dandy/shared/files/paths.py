"""Path resolution and existence checks."""

from __future__ import annotations

from pathlib import Path

from dandy.shared.exceptions import FileUsageError
from dandy.shared.settings import settings


def expand_user_path(file_path: str | Path) -> Path:
    """Expand a leading `~` without ever raising.

    `Path.expanduser` raises `RuntimeError` when the home directory cannot be
    resolved (a process with no `HOME`), and it probes the password database for
    every `~` it sees even when it is not a home reference. Text typed by a user
    or returned by a provider is not worth failing a turn over, so an
    unresolvable home leaves the path unexpanded.
    """
    path = Path(file_path)

    if not path.parts or not path.parts[0].startswith('~'):
        return path

    try:
        return path.expanduser()
    except (RuntimeError, KeyError, OSError):
        return path


def file_exists(file_path: Path | str) -> bool:
    return Path(file_path).exists()


def get_file_path_or_exception(file_path: str | Path) -> Path:
    path = Path(file_path)
    if path.is_file():
        return path

    base_relative = Path(settings.BASE_PATH, file_path)
    if base_relative.is_file():
        return base_relative

    message = f'File "{file_path}" does not exist'
    raise FileUsageError(message)


def get_directory_path_or_exception(dir_path: str | Path) -> Path:
    path = Path(dir_path)
    if path.is_dir():
        return path

    base_relative = Path(settings.BASE_PATH, dir_path)
    if base_relative.is_dir():
        return base_relative

    message = f'Directory "{dir_path}" does not exist'
    raise FileUsageError(message)
