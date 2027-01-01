from collections.abc import Collection
import os
from pathlib import Path

from dandy_ide.domain.explorer import FileNode

SHALLOW_DIRECTORIES = {
    '.git',
    '.venv',
    'venv',
    '__pycache__',
    'node_modules',
    '.idea',
    '.pytest_cache',
    '.mypy_cache',
    '.ruff_cache',
    '.hypothesis',
    '.import_linter_cache',
    '.tox',
    '.nox',
    'htmlcov',
    '.next',
    '.nuxt',
    '.turbo',
}
SHALLOW_DIR_SUFFIXES = ('.egg-info',)
MAX_DEPTH = 6
LAZY_LOAD_DEPTH = 2
DEFAULT_INITIAL_DEPTH = LAZY_LOAD_DEPTH


def _dir_identity(directory: str) -> tuple[int, int] | None:
    try:
        stat_result = Path(directory).stat()
    except OSError:
        return None
    return (stat_result.st_dev, stat_result.st_ino)


def _ancestor_identities(directory: str) -> frozenset[tuple[int, int]]:
    identities: set[tuple[int, int]] = set()
    current = Path(directory).resolve()
    while True:
        identity = _dir_identity(str(current))
        if identity is not None:
            identities.add(identity)
        parent = current.parent
        if parent == current:
            break
        current = parent
    return frozenset(identities)


def _is_expanded_or_ancestor(directory: str, expanded_paths: frozenset[str]) -> bool:
    if not expanded_paths:
        return False
    if directory in expanded_paths:
        return True
    prefix = directory.rstrip(os.sep) + os.sep
    return any(expanded.startswith(prefix) for expanded in expanded_paths)


def list_project_files(root_path: str) -> tuple[str, ...]:
    """Cycle-safe, unbounded-depth relative POSIX file list for non-git projects."""
    normalized = os.fspath(root_path)
    if not normalized or not Path(normalized).is_dir():
        return ()
    root_identity = _dir_identity(normalized)
    initial_ancestors = frozenset({root_identity}) if root_identity is not None else frozenset()
    collected: list[str] = []

    def _walk(directory: str, rel_prefix: str, ancestors: frozenset[tuple[int, int]]) -> None:
        try:
            with os.scandir(directory) as iterator:
                entries = list(iterator)
        except OSError:
            return
        entries.sort(key=lambda item: item.name.lower())
        for entry in entries:
            name = entry.name
            rel_here = f'{rel_prefix}/{name}' if rel_prefix else name
            try:
                if entry.is_symlink():
                    resolved_target = Path(entry.path).resolve()
                    if not resolved_target.is_relative_to(Path(normalized).resolve()):
                        continue
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if name in SHALLOW_DIRECTORIES or name.endswith(SHALLOW_DIR_SUFFIXES):
                    continue
                child_identity = _dir_identity(entry.path)
                if child_identity is not None and child_identity in ancestors:
                    continue
                next_ancestors = (
                    ancestors | {child_identity} if child_identity is not None else ancestors
                )
                _walk(entry.path, rel_here, next_ancestors)
            else:
                collected.append(rel_here)

    _walk(normalized, '', initial_ancestors)
    return tuple(collected)


