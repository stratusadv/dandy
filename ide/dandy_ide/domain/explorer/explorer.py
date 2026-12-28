from collections.abc import Iterable

from dandy_ide.domain.animation import SmoothScroll
from dandy_ide.domain.explorer.git_changes import (
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    EXPLORE_MODES,
    GitChangesState,
)
from dandy_ide.domain.explorer.gutter_changes import FileGutterChanges
from dandy_ide.domain.explorer.image_preview import ImageMetadata, ImagePreview
from dandy_ide.domain.explorer.markdown_reader import (
    MARKDOWN_VIEW_READ,
    MarkdownReaderState,
    is_markdown_path,
    toggle_checkbox_at_line,
)
from dandy_ide.domain.explorer.editor import CaretVisual
from dandy_ide.domain.explorer.search import GoToLineState, InFileSearchState, RepoSearchState
from dandy_ide.domain.explorer.text_selection import TextPosition, TextSelection
from dandy_ide.domain.explorer.tree import FileNode, FileTree
from dandy_ide.domain.explorer.viewer import DocumentViewer
from dandy_ide.domain.highlight.tokens import Token

MAX_RECENT_FILES = 30


class Explorer:
    def __init__(self, tree_width: int = 260) -> None:
        self._tree = FileTree(tree_width=tree_width)
        self._viewer = DocumentViewer()
        self.markdown_reader = MarkdownReaderState()
        self.git_changes = GitChangesState()
        self.in_file_search = InFileSearchState()
        self.repo_search = RepoSearchState()
        self.goto_line = GoToLineState()
        self.mode: str = EXPLORE_MODE_FILES
        self.focus_area: str = 'tree'
        self.history_return_mode: str = EXPLORE_MODE_FILES
        self.history_return_focus_area: str = 'tree'
        self._recent_files: list[str] = []
        self._recent_files_scroll = SmoothScroll()
        self._recent_changes_scroll = SmoothScroll()
        self.reloaded_notice_remaining: float = 0.0
        self.pending_unsaved_action: tuple[str, str] | None = None
        self.file_action_mode: str | None = None
        self.file_action_target_dir: str | None = None
        self.file_action_source_path: str | None = None
        self.pending_delete_path: str | None = None
        self.pending_delete_is_dir: bool = False
        self.pending_delete_child_count: int = 0
        self.peeked_gutter_hunk_line: int | None = None

    def clear_file_action(self) -> None:
        self.file_action_mode = None
        self.file_action_target_dir = None
        self.file_action_source_path = None

    def clear_pending_delete(self) -> None:
        self.pending_delete_path = None
        self.pending_delete_is_dir = False
        self.pending_delete_child_count = 0

    def reset_viewer(self) -> None:
        self._viewer.reset()
        self.markdown_reader.reset_for_file(preserve_mode=True)
        self.peeked_gutter_hunk_line = None

    @property
    def recent_files_scroll(self) -> int:
        return self._recent_files_scroll.int_value

    @recent_files_scroll.setter
    def recent_files_scroll(self, value: float) -> None:
        self._recent_files_scroll.snap(value)

    @property
    def recent_changes_scroll(self) -> int:
        return self._recent_changes_scroll.int_value

    @recent_changes_scroll.setter
    def recent_changes_scroll(self, value: float) -> None:
        self._recent_changes_scroll.snap(value)

    @property
    def recent_files(self) -> tuple[str, ...]:
        return tuple(self._recent_files)

    @property
    def is_animating(self) -> bool:
        if (
            self._viewer.is_animating
            or self.markdown_reader.is_animating
            or self._tree.is_animating
            or self.repo_search.is_animating
            or self._recent_files_scroll.is_animating
            or self._recent_changes_scroll.is_animating
            or self.git_changes.is_list_animating
        ):
            return True
        changes = self.git_changes
        return (
            abs(changes.target_diff_scroll_offset - changes.diff_scroll_offset) >= 1e-4
            or abs(
                changes.target_diff_horizontal_scroll_offset - changes.diff_horizontal_scroll_offset
            )
            >= 1e-4
        )

    @property
    def is_changes_mode(self) -> bool:
        return self.mode == EXPLORE_MODE_CHANGES

    @property
    def is_history_mode(self) -> bool:
        return self.mode == EXPLORE_MODE_HISTORY

    @property
    def is_showing_diff(self) -> bool:
        return (self.mode == EXPLORE_MODE_CHANGES and self.git_changes.show_diff) or (
            self.mode == EXPLORE_MODE_HISTORY
        )

    @property
    def image_preview(self) -> ImagePreview | None:
        return self._viewer.image_preview

    @property
    def is_previewing_image(self) -> bool:
        return not self.is_showing_diff and self._viewer.is_previewing_image

    @property
    def is_markdown_file(self) -> bool:
        return (
            not self.is_showing_diff
            and not self.is_previewing_image
            and self.unavailable_file is None
            and is_markdown_path(self._viewer.selected_file)
        )

    @property
    def is_reading_markdown(self) -> bool:
        return (
            self.is_markdown_file
            and self.markdown_reader.view_mode == MARKDOWN_VIEW_READ
            and not self.is_editing
        )

    @property
    def active_search_query(self) -> str:
        if self.mode == EXPLORE_MODE_CHANGES:
            return self.git_changes.search_query
        if self.mode == EXPLORE_MODE_HISTORY:
            return self.git_changes.history_search_query
        return self._tree.search_query

    @property
    def active_scroll_offset(self) -> float:
        if self.is_showing_diff:
            return self.git_changes.diff_scroll_offset
        return self._viewer.scroll_offset

    @property
    def active_horizontal_scroll_offset(self) -> float:
        if self.is_showing_diff:
            return self.git_changes.diff_horizontal_scroll_offset
        return self._viewer.horizontal_scroll_offset

    @property
    def active_target_horizontal_scroll_offset(self) -> float:
        if self.is_showing_diff:
            return self.git_changes.target_diff_horizontal_scroll_offset
        return self._viewer.target_horizontal_scroll_offset

    @property
    def active_max_line_length(self) -> int:
        if self.mode == EXPLORE_MODE_HISTORY:
            return self.git_changes.active_commit_diff.max_line_length
        if self.is_showing_diff:
            return self.git_changes.active_diff.max_line_length
        return self._viewer.max_line_length

    def set_mode(self, mode: str) -> str:
        normalized = mode.strip().lower()
        if normalized in EXPLORE_MODES:
            self.mode = normalized
        return self.mode

    def toggle_mode(self) -> str:
        next_mode = (
            EXPLORE_MODE_FILES if self.mode == EXPLORE_MODE_CHANGES else EXPLORE_MODE_CHANGES
        )
        self.mode = next_mode
        return self.mode

    @property
    def root(self) -> FileNode | None:
        return self._tree.root

    @property
    def expanded(self) -> set[str]:
        return self._tree.expanded

    @property
    def tree_scroll(self) -> int:
        return self._tree.tree_scroll

    @tree_scroll.setter
    def tree_scroll(self, value: float) -> None:
        self._tree.tree_scroll = value

    @property
    def selected_path(self) -> str | None:
        return self._tree.selected_path

    @property
    def search_query(self) -> str:
        return self._tree.search_query

    @property
    def tree_width(self) -> int:
        return self._tree.tree_width

    @property
    def selected_file(self) -> str | None:
        return self._viewer.selected_file

    @property
    def content(self) -> str:
        return self._viewer.content

    @property
    def lines(self) -> tuple[str, ...]:
        return self._viewer.lines

    @property
    def max_line_length(self) -> int:
        return self._viewer.max_line_length

    @property
    def text_selection(self) -> TextSelection | None:
        return self._viewer.text_selection

    @property
    def has_viewer_selection(self) -> bool:
        return self._viewer.has_selection

    @property
    def selected_line_range(self) -> tuple[int, int] | None:
        return self._viewer.selected_line_range

    def set_viewer_selection(
        self, anchor: TextPosition, focus: TextPosition, *, line_mode: bool = False
    ) -> None:
        self._viewer.set_text_selection(anchor, focus, line_mode=line_mode)

    def extend_viewer_selection(
        self, focus: TextPosition, *, line_mode: bool | None = None
    ) -> None:
        self._viewer.extend_text_selection(focus, line_mode=line_mode)

    def select_viewer_word(self, line_index: int, column: int) -> None:
        self._viewer.select_word(line_index, column)

    def select_viewer_line(self, line_index: int, *, extend: bool = False) -> None:
        self._viewer.select_line(line_index, extend=extend)

    def select_all_viewer_lines(self) -> None:
        self._viewer.select_all_lines()

    def clear_viewer_selection(self) -> None:
        self._viewer.clear_selection()

    def selected_viewer_text(self) -> str:
        return self._viewer.selected_text()

    @property
    def is_editing(self) -> bool:
        return self._viewer.is_editing and not self.is_showing_diff

    @property
    def is_dirty(self) -> bool:
        return self._viewer.is_dirty

    @property
    def external_conflict(self) -> bool:
        return self._viewer.external_conflict

    @property
    def browse_cursor(self) -> TextPosition:
        return self._viewer.browse_cursor

    @property
    def browse_line(self) -> int:
        return self._viewer.browse_line

    def move_browse_line(self, delta: int, visible_lines: int, *, animated: bool = True) -> int:
        return self._viewer.move_browse_line(delta, visible_lines, animated=animated)

    def page_browse_line(self, delta: int, visible_lines: int, *, animated: bool = True) -> int:
        return self._viewer.page_browse_line(delta, visible_lines, animated=animated)

    def jump_browse_line(
        self, line_index: int, visible_lines: int | None = None, *, animated: bool = True
    ) -> int:
        return self._viewer.jump_browse_line(
            line_index, visible_lines=visible_lines, animated=animated
        )

    @property
    def editor_cursor(self) -> TextPosition:
        return self._viewer.editor_cursor

    @property
    def editor_caret_visual(self) -> CaretVisual:
        return self._viewer.editor_caret_visual

    @property
    def editor_cursor_visible(self) -> bool:
        return self._viewer.editor_cursor_visible

    def notify_editor_activity(self) -> None:
        self._viewer.notify_editor_activity()

    def can_edit_viewer(self) -> bool:
        return self._viewer.can_edit()

    def enter_edit_mode(
        self, cursor: TextPosition | None = None, *, visible_lines: int | None = None
    ) -> bool:
        return self._viewer.enter_edit_mode(cursor=cursor, visible_lines=visible_lines)

    def exit_edit_mode(self) -> None:
        self._viewer.exit_edit_mode()
        self.pending_unsaved_action = None

    def set_editor_cursor(self, position: TextPosition, *, clear_selection: bool = True) -> None:
        self._viewer.set_editor_cursor(position, clear_selection=clear_selection)

    def edit_insert_text(self, text: str, *, now: float = 0.0) -> bool:
        return self._viewer.edit_insert_text(text, now=now)

    def edit_insert_newline(self, *, now: float = 0.0) -> bool:
        return self._viewer.edit_insert_newline(now=now)

    def edit_backspace(self, *, by_word: bool = False, now: float = 0.0) -> bool:
        return self._viewer.edit_backspace(by_word=by_word, now=now)

    def edit_delete_forward(self, *, by_word: bool = False, now: float = 0.0) -> bool:
        return self._viewer.edit_delete_forward(by_word=by_word, now=now)

    def edit_indent(self, *, dedent: bool = False, now: float = 0.0) -> bool:
        return self._viewer.edit_indent(dedent=dedent, now=now)

    def edit_wrap_markdown(
        self,
        prefix: str,
        suffix: str | None = None,
        *,
        select_suffix_inner: str | None = None,
        now: float = 0.0,
    ) -> bool:
        return self._viewer.edit_wrap_markdown(
            prefix, suffix, select_suffix_inner=select_suffix_inner, now=now
        )

    def toggle_markdown_checkbox(self, source_line: int) -> bool:
        updated = toggle_checkbox_at_line(self._viewer.lines, source_line)
        if updated is None:
            return False
        self._viewer.apply_direct_lines(updated)
        return True

    def edit_cut(self, *, now: float = 0.0) -> str:
        return self._viewer.edit_cut(now=now)

    def edit_move_cursor(
        self,
        *,
        delta_line: int = 0,
        delta_col: int = 0,
        by_word: bool = False,
        edge: str | None = None,
        extend_selection: bool = False,
    ) -> None:
        self._viewer.edit_move_cursor(
            delta_line=delta_line,
            delta_col=delta_col,
            by_word=by_word,
            edge=edge,
            extend_selection=extend_selection,
        )

    def edit_undo(self) -> bool:
        return self._viewer.edit_undo()

    def edit_redo(self) -> bool:
        return self._viewer.edit_redo()

    def mark_viewer_saved(self, saved_text: str) -> None:
        self._viewer.mark_saved(saved_text)

    def discard_viewer_edits(self) -> None:
        self._viewer.discard_edits()
        self.pending_unsaved_action = None

    def set_external_conflict(self, conflict: bool) -> None:
        self._viewer.editor.external_conflict = conflict

    def ensure_cursor_visible(
        self, visible_lines: int, visible_columns: int, *, animated: bool = False
    ) -> None:
        self._viewer.ensure_cursor_visible(visible_lines, visible_columns, animated=animated)

    @property
    def diff_selection(self) -> TextSelection | None:
        return self.git_changes.diff_selection

    @property
    def has_diff_selection(self) -> bool:
        return (
            self.git_changes.diff_selection is not None
            and not self.git_changes.diff_selection.is_empty
        )

    def set_diff_selection(
        self, anchor: TextPosition, focus: TextPosition, *, line_mode: bool = False
    ) -> None:
        self.git_changes.set_diff_selection(
            anchor, focus, history_mode=self.is_history_mode, line_mode=line_mode
        )

    def extend_diff_selection(self, focus: TextPosition, *, line_mode: bool | None = None) -> None:
        self.git_changes.extend_diff_selection(
            focus, history_mode=self.is_history_mode, line_mode=line_mode
        )

    def select_diff_word(self, line_index: int, column: int) -> None:
        self.git_changes.select_diff_word(line_index, column, history_mode=self.is_history_mode)

    def select_diff_line(self, line_index: int, *, extend: bool = False) -> None:
        self.git_changes.select_diff_line(
            line_index, history_mode=self.is_history_mode, extend=extend
        )

    def select_all_diff_lines(self) -> None:
        self.git_changes.select_all_diff_lines(history_mode=self.is_history_mode)

    def clear_diff_selection(self) -> None:
        self.git_changes.clear_diff_selection()

    def selected_diff_text(self) -> str:
        return self.git_changes.selected_diff_text(history_mode=self.is_history_mode)

    @property
    def language(self) -> str:
        return self._viewer.language

    @property
    def unavailable_file(self) -> str | None:
        return self._viewer.unavailable_file

    @property
    def gutter_changes(self) -> FileGutterChanges:
        return self._viewer.gutter_changes

    @property
    def content_scroll(self) -> int:
        return self._viewer.content_scroll

    @property
    def scroll_offset(self) -> float:
        return self._viewer.scroll_offset

    @property
    def target_scroll_offset(self) -> float:
        return self._viewer.target_scroll_offset

    @property
    def horizontal_scroll(self) -> int:
        return self._viewer.horizontal_scroll

    @property
    def horizontal_scroll_offset(self) -> float:
        return self._viewer.horizontal_scroll_offset

    @property
    def target_horizontal_scroll_offset(self) -> float:
        return self._viewer.target_horizontal_scroll_offset

    def set_root(self, root: FileNode | None) -> None:
        previous_root = self._tree.root
        self._tree.set_root(root)
        self._viewer.reset()
        self.clear_file_action()
        self.clear_pending_delete()
        if root is None:
            self.git_changes.reset()
            self._recent_files.clear()
            self.recent_files_scroll = 0
            self.recent_changes_scroll = 0
        elif previous_root is not None and previous_root.path != root.path:
            self._recent_files.clear()
            self.recent_files_scroll = 0
            self.recent_changes_scroll = 0

    def replace_root(self, root: FileNode | None) -> bool:
        return self._tree.replace_root(root)

    def find_node(self, target_path: str) -> FileNode | None:
        return self._tree.find_node(target_path)

    def set_directory_children(self, dir_path: str, children: tuple[FileNode, ...]) -> bool:
        return self._tree.set_directory_children(dir_path, children)

    def record_recent_file(self, file_path: str) -> None:
        if not file_path:
            return
        self._recent_files = [
            existing_path for existing_path in self._recent_files if existing_path != file_path
        ]
        self._recent_files.insert(0, file_path)
        if len(self._recent_files) > MAX_RECENT_FILES:
            del self._recent_files[MAX_RECENT_FILES:]
        self.recent_files_scroll = 0

    def set_recent_files(self, file_paths: Iterable[str]) -> None:
        deduplicated: list[str] = []
        seen_paths: set[str] = set()
        for candidate_path in file_paths:
            if not candidate_path or candidate_path in seen_paths:
                continue
            seen_paths.add(candidate_path)
            deduplicated.append(candidate_path)
            if len(deduplicated) >= MAX_RECENT_FILES:
                break
        self._recent_files = deduplicated
        self.recent_files_scroll = 0

    def prune_recent_files(self, valid_paths: set[str]) -> None:
        self._recent_files = [
            existing_path for existing_path in self._recent_files if existing_path in valid_paths
        ]
        self._clamp_recent_files_scroll()

    def scroll_recent_files(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        if visible_count is not None and visible_count > 0:
            max_scroll = max(0, len(self._recent_files) - visible_count)
        else:
            max_scroll = max(0, len(self._recent_files) - 1)
        self._recent_files_scroll.scroll_by(delta, max_scroll=float(max_scroll), animated=animated)

    def scroll_recent_changes(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        total_changes = len(self.git_changes.items)
        if visible_count is not None and visible_count > 0:
            max_scroll = max(0, total_changes - visible_count)
        else:
            max_scroll = max(0, total_changes - 1)
        self._recent_changes_scroll.scroll_by(
            delta, max_scroll=float(max_scroll), animated=animated
        )

    def scroll_compact_recent(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        if self.is_changes_mode:
            self.scroll_recent_changes(delta, visible_count=visible_count, animated=animated)
            return
        self.scroll_recent_files(delta, visible_count=visible_count, animated=animated)

    def _clamp_recent_files_scroll(
        self, *, target_scroll: int | None = None, visible_count: int | None = None
    ) -> None:
        scroll_value = self.recent_files_scroll if target_scroll is None else target_scroll
        if visible_count is not None and visible_count > 0:
            max_scroll = max(0, len(self._recent_files) - visible_count)
        else:
            max_scroll = max(0, len(self._recent_files) - 1)
        self.recent_files_scroll = max(0, min(max_scroll, scroll_value))

    def _clamp_recent_changes_scroll(
        self, *, target_scroll: int | None = None, visible_count: int | None = None
    ) -> None:
        scroll_value = self.recent_changes_scroll if target_scroll is None else target_scroll
        total_changes = len(self.git_changes.items)
        if visible_count is not None and visible_count > 0:
            max_scroll = max(0, total_changes - visible_count)
        else:
            max_scroll = max(0, total_changes - 1)
        self.recent_changes_scroll = max(0, min(max_scroll, scroll_value))

    def set_tree_width(self, width: int) -> int:
        return self._tree.set_tree_width(width)

    def set_search(self, query: str) -> None:
        self._tree.set_search(query)

    def clear_search(self) -> None:
        self._tree.clear_search()

    def toggle_dir(self, path: str) -> None:
        self._tree.toggle_dir(path)

    def expand_dir(self, path: str) -> None:
        self._tree.expand_dir(path)

    def collapse_dir(self, path: str) -> None:
        self._tree.collapse_dir(path)

    def visible_rows(self) -> list[tuple[FileNode, int]]:
        return self._tree.visible_rows()

    def all_files(self) -> list[FileNode]:
        return self._tree.all_files()

    @property
    def indexed_files(self) -> tuple[str, ...]:
        return self._tree.indexed_files

    def set_indexed_files(self, relative_paths: Iterable[str]) -> None:
        self._tree.set_indexed_files(relative_paths)

    def searchable_files(self) -> list[FileNode]:
        return self._tree.searchable_files()

    def selected_node(self) -> FileNode | None:
        return self._tree.selected_node()

    def select_path(self, path: str) -> None:
        self._tree.selected_path = path
        self._tree.expand_ancestors(path)

    def move_selection(self, delta: int) -> FileNode | None:
        return self._tree.move_selection(delta)

    def parent_of(self, path: str) -> FileNode | None:
        return self._tree.parent_of(path)

    def scroll_tree(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        self._tree.scroll_tree(delta, visible_count=visible_count, animated=animated)

    def open_file(self, path: str) -> None:
        self._tree.selected_path = path
        self._tree.expand_ancestors(path)
        self._viewer.open_file(path)
        self.record_recent_file(path)

    def open_image(
        self, path: str, metadata: ImageMetadata, source_text: str | None = None
    ) -> ImagePreview:
        self._tree.selected_path = path
        self._tree.expand_ancestors(path)
        preview = self._viewer.open_image(path, metadata, source_text=source_text)
        self.record_recent_file(path)
        return preview

    def show_unavailable(self, path: str) -> None:
        self._tree.selected_path = path
        self._viewer.show_unavailable(path)

    def set_content(self, content: str, *, preserve_scroll: bool = False) -> None:
        self._viewer.set_content(content, preserve_scroll=preserve_scroll)

    def set_gutter_changes(self, gutter_changes: FileGutterChanges) -> None:
        self._viewer.set_gutter_changes(gutter_changes)

    def tokens_for_line(self, line_index: int) -> list[Token]:
        return self._viewer.tokens_for_line(line_index)

    def leading_spaces(self, line_index: int) -> int:
        return self._viewer.leading_spaces(line_index)

    def scroll_content(self, delta: float, animated: bool = False) -> None:
        self._viewer.scroll_content(delta, animated=animated)

    def scroll_horizontal(
        self, delta: float, animated: bool = False, visible_columns: int = 0
    ) -> None:
        self._viewer.scroll_horizontal(delta, animated=animated, visible_columns=visible_columns)

    def jump_to(self, line: float, animated: bool = False) -> None:
        self._viewer.jump_to(line, animated=animated)

    def jump_horizontal(
        self, column: float, animated: bool = False, visible_columns: int = 0
    ) -> None:
        self._viewer.jump_horizontal(column, animated=animated, visible_columns=visible_columns)

    def jump_end(self, animated: bool = False) -> None:
        self._viewer.jump_end(animated=animated)

    def tick(self, dt: float, animated: bool = True) -> None:
        self._viewer.tick(dt, animated=animated)
        self.markdown_reader.tick(dt, animated=animated)
        self._tree.tick(dt, animated=animated)
        self.repo_search.tick(dt, animated=animated)
        self._recent_files_scroll.tick(dt, animated=animated)
        self._recent_changes_scroll.tick(dt, animated=animated)
        self.git_changes.tick(dt, animated=animated)
