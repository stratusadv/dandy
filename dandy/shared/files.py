from __future__ import annotations

import base64
from pathlib import Path
from typing import AbstractSet, Sequence
from urllib.parse import urlparse

from dandy.shared.exceptions import FileExternalError, FileUsageError
from dandy.shared.settings import settings


def append_to_file(file_path: Path | str, content: str) -> None:
    if file_exists(file_path):
        with open(file_path, 'a', encoding='utf-8') as output_file:
            output_file.write(content)

    else:
        write_to_file(file_path, content)


def clean_file_extensions(file_extensions: Sequence[str]) -> Sequence[str]:
    return [
        extension if extension[0:1] == '.' else f'.{extension}' for extension in file_extensions
    ]


def encode_file_to_base64(file_path: str | Path) -> str:
    if not Path(file_path).is_file():
        message = f'File "{file_path}" does not exist'
        raise FileUsageError(message)

    with open(file_path, 'rb') as input_file:
        return base64.b64encode(input_file.read()).decode('utf-8')


def encode_file_header_to_base64(file_path: str | Path, num_bytes: int = 18) -> str:
    """Base64-encode only the leading bytes of a file for MIME magic-header sniffing."""
    if not Path(file_path).is_file():
        message = f'File "{file_path}" does not exist'
        raise FileUsageError(message)

    with open(file_path, 'rb') as input_file:
        return base64.b64encode(input_file.read(num_bytes)).decode('utf-8')


def expand_user_path(file_path: str | Path) -> Path:
    """Expand a leading `~` without ever raising.

    `Path.expanduser` raises `RuntimeError` when the home directory cannot be
    resolved (a process with no `HOME`), and it probes the password database for
    every `~` it sees even when it is not a home reference. Text typed by a user
    or returned by a provider is not worth failing a turn over, so an
    unresolvable home leaves the path unexpanded.
    """
    path = Path(file_path)

    if not path.parts[0].startswith('~'):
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


def _walk_directory_listing(
    dir_path: Path,
    items: list[str],
    max_depth: int | None,
    extension_set: frozenset[str] | None,
    exclude_dirs: AbstractSet[str] | None,
    visited_inodes: set[tuple[int, int]],
    current_depth: int,
    max_items: int | None,
) -> None:
    if max_items is not None and len(items) >= max_items:
        return

    try:
        stat_result = dir_path.stat()
    except OSError:
        return

    if stat_result.st_ino != 0:
        inode_key = (stat_result.st_dev, stat_result.st_ino)
        if inode_key in visited_inodes:
            return
        visited_inodes.add(inode_key)

    try:
        for path in dir_path.iterdir():
            if max_items is not None and len(items) >= max_items:
                return

            is_dir = path.is_dir()

            if is_dir and exclude_dirs is not None and path.name in exclude_dirs:
                continue

            if extension_set is not None:
                if path.suffix in extension_set:
                    items.append(str(path))
            else:
                items.append(str(path))

            if is_dir and (max_depth is None or current_depth < max_depth):
                _walk_directory_listing(
                    path,
                    items,
                    max_depth,
                    extension_set,
                    exclude_dirs,
                    visited_inodes,
                    current_depth + 1,
                    max_items,
                )

    except PermissionError:
        pass


def get_directory_listing(
    dir_path: str | Path,
    max_depth: int | None = None,
    file_extensions: Sequence[str] | None = None,
    _current_depth: int = 0,
    exclude_dirs: AbstractSet[str] | None = None,
    max_items: int | None = None,
) -> list[str]:
    extension_set = (
        frozenset(clean_file_extensions(file_extensions)) if file_extensions is not None else None
    )
    items: list[str] = []
    _walk_directory_listing(
        Path(dir_path),
        items,
        max_depth,
        extension_set,
        exclude_dirs,
        set(),
        _current_depth,
        max_items,
    )
    return items


def get_file_extension_from_url_string(url: str) -> str:
    parsed_url = urlparse(url)

    return Path(parsed_url.path).suffix.lower()[1:]


def make_directory(directory_path: Path | str) -> None:
    path = Path(directory_path)
    path.mkdir(parents=True, exist_ok=True)

    if not path.is_dir():
        message = f'Failed to create directory "{directory_path}"'
        raise FileExternalError(message)


def read_from_file(file_path: Path | str, encoding: str = 'utf-8') -> str:
    resolved_path = get_file_path_or_exception(file_path=file_path)

    with open(resolved_path, encoding=encoding) as input_file:
        return input_file.read()


def remove_directory(directory_path: Path | str) -> None:
    path = Path(directory_path)
    path.rmdir()

    if path.is_dir():
        message = f'Failed to remove directory "{directory_path}"'
        raise FileExternalError(message)


def remove_file(file_path: Path | str) -> None:
    path = Path(file_path)
    path.unlink(missing_ok=True)

    if path.exists():
        message = f'Failed to remove file "{file_path}"'
        raise FileExternalError(message)


def write_to_file(file_path: Path | str, content: str) -> None:
    file_path = Path(file_path)

    make_directory(file_path.parent)

    with open(file_path, 'w', encoding='utf-8') as output_file:
        output_file.write(content)
