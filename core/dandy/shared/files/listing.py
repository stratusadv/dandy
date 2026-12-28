"""Walking a directory tree into a flat listing."""

from __future__ import annotations

from pathlib import Path
from typing import AbstractSet, Sequence


def clean_file_extensions(file_extensions: Sequence[str]) -> Sequence[str]:
    return [
        extension if extension[0:1] == '.' else f'.{extension}' for extension in file_extensions
    ]


def _should_include_entry(path: Path, extension_set: frozenset[str] | None) -> bool:
    return extension_set is None or path.suffix in extension_set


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

            if path.is_symlink():
                continue

            is_dir = path.is_dir()

            if is_dir and exclude_dirs is not None and path.name in exclude_dirs:
                continue

            if _should_include_entry(path, extension_set):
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
