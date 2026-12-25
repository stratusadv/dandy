from pathlib import Path

from dandy_ide.domain.exceptions import (
    DocumentNotReadableExternalError,
    GitOperationExternalError,
    PathOutsideRootUsageError,
)
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    Explorer,
    FileGutterChanges,
    FileNode,
    GitBranch,
    GitChangeItem,
    GitCommit,
    GitStatusResult,
    ParsedDiff,
    attach_modified_times,
    build_hunk_patch,
    build_untracked_diff,
    build_untracked_gutter_changes,
    is_image_path,
    is_vector_image_path,
    parse_branch_list,
    parse_commit_log,
    parse_gutter_changes,
    parse_porcelain_status,
    parse_unified_diff,
)
from dandy_ide.domain.highlight.languages import language_for_path
from dandy_ide.domain.repositories import (
    CodeRepository,
    CodeSearchRepository,
    DocumentRepository,
    FileTreeRepository,
    ImageRepository,
)


class ExplorerService:
    def __init__(
        self,
        tree_repository: FileTreeRepository,
        document_repository: DocumentRepository,
        explorer: Explorer | None = None,
        code_repository: CodeRepository | None = None,
        image_repository: ImageRepository | None = None,
        search_repository: CodeSearchRepository | None = None,
    ) -> None:
        self._tree_repository = tree_repository
        self._document_repository = document_repository
        self._code_repository = code_repository
        self._image_repository = image_repository
        self._search_repository = search_repository
        self.explorer = explorer if explorer is not None else Explorer()
        self._active_file_signature: tuple[int, int] | None = None

    def set_code_repository(self, code_repository: CodeRepository | None) -> None:
        self._code_repository = code_repository

    def load_project(self, root_path: str, *, defer_index: bool = False) -> None:
        tree = self._tree_repository.build_tree(root_path)
        self.explorer.set_root(tree)
        files = self.explorer.all_files()
        valid_paths = {file_node.path for file_node in files}
        self.explorer.prune_recent_files(valid_paths)
        opened_recent = False
        for recent_path in list(self.explorer.recent_files):
            if self.open_file(recent_path):
                opened_recent = True
                break
        if not opened_recent:
            preferred = next(
                (
                    file_node
                    for file_node in files
                    if file_node.name.lower() in ('readme.md', 'design.md')
                ),
                None,
            )
            if preferred is not None:
                self.open_file(preferred.path)
        self.refresh_git_changes(include_index=not defer_index)

    def reset(self, root_path: str) -> None:
        self.explorer = Explorer()
        self.load_project(root_path)

    def _build_tree(
        self, root_path: str, *, expanded_paths: frozenset[str] = frozenset()
    ) -> FileNode:
        return self._tree_repository.build_tree(root_path, expanded_paths=expanded_paths)

    def _ensure_dir_loaded(self, path: str) -> None:
        node = self.explorer.find_node(path)
        if node is None or not node.is_dir or node.children_loaded:
            return
        children = self._tree_repository.load_directory(path)
        self.explorer.set_directory_children(path, tuple(children))

    def _ensure_ancestors_loaded(self, target_path: str) -> None:
        root = self.explorer.root
        if root is None or self.explorer.find_node(target_path) is not None:
            return
        root_path = Path(root.path)
        try:
            rel_parts = Path(target_path).relative_to(root_path).parts
        except ValueError:
            return
        current = root_path
        for part in rel_parts[:-1]:
            current = current / part
            self._ensure_dir_loaded(str(current))

    def refresh_tree(self) -> bool:
        if self.explorer.root is None:
            return False
        tree = self._build_tree(
            self.explorer.root.path, expanded_paths=frozenset(self.explorer.expanded)
        )
        changed = self.explorer.replace_root(tree)
        if changed:
            self.explorer.prune_recent_files(
                {file_node.path for file_node in self.explorer.all_files()}
            )
        return changed

    def refresh(self) -> None:
        if self.explorer.root is None:
            return
        selected = self.explorer.selected_file
        self.refresh_tree()
        if selected:
            self.open_file(selected, preserve_scroll=True)
        self.refresh_git_changes()

    def _tree_needs_refresh_for_changes(self, items: tuple[GitChangeItem, ...]) -> bool:
        root = self.explorer.root
        if root is None or not items:
            return False
        root_path = Path(root.path)
        known_relative: set[str] = set()
        unloaded_dirs: set[str] = set()
        stack: list[FileNode] = [root]
        while stack:
            node = stack.pop()
            if node is not root:
                try:
                    rel_node = Path(node.path).relative_to(root_path).as_posix()
                    known_relative.add(rel_node)
                    if node.is_dir and not node.children_loaded:
                        unloaded_dirs.add(rel_node)
                except ValueError:
                    pass
            if node.is_dir:
                stack.extend(node.children)
        for item in items:
            rel = item.path.strip().rstrip('/')
            if not rel:
                continue
            if item.status_code == 'D':
                if rel in known_relative:
                    return True
            elif rel not in known_relative:
                if any(rel == u or rel.startswith(u + '/') for u in unloaded_dirs):
                    continue
                return True
        return False

    def _attach_modified_times(self, items: tuple[GitChangeItem, ...]) -> tuple[GitChangeItem, ...]:
        root = self.explorer.root
        if root is None:
            return items
        return attach_modified_times(Path(root.path), items)

    def apply_status_result(self, result: GitStatusResult) -> tuple[GitChangeItem, ...]:
        self.explorer.git_changes.ahead_behind = result.ahead_behind
        self.explorer.git_changes.set_ignored_paths(
            result.ignored_paths if result.is_git_repo else ()
        )
        if result.indexed_files is not None:
            self.explorer.set_indexed_files(result.indexed_files)
        return self._apply_change_items(result.changes, is_git_repo=result.is_git_repo)

    def _apply_change_items(
        self, items: tuple[GitChangeItem, ...], *, is_git_repo: bool
    ) -> tuple[GitChangeItem, ...]:
        if not is_git_repo:
            self.explorer.git_changes.set_changes((), is_git_repo=False)
            self.explorer.git_changes.set_ignored_paths(())
            self.explorer.set_gutter_changes(FileGutterChanges())
            return ()
        previous_selected_key = self.explorer.git_changes.selected_key
        self.explorer.git_changes.set_changes(
            items, is_git_repo=True, reset_diff_scroll=not self.explorer.is_history_mode
        )
        if self._tree_needs_refresh_for_changes(items):
            self.refresh_tree()
        if self.explorer.is_changes_mode:
            same_selection = (
                previous_selected_key is not None
                and previous_selected_key == self.explorer.git_changes.selected_key
            )
            self.load_selected_change(preserve_scroll=same_selection)
        else:
            self._refresh_open_file_gutter()
        return items

    def _refresh_indexed_files_sync(self, *, is_git_repo: bool) -> None:
        indexed: tuple[str, ...] | None = None
        if is_git_repo and self._code_repository is not None:
            indexed = self._code_repository.list_files()
        if indexed is None and self.explorer.root is not None:
            indexed = self._tree_repository.list_files(self.explorer.root.path)
        if indexed is not None:
            self.explorer.set_indexed_files(indexed)

    def refresh_git_changes(self, *, include_index: bool = True) -> tuple[GitChangeItem, ...]:
        if self._code_repository is None:
            if include_index:
                self._refresh_indexed_files_sync(is_git_repo=False)
            return self._apply_change_items((), is_git_repo=False)
        porcelain_output = self._code_repository.porcelain_status()
        if porcelain_output is None:
            if include_index:
                self._refresh_indexed_files_sync(is_git_repo=False)
            return self._apply_change_items((), is_git_repo=False)
        items = self._attach_modified_times(parse_porcelain_status(porcelain_output))
        self.explorer.git_changes.ahead_behind = self._code_repository.ahead_behind()
        self.explorer.git_changes.set_ignored_paths(self._code_repository.ignored_paths())
        if include_index:
            self._refresh_indexed_files_sync(is_git_repo=True)
        return self._apply_change_items(items, is_git_repo=True)

    def refresh_branches(self) -> tuple[GitBranch, ...]:
        if self._code_repository is None:
            self.explorer.git_changes.branches = ()
            return ()
        branches = parse_branch_list(self._code_repository.list_branches())
        self.explorer.git_changes.branches = branches
        return branches

    def refresh_history(self, limit: int = 200) -> tuple[GitCommit, ...]:
        if self._code_repository is None:
            self.explorer.git_changes.set_commits(())
            return ()
        unpushed = self._code_repository.unpushed_commits()
        commits = parse_commit_log(self._code_repository.log(limit=limit), unpushed_shas=unpushed)
        self.explorer.git_changes.set_commits(commits)
        self.load_selected_commit()
        return commits

    def select_commit(self, sha: str) -> GitCommit | None:
        self.explorer.git_changes.selected_commit_sha = sha
        selected = self.explorer.git_changes.selected_commit()
        if selected is not None:
            self.load_selected_commit()
        return selected

    def move_commit_selection(self, delta: int) -> GitCommit | None:
        commits = self.explorer.git_changes.filtered_commits()
        if not commits:
            return None
        current = self.explorer.git_changes.selected_commit()
        idx = next((i for i, c in enumerate(commits) if current and c.sha == current.sha), 0)
        next_idx = max(0, min(len(commits) - 1, idx + delta))
        self.explorer.git_changes.ensure_commit_visible(next_idx)
        return self.select_commit(commits[next_idx].sha)

    def load_selected_commit(self) -> None:
        selected = self.explorer.git_changes.selected_commit()
        if selected is None or self._code_repository is None:
            self.explorer.git_changes.active_commit_header = ''
            self.explorer.git_changes.active_commit_diff = ParsedDiff()
            self.explorer.git_changes.clear_diff_selection()
            return
        try:
            header, raw_diff = self._code_repository.show_commit(selected.sha)
        except GitOperationExternalError:
            self.explorer.git_changes.active_commit_header = (
                f'{selected.short_sha} — {selected.subject}'
            )
            self.explorer.git_changes.active_commit_diff = ParsedDiff()
            self.explorer.git_changes.clear_diff_selection()
            return
        self.explorer.git_changes.active_commit_header = header
        self.explorer.git_changes.active_commit_diff = parse_unified_diff(raw_diff)
        self.explorer.git_changes.clear_diff_selection()
        self.explorer.git_changes._reset_diff_scroll()

    def build_current_hunk_patch(self) -> tuple[GitChangeItem, str] | None:
        selected = self.explorer.git_changes.selected_item()
        if selected is None or selected.scope == CHANGE_SCOPE_UNTRACKED:
            return None
        raw = self.explorer.git_changes.active_diff_raw
        hunks = self.explorer.git_changes.active_diff.hunk_indices
        if not raw or not hunks:
            return None
        current_line = int(self.explorer.git_changes.diff_scroll_offset)
        ordinal = 0
        for idx, line_no in enumerate(hunks):
            if line_no <= current_line + 2:
                ordinal = idx
        patch = build_hunk_patch(raw, ordinal)
        if not patch:
            return None
        return selected, patch

    def _refresh_open_file_gutter(self) -> None:
        selected_file = self.explorer.selected_file
        root = self.explorer.root
        if (
            selected_file is None
            or root is None
            or self.explorer.unavailable_file is not None
            or (
                self.explorer.image_preview is not None
                and not self.explorer.image_preview.has_source
            )
            or self._code_repository is None
            or not self.explorer.git_changes.is_git_repo
        ):
            self.explorer.set_gutter_changes(FileGutterChanges())
            return
        try:
            relative_path = Path(selected_file).relative_to(Path(root.path)).as_posix()
        except ValueError:
            self.explorer.set_gutter_changes(FileGutterChanges())
            return

        status_code = self.explorer.git_changes.status_by_path.get(relative_path)
        if status_code is None:
            self.explorer.set_gutter_changes(FileGutterChanges())
            return
        if status_code in ('?', 'A'):
            self.explorer.set_gutter_changes(
                build_untracked_gutter_changes(len(self.explorer.lines))
            )
            return
        try:
            raw_diff = self._code_repository.diff_head(relative_path)
        except (GitOperationExternalError, PathOutsideRootUsageError):
            self.explorer.set_gutter_changes(FileGutterChanges())
            return
        self.explorer.set_gutter_changes(parse_gutter_changes(raw_diff))

    def set_mode(self, mode: str) -> str:
        chosen_mode = self.explorer.set_mode(mode)
        if chosen_mode == EXPLORE_MODE_CHANGES:
            self.refresh_git_changes()
        elif chosen_mode == EXPLORE_MODE_HISTORY:
            self.refresh_history()
        return chosen_mode

    def toggle_mode(self) -> str:
        next_mode = EXPLORE_MODE_FILES if self.explorer.is_changes_mode else EXPLORE_MODE_CHANGES
        return self.set_mode(next_mode)

    def select_change(self, key: str) -> GitChangeItem | None:
        selected = self.explorer.git_changes.select_key(key)
        if selected is None:
            for change_item in self.explorer.git_changes.filtered_items():
                if change_item.path == key:
                    selected = self.explorer.git_changes.select_key(change_item.key)
                    break
        if selected is not None:
            self.load_selected_change()
        return selected

    def move_change_selection(self, delta: int) -> GitChangeItem | None:
        selected = self.explorer.git_changes.move_selection(delta)
        if selected is not None:
            self.load_selected_change()
        return selected

    def toggle_change_view_mode(self) -> bool:
        show_diff = self.explorer.git_changes.toggle_view_mode()
        self.load_selected_change()
        return show_diff

    def _active_displayed_diff(self) -> ParsedDiff:
        if self.explorer.is_history_mode:
            return self.explorer.git_changes.active_commit_diff
        return self.explorer.git_changes.active_diff

    def jump_hunk(self, direction: int, animated: bool = True) -> int | None:
        return self.explorer.git_changes.jump_hunk(
            direction, animated=animated, diff=self._active_displayed_diff()
        )

    def open_selected_change_in_files(self) -> bool:
        selected = self.explorer.git_changes.selected_item()
        if selected is None or self.explorer.root is None:
            return False
        full_path = str(Path(self.explorer.root.path) / selected.path)
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        return self.open_file(full_path)

    def load_selected_change(self, *, preserve_scroll: bool = False) -> None:
        selected = self.explorer.git_changes.selected_item()
        if selected is None:
            return
        full_path = (
            str(Path(self.explorer.root.path) / selected.path)
            if self.explorer.root is not None
            else selected.path
        )
        if not self.explorer.git_changes.show_diff:
            self.open_file(full_path, preserve_scroll=preserve_scroll)
            return

        language = language_for_path(selected.path)
        if selected.scope == CHANGE_SCOPE_UNTRACKED:
            try:
                file_content = self._document_repository.load(full_path)
            except (DocumentNotReadableExternalError, OSError):
                self.explorer.git_changes.show_diff_unavailable(selected.path)
                return
            self.explorer.git_changes.active_diff_raw = ''
            self.explorer.git_changes.set_diff(
                build_untracked_diff(file_content), language, preserve_scroll=preserve_scroll
            )
            return

        if self._code_repository is None:
            self.explorer.git_changes.show_diff_unavailable(selected.path)
            return

        try:
            raw_diff = self._code_repository.diff(
                path=selected.path, staged=(selected.scope == CHANGE_SCOPE_STAGED)
            )
        except (GitOperationExternalError, PathOutsideRootUsageError):
            self.explorer.git_changes.show_diff_unavailable(selected.path)
            return
        self.explorer.git_changes.active_diff_raw = raw_diff
        self.explorer.git_changes.set_diff(
            parse_unified_diff(raw_diff), language, preserve_scroll=preserve_scroll
        )

    def set_search(self, query: str) -> None:
        if self.explorer.is_history_mode:
            self.explorer.git_changes.history_search_query = query
            self.explorer.git_changes.commit_list_scroll = 0
            self.load_selected_commit()
            return
        if self.explorer.is_changes_mode:
            previous_key = self.explorer.git_changes.selected_key
            self.explorer.git_changes.set_search(query)
            if self.explorer.git_changes.selected_key != previous_key:
                self.load_selected_change()
            return
        self.explorer.set_search(query)

    def clear_search(self) -> None:
        if self.explorer.is_history_mode:
            self.explorer.git_changes.history_search_query = ''
            self.explorer.git_changes.commit_list_scroll = 0
            self.load_selected_commit()
            return
        if self.explorer.is_changes_mode:
            previous_key = self.explorer.git_changes.selected_key
            self.explorer.git_changes.clear_search()
            if self.explorer.git_changes.selected_key != previous_key:
                self.load_selected_change()
            return
        self.explorer.clear_search()

    def set_tree_width(self, width: int) -> int:
        return self.explorer.set_tree_width(width)

    def toggle_dir(self, path: str) -> None:
        if path not in self.explorer.expanded:
            self._ensure_dir_loaded(path)
        self.explorer.toggle_dir(path)

    def _record_active_file_signature(self, path: str | None) -> None:
        if not path:
            self._active_file_signature = None
            return
        self._active_file_signature = self._document_repository.stat_signature(path)

    def poll_active_file_reload(self) -> bool:
        path = self.explorer.selected_file
        if not path:
            return False
        current_sig = self._document_repository.stat_signature(path)
        if current_sig is None or current_sig == self._active_file_signature:
            return False
        if self.explorer.is_dirty:
            self.explorer.set_external_conflict(True)
            return False
        reloaded = self.open_file(path, preserve_scroll=True)
        if reloaded:
            self.explorer.reloaded_notice_remaining = 2.4
            if self.explorer.in_file_search.open and self.explorer.in_file_search.query:
                self.explorer.in_file_search.recompute(self.explorer.lines)
        return reloaded

    def begin_edit(self) -> tuple[bool, str]:
        if self.explorer.is_history_mode:
            return (False, 'Historical commits are read-only')
        if self.explorer.is_showing_diff and not self.open_selected_change_in_files():
            return (False, 'Select a file to edit')
        if not self.explorer.can_edit_viewer():
            return (False, 'This file cannot be edited in Quick Edit')
        entered = self.explorer.enter_edit_mode()
        if not entered:
            return (False, 'Unable to edit file')
        self.explorer.focus_area = 'viewer'
        self.explorer.pending_unsaved_action = None
        return (True, '')

    def save_active_file(self, *, force: bool = False) -> tuple[bool, str]:
        path = self.explorer.selected_file
        if not path:
            return (False, 'No file open')
        if not force and self._active_file_signature is not None:
            current_sig = self._document_repository.stat_signature(path)
            if current_sig is not None and current_sig != self._active_file_signature:
                self.explorer.set_external_conflict(True)
                return (False, 'File changed on disk — reload or keep yours')
        try:
            self._document_repository.save(path, self.explorer.content)
        except OSError as error:
            return (False, f'Save failed: {error}')
        self._record_active_file_signature(path)
        self.explorer.mark_viewer_saved(self.explorer.content)
        self.explorer.pending_unsaved_action = None
        if self.explorer.in_file_search.open and self.explorer.in_file_search.query:
            self.explorer.in_file_search.recompute(self.explorer.lines)
        self._refresh_open_file_gutter()
        return (True, f'Saved {Path(path).name}')

    def discard_active_edits(self) -> None:
        self.explorer.discard_viewer_edits()
        if self.explorer.in_file_search.open and self.explorer.in_file_search.query:
            self.explorer.in_file_search.recompute(self.explorer.lines)
        self._refresh_open_file_gutter()

    def reload_active_file_from_disk(self) -> bool:
        path = self.explorer.selected_file
        if not path:
            return False
        self.explorer.set_external_conflict(False)
        self.explorer.pending_unsaved_action = None
        reloaded = self.open_file(path, preserve_scroll=True)
        if reloaded:
            self.explorer.reloaded_notice_remaining = 2.4
        return reloaded

    def keep_local_edits_over_disk(self) -> None:
        path = self.explorer.selected_file
        self.explorer.set_external_conflict(False)
        if path:
            self._record_active_file_signature(path)

    def open_file(self, path: str, *, preserve_scroll: bool = False) -> bool:
        same_open_file = preserve_scroll and self.explorer.selected_file == path
        if is_image_path(path) and self._image_repository is not None:
            try:
                metadata = self._image_repository.inspect(path)
            except (DocumentNotReadableExternalError, OSError):
                self.explorer.show_unavailable(path)
                self._record_active_file_signature(path)
                return False
            source_text: str | None = None
            if is_vector_image_path(path):
                try:
                    source_text = self._document_repository.load(path)
                except (DocumentNotReadableExternalError, OSError):
                    source_text = None
            existing_preview = self.explorer.image_preview
            if (
                same_open_file
                and existing_preview is not None
                and existing_preview.width == metadata.width
                and existing_preview.height == metadata.height
                and existing_preview.file_size_bytes == metadata.file_size_bytes
                and existing_preview.format_label == metadata.format_label
                and (source_text is None or self.explorer.content == source_text)
            ):
                self._record_active_file_signature(path)
                self._refresh_open_file_gutter()
                return True
            self._ensure_ancestors_loaded(path)
            self.explorer.open_image(path, metadata, source_text=source_text)
            self._record_active_file_signature(path)
            self._refresh_open_file_gutter()
            return True

        try:
            content = self._document_repository.load(path)
        except (DocumentNotReadableExternalError, OSError):
            self.explorer.show_unavailable(path)
            self._record_active_file_signature(path)
            return False
        if same_open_file and self.explorer.image_preview is None:
            self.explorer.set_content(content, preserve_scroll=True)
        else:
            self._ensure_ancestors_loaded(path)
            self.explorer.open_file(path)
            self.explorer.set_content(content)
        self._record_active_file_signature(path)
        if self.explorer.in_file_search.open and self.explorer.in_file_search.query:
            self.explorer.in_file_search.recompute(self.explorer.lines)
        self._refresh_open_file_gutter()
        return True

    def zoom_image_in(self, reference_scale: float | None = None) -> float | None:
        preview = self.explorer.image_preview
        if preview is None:
            return None
        return preview.zoom_in(reference_scale=reference_scale)

    def zoom_image_out(self, reference_scale: float | None = None) -> float | None:
        preview = self.explorer.image_preview
        if preview is None:
            return None
        return preview.zoom_out(reference_scale=reference_scale)

    def reset_image_zoom(self, fit: bool = True) -> None:
        preview = self.explorer.image_preview
        if preview is None:
            return
        if fit:
            preview.set_fit()
        else:
            preview.set_actual_size()

    def toggle_image_fit(self) -> str | None:
        preview = self.explorer.image_preview
        if preview is None:
            return None
        return preview.toggle_fit()

    def pan_image(self, delta_x: float, delta_y: float, animated: bool = True) -> None:
        preview = self.explorer.image_preview
        if preview is None:
            return
        preview.pan(delta_x, delta_y, animated=animated)

    def cycle_image_backdrop(self) -> str | None:
        preview = self.explorer.image_preview
        if preview is None:
            return None
        return preview.cycle_backdrop()

    def toggle_image_source(self) -> bool | None:
        preview = self.explorer.image_preview
        if preview is None or not preview.has_source:
            return None
        return preview.toggle_source()

    def move_selection(self, delta: int) -> FileNode | None:
        return self.explorer.move_selection(delta)

    def activate_selected(self) -> str | None:
        if self.explorer.is_changes_mode:
            selected = self.explorer.git_changes.selected_item()
            if selected is None:
                return None
            self.load_selected_change()
            return 'change'
        node = self.explorer.selected_node()
        if node is None:
            return None
        if node.is_dir:
            if node.path not in self.explorer.expanded:
                self._ensure_dir_loaded(node.path)
            self.explorer.toggle_dir(node.path)
            return 'dir'
        self.open_file(node.path)
        return 'file'

    def expand_selected(self) -> str | None:
        node = self.explorer.selected_node()
        if node is None:
            return None
        if node.is_dir:
            if node.path not in self.explorer.expanded:
                self._ensure_dir_loaded(node.path)
                self.explorer.expand_dir(node.path)
                return 'dir'
            if node.children:
                self.explorer.select_path(node.children[0].path)
                return 'navigate'
            return None
        self.open_file(node.path)
        return 'file'

    def collapse_or_parent(self) -> bool:
        node = self.explorer.selected_node()
        if node is None:
            return False
        if node.is_dir and node.path in self.explorer.expanded:
            self.explorer.collapse_dir(node.path)
            return True
        parent = self.explorer.parent_of(node.path)
        if parent is not None:
            self.explorer.select_path(parent.path)
            return True
        return False

    def scroll_tree(self, delta: float, *, animated: bool = False) -> None:
        if self.explorer.is_history_mode:
            self.explorer.git_changes.scroll_commit_list(delta, animated=animated)
            return
        if self.explorer.is_changes_mode:
            self.explorer.git_changes.scroll_list(delta, animated=animated)
            return
        self.explorer.scroll_tree(delta, animated=animated)

    def scroll_recent_files(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        self.explorer.scroll_recent_files(delta, visible_count=visible_count, animated=animated)

    def scroll_recent_changes(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        self.explorer.scroll_recent_changes(delta, visible_count=visible_count, animated=animated)

    def scroll_compact_recent(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        self.explorer.scroll_compact_recent(delta, visible_count=visible_count, animated=animated)

    def scroll_content(self, delta: float, animated: bool = True) -> None:
        if self.explorer.is_showing_diff:
            self.explorer.git_changes.scroll_diff(
                delta, animated=animated, diff=self._active_displayed_diff()
            )
            return
        self.explorer.scroll_content(delta, animated=animated)

    def scroll_horizontal(
        self, delta: float, animated: bool = True, visible_columns: int = 0
    ) -> None:
        if self.explorer.is_showing_diff:
            self.explorer.git_changes.scroll_diff_horizontal(
                delta,
                animated=animated,
                visible_columns=visible_columns,
                diff=self._active_displayed_diff(),
            )
            return
        self.explorer.scroll_horizontal(delta, animated=animated, visible_columns=visible_columns)

    def jump_to(self, line: float, animated: bool = True) -> None:
        if self.explorer.is_showing_diff:
            self.explorer.git_changes.jump_diff_to(
                line, animated=animated, diff=self._active_displayed_diff()
            )
            return
        self.explorer.jump_to(line, animated=animated)

    def jump_horizontal(
        self, column: float, animated: bool = True, visible_columns: int = 0
    ) -> None:
        if self.explorer.is_showing_diff:
            self.explorer.git_changes.jump_diff_horizontal(
                column,
                animated=animated,
                visible_columns=visible_columns,
                diff=self._active_displayed_diff(),
            )
            return
        self.explorer.jump_horizontal(column, animated=animated, visible_columns=visible_columns)

    def jump_end(self, animated: bool = True) -> None:
        if self.explorer.is_showing_diff:
            self.explorer.git_changes.jump_diff_end(
                animated=animated, diff=self._active_displayed_diff()
            )
            return
        self.explorer.jump_end(animated=animated)

    def tick(self, dt: float, animated: bool = True) -> None:
        self.explorer.tick(dt, animated=animated)
        if self.explorer.reloaded_notice_remaining > 0.0:
            self.explorer.reloaded_notice_remaining = max(
                0.0, self.explorer.reloaded_notice_remaining - max(0.0, dt)
            )

    def _jump_to_match_line(self, line_index: int) -> None:
        target = max(0, line_index - 3)
        self.explorer.jump_to(target, animated=True)
        self.explorer.select_viewer_line(line_index, extend=False)

    def open_in_file_find(self) -> None:
        self.explorer.goto_line.close()
        self.explorer.in_file_search.open = True
        self.explorer.in_file_search.recompute(self.explorer.lines)

    def close_in_file_find(self) -> None:
        self.explorer.in_file_search.close()

    def set_in_file_find_query(self, query: str) -> None:
        match = self.explorer.in_file_search.set_query(query, self.explorer.lines)
        if match is not None:
            self._jump_to_match_line(match.line_index)

    def toggle_in_file_find_case(self) -> None:
        match = self.explorer.in_file_search.toggle_case_sensitive(self.explorer.lines)
        if match is not None:
            self._jump_to_match_line(match.line_index)

    def step_in_file_find(self, delta: int) -> bool:
        match = self.explorer.in_file_search.step(delta)
        if match is None:
            return False
        self._jump_to_match_line(match.line_index)
        return True

    def open_goto_line(self) -> None:
        self.explorer.in_file_search.close()
        self.explorer.goto_line.open = True
        self.explorer.goto_line.query = ''

    def close_goto_line(self) -> None:
        self.explorer.goto_line.close()

    def submit_goto_line(self, raw_value: str) -> int | None:
        cleaned = raw_value.strip().lstrip(':')
        if not cleaned or not cleaned.isdigit():
            return None
        total = len(self.explorer.lines)
        if total == 0:
            return None
        one_based = max(1, min(int(cleaned), total))
        line_index = one_based - 1
        self._jump_to_match_line(line_index)
        self.explorer.goto_line.close()
        return one_based

    def open_repo_search(self) -> None:
        self.explorer.repo_search.open = True
        if self.explorer.repo_search.query:
            self.set_repo_search_query(self.explorer.repo_search.query)

    def close_repo_search(self) -> None:
        self.explorer.repo_search.close()

    def set_repo_search_query(self, query: str) -> None:
        state = self.explorer.repo_search
        root = self.explorer.root
        if not query or root is None or self._search_repository is None:
            state.set_results(query, ())
            return
        result = self._search_repository.search(
            root.path, query, case_sensitive=state.case_sensitive
        )
        state.set_results(
            query, result.matches, files_searched=result.files_searched, truncated=result.truncated
        )

    def toggle_repo_search_case(self) -> None:
        self.explorer.repo_search.case_sensitive = not self.explorer.repo_search.case_sensitive
        self.set_repo_search_query(self.explorer.repo_search.query)

    def move_repo_search(self, delta: int, *, visible_rows: int = 10) -> None:
        self.explorer.repo_search.move(delta, visible_rows=visible_rows)

    def activate_repo_search_match(self, index: int | None = None) -> bool:
        state = self.explorer.repo_search
        match = state.select_index(index) if index is not None else state.selected_match
        if match is None:
            return False
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        opened = self.open_file(match.path)
        if opened:
            self.explorer.select_path(match.path)
            self._jump_to_match_line(max(0, match.line_number - 1))
            self.explorer.focus_area = 'viewer'
        state.close()
        return opened