class DiskFileTreeRepository:
    def __init__(self, max_depth: int = DEFAULT_INITIAL_DEPTH) -> None:
        self.max_depth = max_depth

    def build_tree(self, path: str, *, expanded_paths: Collection[str] = ()) -> FileNode:
        normalized = os.fspath(path)
        name = Path(normalized.rstrip(os.sep)).name or normalized
        expanded_set = frozenset(expanded_paths)
        root_identity = _dir_identity(normalized)
        ancestors = frozenset({root_identity}) if root_identity is not None else frozenset()
        return self._build(normalized, name, 0, ancestors=ancestors, expanded_paths=expanded_set)

    def load_directory(
        self, directory: str, *, depth_limit: int = LAZY_LOAD_DEPTH
    ) -> tuple[FileNode, ...]:
        normalized = os.fspath(directory)
        ancestors = _ancestor_identities(normalized)
        base_name = Path(normalized.rstrip(os.sep)).name
        if base_name in SHALLOW_DIRECTORIES or base_name.endswith(SHALLOW_DIR_SUFFIXES):
            limit = 1
        else:
            limit = max(1, int(depth_limit))
        node = self._build_lazy(normalized, base_name or normalized, 0, limit, ancestors)
        return node.children

    def list_files(self, path: str) -> tuple[str, ...]:
        return list_project_files(path)

    def _build(
        self,
        directory: str,
        directory_name: str,
        depth: int,
        *,
        ancestors: frozenset[tuple[int, int]],
        expanded_paths: frozenset[str],
    ) -> FileNode:
        should_descend = depth < self.max_depth or _is_expanded_or_ancestor(
            directory, expanded_paths
        )
        if not should_descend:
            return FileNode(
                name=directory_name, path=directory, is_dir=True, children=(), children_loaded=False
            )
        children: list[FileNode] = []
        next_depth = depth + 1
        for entry_name, entry_path, entry_is_dir, entry_identity in self._sorted_entries(directory):
            if entry_is_dir:
                is_shallow = entry_name in SHALLOW_DIRECTORIES or entry_name.endswith(
                    SHALLOW_DIR_SUFFIXES
                )
                if entry_identity is not None and entry_identity in ancestors:
                    # verified-live: symlink loops back to an ancestor would recurse infinitely.
                    children.append(
                        FileNode(
                            name=entry_name,
                            path=entry_path,
                            is_dir=True,
                            children=(),
                            children_loaded=True,
                        )
                    )
                    continue
                if is_shallow and not _is_expanded_or_ancestor(entry_path, expanded_paths):
                    children.append(
                        FileNode(
                            name=entry_name,
                            path=entry_path,
                            is_dir=True,
                            children=(),
                            children_loaded=False,
                        )
                    )
                    continue
                if next_depth >= self.max_depth and not _is_expanded_or_ancestor(
                    entry_path, expanded_paths
                ):
                    children.append(
                        FileNode(
                            name=entry_name,
                            path=entry_path,
                            is_dir=True,
                            children=(),
                            children_loaded=False,
                        )
                    )
                    continue
                next_ancestors = (
                    ancestors | {entry_identity} if entry_identity is not None else ancestors
                )
                children.append(
                    self._build(
                        entry_path,
                        entry_name,
                        next_depth,
                        ancestors=next_ancestors,
                        expanded_paths=expanded_paths,
                    )
                )
            else:
                children.append(FileNode(name=entry_name, path=entry_path, is_dir=False))
        return FileNode(
            name=directory_name,
            path=directory,
            is_dir=True,
            children=tuple(children),
            children_loaded=True,
        )

    def _build_lazy(
        self,
        directory: str,
        directory_name: str,
        depth: int,
        depth_limit: int,
        ancestors: frozenset[tuple[int, int]],
    ) -> FileNode:
        if depth >= depth_limit:
            return FileNode(
                name=directory_name, path=directory, is_dir=True, children=(), children_loaded=False
            )
        children: list[FileNode] = []
        for entry_name, entry_path, entry_is_dir, entry_identity in self._sorted_entries(directory):
            if entry_is_dir:
                if entry_identity is not None and entry_identity in ancestors:
                    children.append(
                        FileNode(
                            name=entry_name,
                            path=entry_path,
                            is_dir=True,
                            children=(),
                            children_loaded=True,
                        )
                    )
                    continue
                is_shallow = entry_name in SHALLOW_DIRECTORIES or entry_name.endswith(
                    SHALLOW_DIR_SUFFIXES
                )
                if is_shallow:
                    children.append(
                        FileNode(
                            name=entry_name,
                            path=entry_path,
                            is_dir=True,
                            children=(),
                            children_loaded=False,
                        )
                    )
                    continue
                next_ancestors = (
                    ancestors | {entry_identity} if entry_identity is not None else ancestors
                )
                children.append(
                    self._build_lazy(entry_path, entry_name, depth + 1, depth_limit, next_ancestors)
                )
            else:
                children.append(FileNode(name=entry_name, path=entry_path, is_dir=False))
        return FileNode(
            name=directory_name,
            path=directory,
            is_dir=True,
            children=tuple(children),
            children_loaded=True,
        )

    def _sorted_entries(
        self, directory: str
    ) -> list[tuple[str, str, bool, tuple[int, int] | None]]:
        entries: list[tuple[str, str, bool, tuple[int, int] | None]] = []
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    try:
                        entry_is_dir = entry.is_dir()
                    except OSError:
                        entry_is_dir = False
                    identity: tuple[int, int] | None = None
                    if entry_is_dir:
                        try:
                            stat_result = entry.stat(follow_symlinks=True)
                            identity = (stat_result.st_dev, stat_result.st_ino)
                        except OSError:
                            identity = None
                    entries.append((entry.name, entry.path, entry_is_dir, identity))
        except OSError:
            return []
        entries.sort(key=lambda item: (not item[2], item[0].lower()))
        return entries
