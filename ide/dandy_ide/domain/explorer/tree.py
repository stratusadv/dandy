from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import TYPE_CHECKING

from dandy_ide.domain.animation import SmoothScroll

if TYPE_CHECKING:
    from collections.abc import Iterable

DEFAULT_TREE_WIDTH = 260
MIN_TREE_WIDTH = 160
MAX_TREE_WIDTH = 540
MAX_FILTERED_INDEX_MATCHES = 500


@dataclass
class _FilteredTreeEntry:
    is_dir: bool
    children: dict[str, _FilteredTreeEntry] = field(default_factory=dict)


FILE_ICON_BY_SUFFIX: dict[str, str] = {
    '.py': 'python',
    '.pyi': 'python',
    '.js': 'javascript',
    '.mjs': 'javascript',
    '.jsx': 'javascript',
    '.ts': 'typescript',
    '.tsx': 'typescript',
    '.json': 'json',
    '.md': 'markdown',
    '.markdown': 'markdown',
    '.mdx': 'markdown',
    '.pmd': 'markdown',
    '.toml': 'config',
    '.yaml': 'config',
    '.yml': 'config',
    '.ini': 'config',
    '.cfg': 'config',
    '.env': 'config',
    '.sh': 'shell',
    '.bash': 'shell',
    '.zsh': 'shell',
    '.html': 'html',
    '.htm': 'html',
    '.css': 'css',
    '.scss': 'css',
    '.sql': 'sql',
    '.c': 'clike',
    '.h': 'clike',
    '.cpp': 'clike',
    '.rs': 'rust',
    '.go': 'go',
    '.png': 'image',
    '.jpg': 'image',
    '.jpeg': 'image',
    '.svg': 'image',
    '.webp': 'image',
    '.gif': 'image',
    '.bmp': 'image',
    '.ico': 'image',
    '.tif': 'image',
    '.tiff': 'image',
    '.tga': 'image',
    '.txt': 'text',
    '.just': 'shell',
    '.dockerfile': 'config',
    '.containerfile': 'config',
}

FILE_ICON_BY_NAME: dict[str, str] = {
    'justfile': 'shell',
    '.justfile': 'shell',
    'makefile': 'shell',
    'dockerfile': 'config',
    'containerfile': 'config',
    '.gitignore': 'git',
}


def file_icon_kind(name: str, is_dir: bool) -> str:
    if is_dir:
        return 'dir'
    lower = name.lower()
    if lower in FILE_ICON_BY_NAME:
        return FILE_ICON_BY_NAME[lower]
    if lower.startswith(('dockerfile.', 'containerfile.')):
        return 'config'
    if lower.startswith(('justfile.', '.justfile.')):
        return 'shell'
    dot_index = lower.rfind('.')
    suffix = lower[dot_index:] if dot_index > 0 else ''
    return FILE_ICON_BY_SUFFIX.get(suffix, 'file')


@dataclass(frozen=True)
class FileNode:
    name: str
    path: str
    is_dir: bool
    children: tuple[FileNode, ...] = ()
    children_loaded: bool = True

    @property
    def icon_kind(self) -> str:
        return file_icon_kind(self.name, self.is_dir)


