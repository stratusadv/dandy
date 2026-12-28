import os
from pathlib import Path

from dandy_ide.domain.exceptions import (
    DocumentNotReadableExternalError,
    GitOperationExternalError,
    PathOutsideRootUsageError,
)
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    DEFAULT_HISTORY_LIMIT,
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    MARKDOWN_VIEW_READ,
    MARKDOWN_VIEW_SOURCE,
    Explorer,
    FileGutterChanges,
    FileNode,
    GitBranch,
    GitChangeItem,
    GitCommit,
    GitRepoState,
    GitStash,
    GitStatusResult,
    GutterHunk,
    ParsedDiff,
    attach_modified_times,
    build_hunk_patch,
    build_selected_lines_patch,
    build_untracked_diff,
    build_untracked_gutter_changes,
    is_image_path,
    is_vector_image_path,
    parse_branch_list,
    parse_commit_files_summary,
    parse_commit_log,
    parse_gutter_changes,
    parse_porcelain_status,
    parse_stash_list,
    parse_unified_diff,
    source_line_for_diff_index,
    split_multi_file_diff,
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

    def load_project(
        self, root_path: str, *, defer_index: bool = False, defer_git: bool = False
    ) -> None:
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
        if not defer_git:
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
        root_str = root.path.rstrip('/\\')
        prefix = root_str + os.sep
        prefix_len = len(prefix)
        alt_sep = os.altsep
        root_path: Path | None = None
        known_relative: set[str] = set()
        unloaded_dirs: set[str] = set()
        stack: list[FileNode] = [root]
        while stack:
            node = stack.pop()
            if node is not root:
                node_path = node.path
                if node_path.startswith(prefix):
                    rel_node = node_path[prefix_len:]
                    if alt_sep:
                        rel_node = rel_node.replace(alt_sep, '/')
                    if os.sep != '/':
                        rel_node = rel_node.replace(os.sep, '/')
                    known_relative.add(rel_node)
                    if node.is_dir and not node.children_loaded:
                        unloaded_dirs.add(rel_node)
                else:
                    if root_path is None:
                        root_path = Path(root.path)
                    try:
                        rel_node = Path(node_path).relative_to(root_path).as_posix()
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
        changes = self.explorer.git_changes
        changes.ahead_behind = result.ahead_behind
        changes.repo_state = result.repo_state if result.is_git_repo else GitRepoState()
        changes.stashes = result.stashes if result.is_git_repo else ()
        if result.branches is not None:
            changes.branches = result.branches if result.is_git_repo else ()
        changes.set_ignored_paths(result.ignored_paths if result.is_git_repo else ())
        if result.indexed_files is not None:
            self.explorer.set_indexed_files(result.indexed_files)
        return self._apply_change_items(result.changes, is_git_repo=result.is_git_repo)

    def _apply_change_items(
        self, items: tuple[GitChangeItem, ...], *, is_git_repo: bool
    ) -> tuple[GitChangeItem, ...]:
        if not is_git_repo:
            self.explorer.git_changes.set_changes((), is_git_repo=False)
            self.explorer.git_changes.set_ignored_paths(())
            self.explorer.git_changes.repo_state = GitRepoState(head_exists=False)
            self.explorer.git_changes.stashes = ()
            self.explorer.set_gutter_changes(FileGutterChanges())
            return ()
        previous_selected_key = self.explorer.git_changes.selected_key
        self.explorer.git_changes.set_changes(
            items, is_git_repo=True, reset_diff_scroll=not self.explorer.is_history_mode
        )
        if self._tree_needs_refresh_for_changes(items):
            self.refresh_tree()
        if self.explorer.is_changes_mode:
            if self.explorer.git_changes.previewed_stash_ref is None:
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
        changes = self.explorer.git_changes
        changes.ahead_behind = self._code_repository.ahead_behind()
        list_stashes_fn = getattr(self._code_repository, 'list_stashes', None)
        if callable(list_stashes_fn):
            changes.stashes = parse_stash_list(list_stashes_fn())
        repo_state_fn = getattr(self._code_repository, 'repo_state', None)
        if callable(repo_state_fn):
            try:
                changes.repo_state = repo_state_fn(stash_count=len(changes.stashes))
            except TypeError:
                changes.repo_state = repo_state_fn()
        changes.set_ignored_paths(self._code_repository.ignored_paths())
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

    def refresh_stashes(self) -> tuple[GitStash, ...]:
        if self._code_repository is None:
            self.explorer.git_changes.stashes = ()
            return ()
        list_stashes_fn = getattr(self._code_repository, 'list_stashes', None)
        if not callable(list_stashes_fn):
            self.explorer.git_changes.stashes = ()
            return ()
        stashes = parse_stash_list(list_stashes_fn())
        self.explorer.git_changes.stashes = stashes
        return stashes

    def apply_history_commits(
        self, commits: tuple[GitCommit, ...], *, requested_limit: int
    ) -> tuple[GitCommit, ...]:
        changes = self.explorer.git_changes
        changes.history_has_more = len(commits) > requested_limit
        trimmed = commits[:requested_limit]
        changes.set_commits(trimmed)
        return trimmed

    def refresh_history(self, limit: int | None = None) -> tuple[GitCommit, ...]:
        target_limit = limit if limit is not None else self.explorer.git_changes.history_limit
        if target_limit <= 0:
            target_limit = DEFAULT_HISTORY_LIMIT
        self.explorer.git_changes.history_limit = target_limit
        if self._code_repository is None:
            self.explorer.git_changes.history_has_more = False
            self.explorer.git_changes.set_commits(())
            return ()
        unpushed = self._code_repository.unpushed_commits()
        commits = parse_commit_log(
            self._code_repository.log(limit=target_limit + 1), unpushed_shas=unpushed
        )
        trimmed = self.apply_history_commits(commits, requested_limit=target_limit)
        self.load_selected_commit()
        return trimmed

    def select_commit(self, sha: str, *, load_detail: bool = True) -> GitCommit | None:
        self.explorer.git_changes.selected_commit_sha = sha
        selected = self.explorer.git_changes.selected_commit()
        if selected is not None and load_detail:
            self.load_selected_commit()
        return selected

    def move_commit_selection(self, delta: int, *, load_detail: bool = True) -> GitCommit | None:
        commits = self.explorer.git_changes.filtered_commits()
        if not commits:
            return None
        current = self.explorer.git_changes.selected_commit()
        idx = next((i for i, c in enumerate(commits) if current and c.sha == current.sha), 0)
        next_idx = max(0, min(len(commits) - 1, idx + delta))
        self.explorer.git_changes.ensure_commit_visible(next_idx)
        return self.select_commit(commits[next_idx].sha, load_detail=load_detail)

    def apply_commit_detail(
        self, sha: str, *, header: str, body: str, name_status: str, numstat: str, raw_diff: str
    ) -> None:
        changes = self.explorer.git_changes
        selected = changes.selected_commit()
        if selected is not None and selected.sha != sha:
            return
        changes.active_commit_header = header
        changes.active_commit_body = body
        changes.active_commit_diff = parse_unified_diff(raw_diff)
        files = parse_commit_files_summary(name_status, numstat)
        sections = split_multi_file_diff(raw_diff)
        file_diffs: dict[str, ParsedDiff] = {
            section_path: parse_unified_diff(section_text)
            for section_path, section_text in sections
        }
        if not files and sections:
            from dandy_ide.domain.explorer.git_models import GitCommitFile

            files = tuple(
                GitCommitFile(
                    path=section_path,
                    additions=file_diffs[section_path].additions,
                    deletions=file_diffs[section_path].deletions,
                )
                for section_path, _section_text in sections
            )
        changes.active_commit_files = files
        changes.active_commit_file_diffs = file_diffs
        if files and files[0].path in file_diffs:
            changes.selected_commit_file = files[0].path
            changes.active_commit_file_language = language_for_path(files[0].path)
        else:
            changes.selected_commit_file = None
            changes.active_commit_file_language = 'text'
        changes.clear_diff_selection()
        changes._reset_diff_scroll()

    def select_commit_file(self, path: str | None) -> None:
        changes = self.explorer.git_changes
        if path is None:
            changes.selected_commit_file = None
            changes.active_commit_file_language = 'text'
        elif path in changes.active_commit_file_diffs:
            changes.selected_commit_file = path
            changes.active_commit_file_language = language_for_path(path)
        else:
            changes.selected_commit_file = path
            changes.active_commit_file_language = language_for_path(path)
        changes.clear_diff_selection()
        changes._reset_diff_scroll()

    def load_selected_commit(self) -> None:
        selected = self.explorer.git_changes.selected_commit()
        if selected is None or self._code_repository is None:
            changes = self.explorer.git_changes
            changes.active_commit_header = ''
            changes.active_commit_body = ''
            changes.active_commit_diff = ParsedDiff()
            changes.active_commit_files = ()
            changes.selected_commit_file = None
            changes.active_commit_file_diffs = {}
            changes.active_commit_file_language = 'text'
            changes.clear_diff_selection()
            return
        try:
            detail_fn = getattr(self._code_repository, 'show_commit_detail', None)
            if callable(detail_fn):
                header, body, name_status, numstat, raw_diff = detail_fn(selected.sha)
            else:
                header, raw_diff = self._code_repository.show_commit(selected.sha)
                body, name_status, numstat = '', '', ''
        except GitOperationExternalError:
            changes = self.explorer.git_changes
            changes.active_commit_header = f'{selected.short_sha} — {selected.subject}'
            changes.active_commit_body = ''
            changes.active_commit_diff = ParsedDiff()
            changes.active_commit_files = ()
            changes.selected_commit_file = None
            changes.active_commit_file_diffs = {}
            changes.active_commit_file_language = 'text'
            changes.clear_diff_selection()
            return
        self.apply_commit_detail(
            selected.sha,
            header=header,
            body=body,
            name_status=name_status,
            numstat=numstat,
            raw_diff=raw_diff,
        )

    def preview_stash_diff(self, ref: str, diff_text: str) -> None:
        changes = self.explorer.git_changes
        changes.previewed_stash_ref = ref
        changes.active_diff_raw = diff_text
        changes.set_diff(parse_unified_diff(diff_text), 'text', preserve_scroll=False)

    def current_hunk_ordinal(self) -> int | None:
        changes = self.explorer.git_changes
        hunks = changes._hunk_scroll_indices(changes.active_diff)
        if not hunks:
            return None
        current_line = int(changes.diff_scroll_offset)
        ordinal = 0
        for index, line_number in enumerate(hunks):
            if line_number <= current_line + 2:
                ordinal = index
        return ordinal

    def build_hunk_patch_for_ordinal(self, ordinal: int) -> tuple[GitChangeItem, str] | None:
        selected = self.explorer.git_changes.selected_item()
        if selected is None or selected.scope == CHANGE_SCOPE_UNTRACKED:
            return None
        raw = self.explorer.git_changes.active_diff_raw
        if not raw:
            return None
        patch = build_hunk_patch(raw, ordinal)
        if not patch:
            return None
        return selected, patch

    def build_current_hunk_patch(self) -> tuple[GitChangeItem, str] | None:
        ordinal = self.current_hunk_ordinal()
        if ordinal is None:
            return None
        return self.build_hunk_patch_for_ordinal(ordinal)

    def build_selected_lines_patch(self) -> tuple[GitChangeItem, str, bool] | None:
        selected = self.explorer.git_changes.selected_item()
        if selected is None or selected.scope == CHANGE_SCOPE_UNTRACKED:
            return None
        changes = self.explorer.git_changes
        raw = changes.active_diff_raw
        selected_indices = changes.selected_diff_line_indices(history_mode=False)
        if not raw or not selected_indices:
            return None
        is_staged = selected.scope == CHANGE_SCOPE_STAGED
        patch = build_selected_lines_patch(raw, selected_indices, reverse=is_staged)
        if not patch:
            return None
        return selected, patch, is_staged

    def peek_gutter_hunk(self, line_number: int) -> GutterHunk | None:
        hunk = self.explorer.gutter_changes.hunk_at_line(line_number)
        if hunk is None:
            self.explorer.peeked_gutter_hunk_line = None
            return None
        if self.explorer.peeked_gutter_hunk_line == hunk.new_start:
            self.explorer.peeked_gutter_hunk_line = None
            return None
        self.explorer.peeked_gutter_hunk_line = hunk.new_start
        return hunk

    def active_peeked_gutter_hunk(self) -> GutterHunk | None:
        line_number = self.explorer.peeked_gutter_hunk_line
        if line_number is None:
            return None
        hunk = self.explorer.gutter_changes.hunk_at_line(line_number)
        if hunk is None:
            self.explorer.peeked_gutter_hunk_line = None
        return hunk

    def jump_gutter_hunk(self, direction: int, *, animated: bool = True) -> int | None:
        current_line = (
            self.explorer.editor_cursor.line + 1
            if self.explorer.is_editing
            else self.explorer.browse_line + 1
        )
        target_line = self.explorer.gutter_changes.next_hunk_line(current_line, direction)
        if target_line is None:
            return None
        zero_based = max(0, min(target_line - 1, max(0, len(self.explorer.lines) - 1)))
        self.explorer.jump_browse_line(zero_based, animated=animated)
        self.explorer.peeked_gutter_hunk_line = target_line
        return target_line

    def refresh_open_file_blame(self) -> dict[int, str]:
        changes = self.explorer.git_changes
        selected_file = self.explorer.selected_file
        root = self.explorer.root
        if (
            not changes.show_blame
            or selected_file is None
            or root is None
            or self._code_repository is None
            or not changes.is_git_repo
        ):
            changes.blame_lines = {}
            return {}
        try:
            relative_path = Path(selected_file).relative_to(Path(root.path)).as_posix()
        except ValueError:
            changes.blame_lines = {}
            return {}
        blame_fn = getattr(self._code_repository, 'blame', None)
        if not callable(blame_fn):
            changes.blame_lines = {}
            return {}
        changes.blame_lines = blame_fn(relative_path)
        return changes.blame_lines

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
            self.explorer.peeked_gutter_hunk_line = None
            return
        try:
            relative_path = Path(selected_file).relative_to(Path(root.path)).as_posix()
        except ValueError:
            self.explorer.set_gutter_changes(FileGutterChanges())
            self.explorer.peeked_gutter_hunk_line = None
            return

        status_code = self.explorer.git_changes.status_by_path.get(relative_path)
        if status_code is None:
            self.explorer.set_gutter_changes(FileGutterChanges())
            self.explorer.peeked_gutter_hunk_line = None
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
            self.explorer.peeked_gutter_hunk_line = None
            return
        self.explorer.set_gutter_changes(parse_gutter_changes(raw_diff))
        if self.explorer.git_changes.show_blame:
            self.refresh_open_file_blame()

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
        changes = self.explorer.git_changes
        target_line: int | None = None
        if (
            changes.show_diff
            and changes.diff_selection is not None
            and not changes.diff_selection.is_empty
        ):
            target_line = self._current_diff_target_line()
        show_diff = changes.toggle_view_mode()
        self.load_selected_change()
        if not show_diff and target_line is not None and self.explorer.lines:
            zero_based = max(0, min(target_line - 1, len(self.explorer.lines) - 1))
            self.explorer.jump_browse_line(zero_based, animated=False)
        return show_diff

    def _current_diff_target_line(self) -> int | None:
        changes = self.explorer.git_changes
        diff = self._active_displayed_diff()
        if changes.diff_selection is not None and not changes.diff_selection.is_empty:
            low_line, _high = changes.diff_selection.line_range
            return source_line_for_diff_index(diff, low_line)
        return source_line_for_diff_index(diff, int(changes.diff_scroll_offset))

    def _active_displayed_diff(self) -> ParsedDiff:
        if self.explorer.is_history_mode:
            return self.explorer.git_changes.displayed_history_diff()
        return self.explorer.git_changes.active_diff

    def jump_hunk(self, direction: int, animated: bool = True) -> int | None:
        return self.explorer.git_changes.jump_hunk(
            direction, animated=animated, diff=self._active_displayed_diff()
        )

    def open_selected_change_in_files(self) -> bool:
        selected = self.explorer.git_changes.selected_item()
        if selected is None or self.explorer.root is None:
            return False
        target_line = self._current_diff_target_line()
        full_path = str(Path(self.explorer.root.path) / selected.path)
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        opened = self.open_file(full_path)
        if opened and target_line is not None and self.explorer.lines:
            zero_based = max(0, min(target_line - 1, len(self.explorer.lines) - 1))
            self.explorer.jump_browse_line(zero_based, animated=False)
        return opened

    def open_change_path_in_files(self, relative_path: str) -> bool:
        if self.explorer.root is None:
            return False
        full_path = str(Path(self.explorer.root.path) / relative_path)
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

    def begin_edit(
        self, *, visible_lines: int | None = None, cursor_line: int | None = None
    ) -> tuple[bool, str]:
        if self.explorer.is_history_mode:
            return (False, 'Historical commits are read-only')
        if self.explorer.is_showing_diff and not self.open_selected_change_in_files():
            return (False, 'Select a file to edit')
        if not self.explorer.can_edit_viewer():
            return (False, 'This file cannot be edited in Quick Edit')
        if self.explorer.is_reading_markdown:
            reader = self.explorer.markdown_reader
            target_line = cursor_line if cursor_line is not None else reader.top_visible_line
            reader.return_to_read_on_exit = True
            reader.set_view_mode(MARKDOWN_VIEW_SOURCE)
            if self.explorer.lines:
                clamped_line = max(0, min(target_line, len(self.explorer.lines) - 1))
                self.explorer.jump_browse_line(
                    clamped_line, visible_lines=visible_lines, animated=False
                )
        elif cursor_line is not None and self.explorer.lines:
            clamped_line = max(0, min(cursor_line, len(self.explorer.lines) - 1))
            self.explorer.jump_browse_line(
                clamped_line, visible_lines=visible_lines, animated=False
            )
        entered = self.explorer.enter_edit_mode(visible_lines=visible_lines)
        if not entered:
            return (False, 'Unable to edit file')
        self.explorer.focus_area = 'viewer'
        self.explorer.pending_unsaved_action = None
        return (True, '')

    def set_markdown_view_mode(self, mode: str) -> str:
        reader = self.explorer.markdown_reader
        previous = reader.view_mode
        if mode == MARKDOWN_VIEW_SOURCE and previous != MARKDOWN_VIEW_SOURCE:
            target_line = reader.top_visible_line
            reader.return_to_read_on_exit = False
            reader.set_view_mode(MARKDOWN_VIEW_SOURCE)
            if self.explorer.lines:
                clamped = max(0, min(target_line, len(self.explorer.lines) - 1))
                self.explorer.jump_browse_line(clamped, animated=False)
            return reader.view_mode

        if mode == MARKDOWN_VIEW_READ and (
            previous != MARKDOWN_VIEW_READ or self.explorer.is_editing
        ):
            anchor_line = (
                self.explorer.editor_cursor.line
                if self.explorer.is_editing
                else self.explorer.browse_line
            )
            if self.explorer.is_editing:
                self.explorer.exit_edit_mode()
            reader.return_to_read_on_exit = False
            reader.set_view_mode(MARKDOWN_VIEW_READ)
            reader.top_visible_line = max(0, anchor_line)
            reader.pending_scroll_to_line = max(0, anchor_line)
            return reader.view_mode

        return reader.set_view_mode(mode)

    def toggle_markdown_view_mode(self) -> str:
        next_mode = (
            MARKDOWN_VIEW_SOURCE
            if self.explorer.markdown_reader.view_mode == MARKDOWN_VIEW_READ
            else MARKDOWN_VIEW_READ
        )
        return self.set_markdown_view_mode(next_mode)

    def toggle_markdown_outline(self) -> bool:
        return self.explorer.markdown_reader.toggle_outline()

    def jump_markdown_line(self, source_line: int) -> int:
        clamped = max(0, source_line)
        reader = self.explorer.markdown_reader
        reader.top_visible_line = clamped
        reader.pending_scroll_to_line = clamped
        if self.explorer.lines:
            self.explorer.jump_browse_line(
                min(clamped, len(self.explorer.lines) - 1), animated=False
            )
        return clamped

    def toggle_markdown_checkbox(self, source_line: int) -> tuple[bool, str]:
        if not self.explorer.is_markdown_file or not self.explorer.selected_file:
            return (False, '')
        was_clean = not self.explorer.is_dirty
        if not self.explorer.toggle_markdown_checkbox(source_line):
            return (False, '')
        if was_clean:
            ok, msg = self.save_active_file()
            if not ok:
                return (False, msg)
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

    def _project_root_path(self) -> Path | None:
        root = self.explorer.root
        return Path(root.path).resolve() if root is not None else None

    @staticmethod
    def _is_path_inside_root(candidate: Path, root_path: Path) -> bool:
        return candidate == root_path or root_path in candidate.parents

    @staticmethod
    def _is_protected_path(candidate: Path, root_path: Path) -> bool:
        git_dir = root_path / '.git'
        return candidate in {root_path, git_dir} or git_dir in candidate.parents

    def default_create_directory(self) -> str | None:
        root = self.explorer.root
        if root is None:
            return None
        root_path = Path(root.path).resolve()
        node = self.explorer.selected_node()
        if node is None:
            return root.path
        target = Path(node.path) if node.is_dir else Path(node.path).parent
        resolved = target.resolve()
        git_dir = root_path / '.git'
        if (
            not self._is_path_inside_root(resolved, root_path)
            or resolved == git_dir
            or git_dir in resolved.parents
        ):
            return root.path
        return str(target)

    def start_create_entry(self, target_dir: str | None = None) -> tuple[bool, str]:
        root = self.explorer.root
        if root is None:
            return (False, 'No project loaded')
        root_path = Path(root.path).resolve()
        resolved_dir = target_dir or self.default_create_directory() or root.path
        resolved_candidate = Path(resolved_dir).resolve()
        git_dir = root_path / '.git'
        if (
            not self._is_path_inside_root(resolved_candidate, root_path)
            or resolved_candidate == git_dir
            or git_dir in resolved_candidate.parents
        ):
            resolved_dir = root.path
        self.explorer.clear_pending_delete()
        self.explorer.file_action_mode = 'create'
        self.explorer.file_action_target_dir = resolved_dir
        self.explorer.file_action_source_path = None
        self.explorer.focus_area = 'tree'
        return (True, resolved_dir)

    def start_rename_entry(self, source_path: str | None = None) -> tuple[bool, str, str]:
        root_path = self._project_root_path()
        if root_path is None:
            return (False, 'No project loaded', '')
        target_str = source_path
        if not target_str:
            node = self.explorer.selected_node()
            target_str = node.path if node is not None else None
        if not target_str:
            return (False, 'Select a file or folder to rename', '')
        candidate = Path(target_str).resolve()
        if self._is_protected_path(candidate, root_path):
            return (False, 'Cannot rename this protected path', '')
        if self._active_file_is_dirty_under(candidate):
            return (False, 'Save or discard unsaved edits before renaming', '')
        self.explorer.clear_pending_delete()
        self.explorer.file_action_mode = 'rename'
        self.explorer.file_action_source_path = target_str
        self.explorer.file_action_target_dir = str(Path(target_str).parent)
        self.explorer.focus_area = 'tree'
        return (True, '', Path(target_str).name)

    def cancel_file_action(self) -> None:
        self.explorer.clear_file_action()

    def _active_file_is_dirty_under(self, target_resolved: Path) -> bool:
        if not self.explorer.is_dirty or not self.explorer.selected_file:
            return False
        open_resolved = Path(self.explorer.selected_file).resolve()
        return open_resolved == target_resolved or target_resolved in open_resolved.parents

    def commit_create_entry(self, raw_name: str) -> tuple[bool, str, str | None, bool]:
        """Create a file or directory (trailing '/') inside the active target directory.

        Returns ``(ok, notice, created_path, is_dir)``.
        """
        root_path = self._project_root_path()
        if root_path is None:
            return (False, 'No project loaded', None, False)
        base_dir = Path(self.explorer.file_action_target_dir or str(root_path))
        cleaned = raw_name.strip()
        if not cleaned or '\x00' in cleaned:
            return (False, 'Enter a file or folder name', None, False)
        is_dir = cleaned.endswith(('/', '\\'))
        relative = cleaned.rstrip('/\\')
        if not relative or relative in ('.', '..'):
            return (False, 'Invalid name', None, False)
        raw_path = Path(relative)
        if raw_path.is_absolute():
            return (False, 'Use a relative path inside the folder', None, False)
        candidate = (base_dir / raw_path).resolve()
        if not self._is_path_inside_root(candidate, root_path) or self._is_protected_path(
            candidate, root_path
        ):
            return (False, 'Path must stay inside the project', None, False)
        candidate_str = str(candidate)
        if self._document_repository.path_exists(candidate_str):
            return (False, f'{candidate.name} already exists', None, False)
        try:
            if is_dir:
                self._document_repository.create_directory(candidate_str)
            else:
                self._document_repository.create_file(candidate_str, '')
        except OSError as error:
            return (False, f'Could not create {candidate.name}: {error}', None, False)

        self.explorer.clear_file_action()
        self.explorer.expand_dir(str(base_dir))
        self.refresh_tree()
        self._ensure_ancestors_loaded(candidate_str)
        if is_dir:
            self.explorer.expand_dir(candidate_str)
            self.explorer.select_path(candidate_str)
            self._refresh_indexed_files_sync(is_git_repo=self.explorer.git_changes.is_git_repo)
            return (True, f'Created folder {candidate.name}/', candidate_str, True)

        self.open_file(candidate_str)
        self.explorer.select_path(candidate_str)
        self._refresh_indexed_files_sync(is_git_repo=self.explorer.git_changes.is_git_repo)
        self.begin_edit()
        return (True, f'Created {candidate.name}', candidate_str, False)

    def commit_rename_entry(self, raw_new_name: str) -> tuple[bool, str, str | None]:
        """Rename the active file/folder inside the project. Returns ``(ok, notice, new_path)``."""
        root_path = self._project_root_path()
        source_str = self.explorer.file_action_source_path
        if root_path is None or not source_str:
            self.explorer.clear_file_action()
            return (False, 'No file selected to rename', None)
        src_path = Path(source_str)
        src_resolved = src_path.resolve()
        if not self._is_path_inside_root(src_resolved, root_path) or self._is_protected_path(
            src_resolved, root_path
        ):
            self.explorer.clear_file_action()
            return (False, 'Cannot rename this protected path', None)
        if self._active_file_is_dirty_under(src_resolved):
            return (False, 'Save or discard unsaved edits before renaming', None)
        cleaned = raw_new_name.strip().rstrip('/\\')
        if not cleaned or '\x00' in cleaned or cleaned in ('.', '..'):
            return (False, 'Enter a valid name', None)
        raw_rel = Path(cleaned)
        if raw_rel.is_absolute():
            return (False, 'Use a relative name inside the project', None)
        dst_path = (src_path.parent / raw_rel).resolve()
        if not self._is_path_inside_root(dst_path, root_path) or self._is_protected_path(
            dst_path, root_path
        ):
            return (False, 'Path must stay inside the project', None)
        dst_str = str(dst_path)
        if dst_str == str(src_resolved):
            self.explorer.clear_file_action()
            return (True, '', dst_str)
        if self._document_repository.path_exists(dst_str):
            return (False, f'{dst_path.name} already exists', None)

        was_open_file = self.explorer.selected_file
        was_editing = self.explorer.is_editing
        try:
            self._document_repository.rename_path(source_str, dst_str)
        except OSError as error:
            return (False, f'Rename failed: {error}', None)

        self.explorer.clear_file_action()
        old_prefix = source_str.rstrip('/\\') + '/'
        old_prefix_alt = source_str.rstrip('/\\') + '\\'

        def _remap_path(candidate: str) -> str:
            if candidate == source_str:
                return dst_str
            if candidate.startswith(old_prefix):
                return str(Path(dst_str) / candidate[len(old_prefix) :])
            if candidate.startswith(old_prefix_alt):
                return str(Path(dst_str) / candidate[len(old_prefix_alt) :])
            return candidate

        remapped_recent = [_remap_path(p) for p in self.explorer.recent_files]
        self.explorer.set_recent_files(remapped_recent)
        remapped_expanded = {_remap_path(p) for p in self.explorer.expanded}
        self.explorer.expanded.clear()
        self.explorer.expanded.update(remapped_expanded)
        self.refresh_tree()
        self._ensure_ancestors_loaded(dst_str)
        self.explorer.select_path(dst_str)
        if was_open_file:
            remapped_open = _remap_path(was_open_file)
            if remapped_open != was_open_file:
                self.open_file(remapped_open, preserve_scroll=False)
                if was_editing:
                    self.begin_edit()
        self._refresh_indexed_files_sync(is_git_repo=self.explorer.git_changes.is_git_repo)
        return (True, f'Renamed to {dst_path.name}', dst_str)

    def arm_delete_entry(self, target_path: str | None = None) -> tuple[bool, str]:
        root_path = self._project_root_path()
        if root_path is None:
            return (False, 'No project loaded')
        node = (
            self.explorer.find_node(target_path)
            if target_path is not None
            else self.explorer.selected_node()
        )
        resolved_str = target_path or (node.path if node is not None else None)
        if not resolved_str:
            return (False, 'Select a file or folder to delete')
        candidate = Path(resolved_str).resolve()
        if not self._is_path_inside_root(candidate, root_path) or self._is_protected_path(
            candidate, root_path
        ):
            return (False, 'Cannot delete this protected path')
        if self._active_file_is_dirty_under(candidate):
            return (False, 'Save or discard unsaved edits before deleting')
        is_dir = node.is_dir if node is not None else Path(resolved_str).is_dir()
        child_count = (
            self._document_repository.count_directory_entries(resolved_str) if is_dir else 0
        )
        self.explorer.clear_file_action()
        self.explorer.pending_delete_path = resolved_str
        self.explorer.pending_delete_is_dir = is_dir
        self.explorer.pending_delete_child_count = child_count
        return (True, '')

    def cancel_delete_entry(self) -> None:
        self.explorer.clear_pending_delete()

    def confirm_delete_entry(self) -> tuple[bool, str]:
        target_str = self.explorer.pending_delete_path
        is_dir = self.explorer.pending_delete_is_dir
        root_path = self._project_root_path()
        if not target_str or root_path is None:
            self.explorer.clear_pending_delete()
            return (False, 'Nothing selected to delete')
        candidate = Path(target_str).resolve()
        if not self._is_path_inside_root(candidate, root_path) or self._is_protected_path(
            candidate, root_path
        ):
            self.explorer.clear_pending_delete()
            return (False, 'Cannot delete this protected path')
        if self._active_file_is_dirty_under(candidate):
            self.explorer.clear_pending_delete()
            return (False, 'Save or discard unsaved edits before deleting')

        name = candidate.name
        try:
            self._document_repository.delete_path(target_str)
        except OSError as error:
            self.explorer.clear_pending_delete()
            return (False, f'Delete failed: {error}')

        self.explorer.clear_pending_delete()
        old_prefix = target_str.rstrip('/\\') + '/'
        old_prefix_alt = target_str.rstrip('/\\') + '\\'

        def _is_deleted(path_value: str) -> bool:
            return path_value == target_str or path_value.startswith((old_prefix, old_prefix_alt))

        self.explorer.set_recent_files(
            [p for p in self.explorer.recent_files if not _is_deleted(p)]
        )
        remaining_expanded = {p for p in self.explorer.expanded if not _is_deleted(p)}
        self.explorer.expanded.clear()
        self.explorer.expanded.update(remaining_expanded)
        if self.explorer.selected_file and _is_deleted(self.explorer.selected_file):
            self.explorer.exit_edit_mode()
            self.explorer.reset_viewer()
            self._active_file_signature = None
        self.refresh_tree()
        self._refresh_indexed_files_sync(is_git_repo=self.explorer.git_changes.is_git_repo)
        label = f'{name}/' if is_dir else name
        return (True, f'Deleted {label}')

    def has_readable_path(self, path: str) -> bool:
        candidate = Path(path)
        if candidate.is_file() or candidate.is_dir():
            return True
        if self._document_repository.path_exists(path):
            return True
        if is_image_path(path) and self._image_repository is not None:
            try:
                self._image_repository.inspect(path)
            except (DocumentNotReadableExternalError, OSError):
                return False
            return True
        try:
            self._document_repository.load(path)
        except (DocumentNotReadableExternalError, OSError):
            return False
        return True

    def reveal_directory(self, path: str) -> bool:
        resolved = str(Path(path).resolve())
        if not Path(resolved).is_dir():
            return False
        self._ensure_ancestors_loaded(resolved)
        node = self.explorer.find_node(resolved)
        if node is not None and node.is_dir:
            self.load_directory_children(resolved)
            self.explorer.expanded.add(resolved)
        self.explorer.select_path(resolved)
        self.explorer.focus_area = 'tree'
        return True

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
            self.explorer.markdown_reader.reset_for_file(preserve_mode=True)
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

    def scroll_tree(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        if self.explorer.is_history_mode:
            self.explorer.git_changes.scroll_commit_list(
                delta, visible_count=visible_count, animated=animated
            )
            return
        if self.explorer.is_changes_mode:
            self.explorer.git_changes.scroll_list(
                delta, visible_count=visible_count, animated=animated
            )
            return
        self.explorer.scroll_tree(delta, visible_count=visible_count, animated=animated)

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
