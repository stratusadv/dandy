"""Creating and removing directories."""

from __future__ import annotations

from pathlib import Path

from dandy.shared.exceptions import FileExternalError


def make_directory(directory_path: Path | str) -> None:
    path = Path(directory_path)
    path.mkdir(parents=True, exist_ok=True)

    if not path.is_dir():
        message = f'Failed to create directory "{directory_path}"'
        raise FileExternalError(message)


def remove_directory(directory_path: Path | str) -> None:
    path = Path(directory_path)
    path.rmdir()

    if path.is_dir():
        message = f'Failed to remove directory "{directory_path}"'
        raise FileExternalError(message)