class FileTree:
    def __init__(self, tree_width: int = DEFAULT_TREE_WIDTH) -> None:
        self.root: FileNode | None = None
        self.expanded: set[str] = set()
        self._tree_scroll = SmoothScroll()
        self.selected_path: str | None = None
        self.search_query: str = ''
        self.tree_width: int = self._clamp_width(tree_width)
        self._indexed_files: tuple[str, ...] = ()
        self._indexed_files_lower: tuple[str, ...] = ()
        self._indexed_version: int = 0
        self._expanded_version: int = 0
        self._visible_cache_key: tuple[int, str, int, int] | None = None
        self._visible_cache_rows: list[tuple[FileNode, int]] = []

    @staticmethod
    def _clamp_width(width: int) -> int:
        return max(MIN_TREE_WIDTH, min(int(width), MAX_TREE_WIDTH))

    def _invalidate_visible_cache(self) -> None:
        self._visible_cache_key = None

    def set_tree_width(self, width: int) -> int:
        self.tree_width = self._clamp_width(width)
        return self.tree_width

    def set_root(self, root: FileNode | None) -> None:
        previous_path = self.root.path if self.root is not None else None
        self.root = root
        self.expanded = set()
        self._expanded_version += 1
        self.tree_scroll = 0
        self.search_query = ''
        if root is None or (previous_path is not None and previous_path != root.path):
            self._indexed_files = ()
            self._indexed_files_lower = ()
            self._indexed_version += 1
        if root is not None:
            self.expanded.add(root.path)
            self.selected_path = root.children[0].path if root.children else None
        else:
            self.selected_path = None
        self._invalidate_visible_cache()

    @property
    def indexed_files(self) -> tuple[str, ...]:
        return self._indexed_files

    def set_indexed_files(self, relative_paths: Iterable[str]) -> None:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw_path in relative_paths:
            cleaned = str(raw_path).replace('\\', '/').strip().strip('/')
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            normalized.append(cleaned)
        new_tuple = tuple(normalized)
        if new_tuple == self._indexed_files:
            return
        self._indexed_files = new_tuple
        self._indexed_files_lower = tuple(path.lower() for path in new_tuple)
        self._indexed_version += 1
        if self.search_query.strip():
            self._invalidate_visible_cache()

    def replace_root(self, root: FileNode | None) -> bool:
        if root == self.root:
            return False
        previous_expanded = set(self.expanded)
        previous_selected = self.selected_path
        previous_scroll = self.tree_scroll
        previous_query = self.search_query
        self.root = root
        if root is None:
            self.expanded = set()
            self._expanded_version += 1
            self.tree_scroll = 0
            self.selected_path = None
            self.search_query = ''
            self._invalidate_visible_cache()
            return True
        valid_paths: set[str] = set()
        valid_dirs: set[str] = set()
        stack: list[FileNode] = [root]
        while stack:
            node = stack.pop()
            valid_paths.add(node.path)
            if node.is_dir:
                valid_dirs.add(node.path)
                stack.extend(node.children)
        self.expanded = (previous_expanded & valid_dirs) | {root.path}
        self._expanded_version += 1
        self.search_query = previous_query
        self._invalidate_visible_cache()
        rows = self.visible_rows()
        if previous_selected is not None and previous_selected in valid_paths:
            self.selected_path = previous_selected
        elif rows:
            self.selected_path = rows[0][0].path
        else:
            self.selected_path = None
        max_scroll = max(0, len(rows) - 1)
        self.tree_scroll = max(0, min(previous_scroll, max_scroll))
        return True

    def find_node(self, target_path: str) -> FileNode | None:
        if self.root is None:
            return None
        return self._find_node(self.root, target_path)

    def _find_node(self, node: FileNode, target_path: str) -> FileNode | None:
        if node.path == target_path:
            return node
        if not node.is_dir:
            return None
        for child in node.children:
            found = self._find_node(child, target_path)
            if found is not None:
                return found
        return None

    def set_directory_children(self, dir_path: str, children: tuple[FileNode, ...]) -> bool:
        if self.root is None:
            return False
        updated, changed = self._replace_dir_children(self.root, dir_path, children)
        if not changed:
            return False
        self.root = updated
        self._invalidate_visible_cache()
        return True

    def _replace_dir_children(
        self, node: FileNode, dir_path: str, children: tuple[FileNode, ...]
    ) -> tuple[FileNode, bool]:
        if node.path == dir_path:
            if not node.is_dir:
                return node, False
            if node.children_loaded and node.children == children:
                return node, False
            return (
                FileNode(
                    name=node.name,
                    path=node.path,
                    is_dir=True,
                    children=children,
                    children_loaded=True,
                ),
                True,
            )
        if not node.is_dir or not node.children:
            return node, False
        new_children: list[FileNode] = []
        any_changed = False
        for child in node.children:
            if not any_changed:
                replaced, child_changed = self._replace_dir_children(child, dir_path, children)
                new_children.append(replaced)
                if child_changed:
                    any_changed = True
            else:
                new_children.append(child)
        if not any_changed:
            return node, False
        return (
            FileNode(
                name=node.name,
                path=node.path,
                is_dir=True,
                children=tuple(new_children),
                children_loaded=node.children_loaded,
            ),
            True,
        )

    def set_search(self, query: str) -> None:
        self.search_query = query
        self.tree_scroll = 0
        self._invalidate_visible_cache()
        rows = self.visible_rows()
        if rows:
            if query.strip():
                needle = query.strip().lower()
                for node, _ in rows:
                    if not node.is_dir and needle in node.name.lower():
                        self.selected_path = node.path
                        return
            if not any(node.path == self.selected_path for node, _ in rows):
                self.selected_path = rows[0][0].path

    def clear_search(self) -> None:
        self.set_search('')

    def toggle_dir(self, path: str) -> None:
        if path in self.expanded:
            self.expanded.discard(path)
        else:
            self.expanded.add(path)
        self._expanded_version += 1
        self._invalidate_visible_cache()

    def expand_dir(self, path: str) -> None:
        if path not in self.expanded:
            self.expanded.add(path)
            self._expanded_version += 1
            self._invalidate_visible_cache()

    def collapse_dir(self, path: str) -> None:
        if path in self.expanded:
            self.expanded.discard(path)
            self._expanded_version += 1
            self._invalidate_visible_cache()

    def visible_rows(self) -> list[tuple[FileNode, int]]:
        if self.root is None:
            return []
        cache_key = (
            id(self.root),
            self.search_query,
            self._expanded_version,
            self._indexed_version if self.search_query.strip() else 0,
        )
        if self._visible_cache_key == cache_key:
            return self._visible_cache_rows
        query = self.search_query.strip().lower()
        rows: list[tuple[FileNode, int]] = []
        if query:
            if self._indexed_files:
                rows = self._collect_filtered_from_index(query)
            else:
                for child in self.root.children:
                    self._collect_filtered(child, 0, query, rows)
        else:
            for child in self.root.children:
                self._collect(child, 0, rows)
        self._visible_cache_key = cache_key
        self._visible_cache_rows = rows
        return rows

    def searchable_files(self) -> list[FileNode]:
        if self.root is None:
            return []
        if not self._indexed_files:
            return self.all_files()
        root_prefix = self.root.path.rstrip('/\\') + os.sep
        seen_paths: set[str] = set()
        results: list[FileNode] = []
        for rel in self._indexed_files:
            os_rel = rel if os.sep == '/' else rel.replace('/', os.sep)
            full_path = root_prefix + os_rel
            if full_path in seen_paths:
                continue
            seen_paths.add(full_path)
            name = rel.rsplit('/', 1)[-1]
            results.append(FileNode(name=name, path=full_path, is_dir=False))
        for loaded_file in self.all_files():
            if loaded_file.path not in seen_paths:
                seen_paths.add(loaded_file.path)
                results.append(loaded_file)
        return results

    def _insert_filtered_path(
        self, tree_dirs: dict[str, _FilteredTreeEntry], rel_posix: str, *, is_dir: bool
    ) -> None:
        parts = [part for part in rel_posix.split('/') if part]
        if not parts:
            return
        branch = tree_dirs
        for part in parts[:-1]:
            entry = branch.get(part)
            if entry is None:
                entry = _FilteredTreeEntry(is_dir=True)
                branch[part] = entry
            else:
                entry.is_dir = True
            branch = entry.children
        leaf = parts[-1]
        if is_dir:
            entry = branch.get(leaf)
            if entry is None:
                branch[leaf] = _FilteredTreeEntry(is_dir=True)
            else:
                entry.is_dir = True
        elif leaf not in branch:
            branch[leaf] = _FilteredTreeEntry(is_dir=False)

    def _select_index_matches(self, query: str) -> list[str]:
        # measured: bounding broad single/short-token index matches prevents building 15k+ tree
        # nodes per keystroke on large repositories while prioritizing filename matches first.
        filename_matches: list[str] = []
        path_matches: list[str] = []
        for rel, rel_lower in zip(self._indexed_files, self._indexed_files_lower, strict=True):
            if query not in rel_lower:
                continue
            slash_index = rel_lower.rfind('/')
            if query in rel_lower[slash_index + 1 :]:
                filename_matches.append(rel)
                if len(filename_matches) >= MAX_FILTERED_INDEX_MATCHES:
                    break
            elif len(path_matches) < MAX_FILTERED_INDEX_MATCHES:
                path_matches.append(rel)
        remaining_budget = MAX_FILTERED_INDEX_MATCHES - len(filename_matches)
        if remaining_budget > 0 and path_matches:
            return filename_matches + path_matches[:remaining_budget]
        return filename_matches

    def _flatten_filtered_tree(
        self,
        branch: dict[str, _FilteredTreeEntry],
        root_prefix: str,
        rel_prefix: str,
        depth: int,
        rows: list[tuple[FileNode, int]],
    ) -> None:
        ordered = sorted(branch.items(), key=lambda item: (not item[1].is_dir, item[0].lower()))
        for name, entry in ordered:
            rel_here = f'{rel_prefix}/{name}' if rel_prefix else name
            os_rel = rel_here if os.sep == '/' else rel_here.replace('/', os.sep)
            full_path = root_prefix + os_rel
            rows.append((FileNode(name=name, path=full_path, is_dir=entry.is_dir), depth))
            if entry.is_dir:
                self._flatten_filtered_tree(entry.children, root_prefix, rel_here, depth + 1, rows)

    def _collect_filtered_from_index(self, query: str) -> list[tuple[FileNode, int]]:
        assert self.root is not None
        root_path: Path | None = None
        root_trimmed = self.root.path.rstrip('/\\')
        root_prefix = root_trimmed + os.sep
        alt_root_prefix = (root_trimmed + '/') if os.sep != '/' else ''
        tree_dirs: dict[str, _FilteredTreeEntry] = {}

        selected_matches = self._select_index_matches(query)
        for rel in selected_matches:
            self._insert_filtered_path(tree_dirs, rel, is_dir=False)

        if len(selected_matches) < MAX_FILTERED_INDEX_MATCHES:
            loaded_rows: list[tuple[FileNode, int]] = []
            for child in self.root.children:
                self._collect_filtered(child, 0, query, loaded_rows)
            for node, _depth in loaded_rows:
                node_path = node.path
                if node_path.startswith(root_prefix):
                    rel_node = node_path[len(root_prefix) :]
                    if os.sep != '/':
                        rel_node = rel_node.replace(os.sep, '/')
                elif alt_root_prefix and node_path.startswith(alt_root_prefix):
                    rel_node = node_path[len(alt_root_prefix) :]
                else:
                    if root_path is None:
                        root_path = Path(self.root.path)
                    try:
                        rel_node = Path(node_path).relative_to(root_path).as_posix()
                    except ValueError:
                        continue
                self._insert_filtered_path(tree_dirs, rel_node, is_dir=node.is_dir)

        rows: list[tuple[FileNode, int]] = []
        self._flatten_filtered_tree(tree_dirs, root_prefix, '', 0, rows)
        return rows

    def all_files(self) -> list[FileNode]:
        if self.root is None:
            return []
        files: list[FileNode] = []
        self._collect_files(self.root, files)
        return files

    def _collect_files(self, node: FileNode, files: list[FileNode]) -> None:
        if not node.is_dir:
            files.append(node)
        for child in node.children:
            self._collect_files(child, files)

    def _collect(self, node: FileNode, depth: int, rows: list[tuple[FileNode, int]]) -> None:
        rows.append((node, depth))
        if node.is_dir and node.path in self.expanded:
            for child in node.children:
                self._collect(child, depth + 1, rows)

    def _collect_filtered(
        self, node: FileNode, depth: int, query: str, rows: list[tuple[FileNode, int]]
    ) -> bool:
        self_match = query in node.name.lower() or query in node.path.lower()
        child_rows: list[tuple[FileNode, int]] = []
        any_child_match = False
        if node.is_dir:
            for child in node.children:
                if self._collect_filtered(child, depth + 1, query, child_rows):
                    any_child_match = True
        if self_match or any_child_match:
            rows.append((node, depth))
            rows.extend(child_rows)
            return True
        return False

    def selected_node(self) -> FileNode | None:
        rows = self.visible_rows()
        if not rows:
            return None
        for node, _ in rows:
            if node.path == self.selected_path:
                return node
        return rows[0][0]

    def move_selection(self, delta: int) -> FileNode | None:
        rows = self.visible_rows()
        if not rows:
            self.selected_path = None
            return None
        index = 0
        for row_index, (node, _) in enumerate(rows):
            if node.path == self.selected_path:
                index = row_index
                break
        new_index = max(0, min(index + delta, len(rows) - 1))
        chosen = rows[new_index][0]
        self.selected_path = chosen.path
        self.tree_scroll = min(self.tree_scroll, new_index)
        return chosen

    def parent_of(self, target_path: str) -> FileNode | None:
        if self.root is None:
            return None
        parent = self._find_parent(self.root, target_path)
        if parent is self.root:
            return None
        return parent

    def _find_parent(self, node: FileNode, target_path: str) -> FileNode | None:
        for child in node.children:
            if child.path == target_path:
                return node
            found = self._find_parent(child, target_path)
            if found is not None:
                return found
        return None

    def expand_ancestors(self, target_path: str) -> None:
        if self.root is None:
            return
        if self._expand_path_to(self.root, target_path):
            self._expanded_version += 1
            self._invalidate_visible_cache()

    def _expand_path_to(self, node: FileNode, target_path: str) -> bool:
        if node.path == target_path:
            return True
        if not node.is_dir:
            return False
        for child in node.children:
            if self._expand_path_to(child, target_path):
                self.expanded.add(node.path)
                return True
        return False

    @property
    def tree_scroll(self) -> int:
        return self._tree_scroll.int_value

    @tree_scroll.setter
    def tree_scroll(self, value: float) -> None:
        self._tree_scroll.snap(value)

    @property
    def is_animating(self) -> bool:
        return self._tree_scroll.is_animating

    def tick(self, dt: float, animated: bool = True) -> None:
        self._tree_scroll.tick(dt, animated=animated)

    def scroll_tree(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        row_count = len(self.visible_rows())
        if visible_count is not None and visible_count > 0:
            maximum = max(0, row_count - visible_count)
        else:
            maximum = max(0, row_count - 1)
        self._tree_scroll.scroll_by(delta, max_scroll=float(maximum), animated=animated)
