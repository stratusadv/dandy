from collections.abc import Iterable
from pathlib import Path

from dandy_ide.domain.animation import SMOOTH_SCROLL_SPEED, SmoothScroll, smooth_approach
from dandy_ide.domain.explorer.git_diff_parser import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNSTAGED,
    CHANGE_SCOPE_UNTRACKED,
    CHANGE_SCOPES,
    DIFF_KIND_ADD,
    DIFF_KIND_CONTEXT,
    DIFF_KIND_FILE,
    DIFF_KIND_HUNK,
    DIFF_KIND_META,
    DIFF_KIND_REMOVE,
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    EXPLORE_MODES,
    SCOPE_TITLES,
    STATUS_LABELS,
    DiffLine,
    GitChangeItem,
    GitStatusResult,
    ParsedDiff,
    SideBySideRow,
    aggregate_directory_statuses,
    attach_modified_times,
    build_side_by_side_rows,
    build_untracked_diff,
    parse_porcelain_status,
    parse_unified_diff,
    source_line_for_diff_index,
    split_multi_file_diff,
)
from dandy_ide.domain.explorer.git_models import (
    GitAheadBehind,
    GitBranch,
    GitCommit,
    GitCommitFile,
    GitRepoState,
    GitStash,
)
from dandy_ide.domain.explorer.text_selection import (
    TextPosition,
    TextSelection,
    clamp_text_position,
    full_line_selection,
    word_selection,
)
from dandy_ide.domain.highlight.languages import DEFAULT_LANGUAGE

BRANCH_TAB_BRANCHES = 'branches'
BRANCH_TAB_STASHES = 'stashes'
DEFAULT_HISTORY_LIMIT = 200

__all__ = [
    'BRANCH_TAB_BRANCHES',
    'BRANCH_TAB_STASHES',
    'CHANGE_SCOPES',
    'CHANGE_SCOPE_STAGED',
    'CHANGE_SCOPE_UNSTAGED',
    'CHANGE_SCOPE_UNTRACKED',
    'DEFAULT_HISTORY_LIMIT',
    'DIFF_KIND_ADD',
    'DIFF_KIND_CONTEXT',
    'DIFF_KIND_FILE',
    'DIFF_KIND_HUNK',
    'DIFF_KIND_META',
    'DIFF_KIND_REMOVE',
    'EXPLORE_MODES',
    'EXPLORE_MODE_CHANGES',
    'EXPLORE_MODE_FILES',
    'EXPLORE_MODE_HISTORY',
    'SCOPE_TITLES',
    'STATUS_LABELS',
    'DiffLine',
    'GitChangeItem',
    'GitChangesState',
    'GitStatusResult',
    'ParsedDiff',
    'SideBySideRow',
    'aggregate_directory_statuses',
    'attach_modified_times',
    'build_side_by_side_rows',
    'build_untracked_diff',
    'parse_porcelain_status',
    'parse_unified_diff',
    'source_line_for_diff_index',
    'split_multi_file_diff',
]


class GitChangesState:
    def __init__(self) -> None:
        self.is_git_repo: bool = False
        self.items: tuple[GitChangeItem, ...] = ()
        self.selected_key: str | None = None
        self.search_query: str = ''
        self._list_scroll = SmoothScroll()
        self.show_diff: bool = True
        self.diff_side_by_side: bool = False
        self.active_diff: ParsedDiff = ParsedDiff()
        self.active_diff_raw: str = ''
        self.diff_language: str = DEFAULT_LANGUAGE
        self.diff_unavailable_file: str | None = None
        self.diff_scroll_offset: float = 0.0
        self.target_diff_scroll_offset: float = 0.0
        self.diff_horizontal_scroll_offset: float = 0.0
        self.target_diff_horizontal_scroll_offset: float = 0.0
        self.status_by_path: dict[str, str] = {}
        self.directory_status_by_path: dict[str, str] = {}
        self.ignored_paths: frozenset[str] = frozenset()
        self.ignored_dirs: frozenset[str] = frozenset()
        self.commit_message: str = ''
        self.amend_mode: bool = False
        self.generating_commit_message: bool = False
        self.pending_discard_key: str | None = None
        self.pending_discard_hunk: int | None = None
        self.pending_undo_commit: bool = False
        self.active_hunk_index: int = 0
        self.ahead_behind: GitAheadBehind = GitAheadBehind()
        self.repo_state: GitRepoState = GitRepoState()
        self.branches: tuple[GitBranch, ...] = ()
        self.branch_filter: str = ''
        self.branch_dropdown_tab: str = BRANCH_TAB_BRANCHES
        self.branch_dropdown_selected_index: int = 0
        self._branch_dropdown_scroll = SmoothScroll()
        self.pending_stash_switch_branch: str | None = None
        self.pending_delete_branch: str | None = None
        self.stashes: tuple[GitStash, ...] = ()
        self.pending_drop_stash: str | None = None
        self.previewed_stash_ref: str | None = None
        self.commits: tuple[GitCommit, ...] = ()
        self.selected_commit_sha: str | None = None
        self.history_search_query: str = ''
        self.history_limit: int = DEFAULT_HISTORY_LIMIT
        self.history_has_more: bool = False
        self._commit_list_scroll = SmoothScroll()
        self.active_commit_header: str = ''
        self.active_commit_body: str = ''
        self.active_commit_diff: ParsedDiff = ParsedDiff()
        self.active_commit_files: tuple[GitCommitFile, ...] = ()
        self.selected_commit_file: str | None = None
        self.active_commit_file_diffs: dict[str, ParsedDiff] = {}
        self.active_commit_file_language: str = DEFAULT_LANGUAGE
        self.diff_selection: TextSelection | None = None
        self.git_busy: bool = False
        self.git_busy_label: str = ''
        self.show_blame: bool = False
        self.blame_lines: dict[int, str] = {}

    @property
    def list_scroll(self) -> int:
        return self._list_scroll.int_value

    @list_scroll.setter
    def list_scroll(self, value: float) -> None:
        self._list_scroll.snap(value)

    @property
    def branch_dropdown_scroll(self) -> int:
        return self._branch_dropdown_scroll.int_value

    @branch_dropdown_scroll.setter
    def branch_dropdown_scroll(self, value: float) -> None:
        self._branch_dropdown_scroll.snap(value)

    @property
    def commit_list_scroll(self) -> int:
        return self._commit_list_scroll.int_value

    @commit_list_scroll.setter
    def commit_list_scroll(self, value: float) -> None:
        self._commit_list_scroll.snap(value)

    @property
    def is_list_animating(self) -> bool:
        return (
            self._list_scroll.is_animating
            or self._branch_dropdown_scroll.is_animating
            or self._commit_list_scroll.is_animating
        )

    @property
    def diff_scroll(self) -> int:
        return int(self.diff_scroll_offset)

    @property
    def diff_horizontal_scroll(self) -> int:
        return int(self.diff_horizontal_scroll_offset)

    @property
    def has_conflicted_files(self) -> bool:
        return any(item.status_code == 'U' for item in self.items)

    def displayed_history_diff(self) -> ParsedDiff:
        if self.selected_commit_file and self.selected_commit_file in self.active_commit_file_diffs:
            return self.active_commit_file_diffs[self.selected_commit_file]
        return self.active_commit_diff

    def set_ignored_paths(self, raw_paths: Iterable[str]) -> None:
        exact: set[str] = set()
        dirs: set[str] = set()
        for raw in raw_paths:
            normalized = raw.replace('\\', '/').strip()
            if not normalized:
                continue
            is_dir_entry = normalized.endswith('/')
            cleaned = normalized.strip('/')
            if not cleaned:
                continue
            exact.add(cleaned)
            if is_dir_entry:
                dirs.add(cleaned)
        self.ignored_paths = frozenset(exact)
        self.ignored_dirs = frozenset(dirs)

    def is_ignored(self, relative_posix_path: str) -> bool:
        cleaned = relative_posix_path.replace('\\', '/').strip('/')
        if not cleaned:
            return False
        if cleaned == '.git' or cleaned.startswith('.git/'):
            return True
        if cleaned in self.ignored_paths:
            return True
        if not self.ignored_dirs:
            return False
        parts = cleaned.split('/')
        return any('/'.join(parts[:depth]) in self.ignored_dirs for depth in range(1, len(parts)))

    def recent_items(self) -> tuple[GitChangeItem, ...]:
        if not any(item.modified_at is not None for item in self.items):
            return self.items
        return tuple(
            sorted(
                self.items, key=lambda item: (item.modified_at is None, -(item.modified_at or 0.0))
            )
        )

    @property
    def has_staged_changes(self) -> bool:
        return any(item.scope == CHANGE_SCOPE_STAGED for item in self.items)

    @property
    def staged_count(self) -> int:
        return sum(1 for item in self.items if item.scope == CHANGE_SCOPE_STAGED)

    def filtered_branches(self) -> list[GitBranch]:
        query = self.branch_filter.strip().lower()
        if not query:
            return list(self.branches)
        return [branch for branch in self.branches if query in branch.name.lower()]

    def move_branch_dropdown_selection(self, delta: int, *, visible_rows: int = 7) -> int:
        if self.branch_dropdown_tab == BRANCH_TAB_STASHES:
            total = len(self.stashes)
        else:
            total = len(self.filtered_branches())
        if total <= 0:
            self.branch_dropdown_selected_index = 0
            self.branch_dropdown_scroll = 0
            return 0
        next_index = max(0, min(total - 1, self.branch_dropdown_selected_index + delta))
        self.branch_dropdown_selected_index = next_index
        if next_index < self.branch_dropdown_scroll:
            self.branch_dropdown_scroll = next_index
        elif next_index >= self.branch_dropdown_scroll + visible_rows:
            self.branch_dropdown_scroll = max(0, next_index - visible_rows + 1)
        return next_index

    def filtered_commits(self) -> list[GitCommit]:
        query = self.history_search_query.strip().lower()
        if not query:
            return list(self.commits)
        return [
            commit
            for commit in self.commits
            if query in commit.subject.lower()
            or query in commit.short_sha.lower()
            or query in commit.author.lower()
            or any(query in ref.lower() for ref in commit.refs)
        ]

    def selected_commit(self) -> GitCommit | None:
        filtered = self.filtered_commits()
        if not filtered:
            return None
        for commit in filtered:
            if commit.sha == self.selected_commit_sha:
                return commit
        return filtered[0]

    def set_commits(self, commits: tuple[GitCommit, ...]) -> None:
        self.commits = commits
        filtered = self.filtered_commits()
        if not filtered:
            self.selected_commit_sha = None
            self.commit_list_scroll = 0
            self.active_commit_header = ''
            self.active_commit_body = ''
            self.active_commit_diff = ParsedDiff()
            self.active_commit_files = ()
            self.selected_commit_file = None
            self.active_commit_file_diffs = {}
            self.active_commit_file_language = DEFAULT_LANGUAGE
            return
        if not any(commit.sha == self.selected_commit_sha for commit in filtered):
            self.selected_commit_sha = filtered[0].sha
        self.commit_list_scroll = max(0, min(self.commit_list_scroll, max(0, len(filtered) - 1)))

    def reset(self) -> None:
        self.is_git_repo = False
        self.items = ()
        self.selected_key = None
        self.search_query = ''
        self.list_scroll = 0
        self.diff_side_by_side = False
        self.active_diff = ParsedDiff()
        self.active_diff_raw = ''
        self.diff_language = DEFAULT_LANGUAGE
        self.diff_unavailable_file = None
        self.status_by_path = {}
        self.directory_status_by_path = {}
        self.commit_message = ''
        self.amend_mode = False
        self.generating_commit_message = False
        self.pending_discard_key = None
        self.pending_discard_hunk = None
        self.pending_undo_commit = False
        self.active_hunk_index = 0
        self.ahead_behind = GitAheadBehind()
        self.repo_state = GitRepoState()
        self.branches = ()
        self.branch_filter = ''
        self.branch_dropdown_tab = BRANCH_TAB_BRANCHES
        self.branch_dropdown_selected_index = 0
        self.branch_dropdown_scroll = 0
        self.pending_stash_switch_branch = None
        self.pending_delete_branch = None
        self.stashes = ()
        self.pending_drop_stash = None
        self.previewed_stash_ref = None
        self.commits = ()
        self.selected_commit_sha = None
        self.history_search_query = ''
        self.history_limit = DEFAULT_HISTORY_LIMIT
        self.history_has_more = False
        self.commit_list_scroll = 0
        self.active_commit_header = ''
        self.active_commit_body = ''
        self.active_commit_diff = ParsedDiff()
        self.active_commit_files = ()
        self.selected_commit_file = None
        self.active_commit_file_diffs = {}
        self.active_commit_file_language = DEFAULT_LANGUAGE
        self.diff_selection = None
        self.git_busy = False
        self.git_busy_label = ''
        self.show_blame = False
        self.blame_lines = {}
        self._reset_diff_scroll()

    def clear_diff_selection(self) -> None:
        self.diff_selection = None

    def diff_text_lines(self, *, history_mode: bool = False) -> tuple[str, ...]:
        diff = self.displayed_history_diff() if history_mode else self.active_diff
        return tuple(line.text for line in diff.lines)

    def selected_diff_line_indices(self, *, history_mode: bool = False) -> set[int]:
        if self.diff_selection is None or self.diff_selection.is_empty:
            return set()
        diff = self.displayed_history_diff() if history_mode else self.active_diff
        if not diff.lines:
            return set()
        low_line, high_line = self.diff_selection.line_range
        clamped_low = max(0, min(low_line, len(diff.lines) - 1))
        clamped_high = max(0, min(high_line, len(diff.lines) - 1))
        return set(range(clamped_low, clamped_high + 1))

    def has_stageable_line_selection(self) -> bool:
        selected = self.selected_item()
        if selected is None or selected.scope == CHANGE_SCOPE_UNTRACKED:
            return False
        indices = self.selected_diff_line_indices(history_mode=False)
        if not indices:
            return False
        return any(
            0 <= index < len(self.active_diff.lines)
            and self.active_diff.lines[index].kind in (DIFF_KIND_ADD, DIFF_KIND_REMOVE)
            for index in indices
        )

    def set_diff_selection(
        self,
        anchor: TextPosition,
        focus: TextPosition,
        *,
        history_mode: bool = False,
        line_mode: bool = False,
    ) -> None:
        lines = self.diff_text_lines(history_mode=history_mode)
        if not lines:
            self.diff_selection = None
            return
        clamped_anchor = clamp_text_position(lines, anchor)
        clamped_focus = clamp_text_position(lines, focus)
        if line_mode:
            self.diff_selection = TextSelection(
                anchor=TextPosition(clamped_anchor.line, 0),
                focus=TextPosition(clamped_focus.line, len(lines[clamped_focus.line])),
                line_mode=True,
            )
        else:
            self.diff_selection = TextSelection(
                anchor=clamped_anchor, focus=clamped_focus, line_mode=False
            )

    def extend_diff_selection(
        self, focus: TextPosition, *, history_mode: bool = False, line_mode: bool | None = None
    ) -> None:
        lines = self.diff_text_lines(history_mode=history_mode)
        if not lines:
            self.diff_selection = None
            return
        if self.diff_selection is None:
            clamped = clamp_text_position(lines, focus)
            self.set_diff_selection(
                clamped, clamped, history_mode=history_mode, line_mode=bool(line_mode)
            )
            return
        use_line_mode = self.diff_selection.line_mode if line_mode is None else line_mode
        self.set_diff_selection(
            self.diff_selection.anchor, focus, history_mode=history_mode, line_mode=use_line_mode
        )

    def select_diff_word(self, line_index: int, column: int, *, history_mode: bool = False) -> None:
        lines = self.diff_text_lines(history_mode=history_mode)
        self.diff_selection = word_selection(lines, line_index, column)

    def select_diff_line(
        self, line_index: int, *, history_mode: bool = False, extend: bool = False
    ) -> None:
        lines = self.diff_text_lines(history_mode=history_mode)
        if not lines:
            self.diff_selection = None
            return
        if extend and self.diff_selection is not None:
            self.diff_selection = full_line_selection(
                lines, self.diff_selection.anchor.line, line_index
            )
        else:
            self.diff_selection = full_line_selection(lines, line_index)

    def select_all_diff_lines(self, *, history_mode: bool = False) -> None:
        lines = self.diff_text_lines(history_mode=history_mode)
        if not lines:
            self.diff_selection = None
            return
        self.diff_selection = full_line_selection(lines, 0, len(lines) - 1)

    def selected_diff_text(self, *, history_mode: bool = False) -> str:
        lines = self.diff_text_lines(history_mode=history_mode)
        if not lines:
            return ''
        if self.diff_selection is not None and not self.diff_selection.is_empty:
            return self.diff_selection.extract(lines)
        return '\n'.join(lines)

    def _reset_diff_scroll(self) -> None:
        self.diff_scroll_offset = 0.0
        self.target_diff_scroll_offset = 0.0
        self.diff_horizontal_scroll_offset = 0.0
        self.target_diff_horizontal_scroll_offset = 0.0

    def set_changes(
        self, items: tuple[GitChangeItem, ...], *, is_git_repo: bool, reset_diff_scroll: bool = True
    ) -> None:
        self.is_git_repo = is_git_repo
        self.items = items
        status_map: dict[str, str] = {}
        for change_item in items:
            if change_item.path not in status_map:
                status_map[change_item.path] = change_item.status_code
        self.status_by_path = status_map
        self.directory_status_by_path = aggregate_directory_statuses(status_map)

        filtered = self.filtered_items()
        if not filtered:
            self.selected_key = None
            self.list_scroll = 0
            if self.previewed_stash_ref is None:
                self.active_diff = ParsedDiff()
                self.diff_unavailable_file = None
                if reset_diff_scroll:
                    self._reset_diff_scroll()
            return

        if not any(change_item.key == self.selected_key for change_item in filtered):
            self.selected_key = filtered[0].key
        self._clamp_list_scroll()

    def filtered_items(self) -> list[GitChangeItem]:
        query = self.search_query.strip().lower()
        if not query:
            return list(self.items)
        return [
            change_item
            for change_item in self.items
            if query in change_item.path.lower()
            or query in change_item.name.lower()
            or query in change_item.status_label.lower()
            or query in change_item.scope
        ]

    def visible_rows(self) -> list[tuple[str, GitChangeItem | str]]:
        filtered = self.filtered_items()
        rows: list[tuple[str, GitChangeItem | str]] = []
        for scope in CHANGE_SCOPES:
            scoped_items = [change_item for change_item in filtered if change_item.scope == scope]
            if not scoped_items:
                continue
            rows.append(('section', f'{SCOPE_TITLES[scope]} ({len(scoped_items)})'))
            rows.extend(('item', change_item) for change_item in scoped_items)
        return rows

    def selected_item(self) -> GitChangeItem | None:
        filtered = self.filtered_items()
        if not filtered:
            return None
        for change_item in filtered:
            if change_item.key == self.selected_key:
                return change_item
        return filtered[0]

    def select_key(self, key: str) -> GitChangeItem | None:
        self.previewed_stash_ref = None
        for change_item in self.filtered_items():
            if change_item.key == key:
                self.selected_key = change_item.key
                self._ensure_selected_visible()
                return change_item
        return None

    def move_selection(self, delta: int) -> GitChangeItem | None:
        self.previewed_stash_ref = None
        filtered = self.filtered_items()
        if not filtered:
            self.selected_key = None
            return None
        current_index = 0
        for item_index, change_item in enumerate(filtered):
            if change_item.key == self.selected_key:
                current_index = item_index
                break
        next_index = max(0, min(current_index + delta, len(filtered) - 1))
        chosen = filtered[next_index]
        self.selected_key = chosen.key
        self._ensure_selected_visible()
        return chosen

    def set_search(self, query: str) -> None:
        self.search_query = query
        self.list_scroll = 0
        filtered = self.filtered_items()
        if not filtered:
            self.selected_key = None
            return
        if not any(change_item.key == self.selected_key for change_item in filtered):
            self.selected_key = filtered[0].key

    def clear_search(self) -> None:
        self.set_search('')

    def scroll_list(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        row_count = len(self.visible_rows())
        if visible_count is not None and visible_count > 0:
            maximum = max(0, row_count - visible_count)
        else:
            maximum = max(0, row_count - 1)
        self._list_scroll.scroll_by(delta, max_scroll=float(maximum), animated=animated)

    def scroll_commit_list(
        self, delta: float, visible_count: int | None = None, *, animated: bool = False
    ) -> None:
        commits = self.filtered_commits()
        extra = 1 if self.history_has_more else 0
        total = len(commits) + extra
        if visible_count is not None and visible_count > 0:
            maximum = max(0, total - visible_count)
        else:
            maximum = max(0, total - 1)
        self._commit_list_scroll.scroll_by(delta, max_scroll=float(maximum), animated=animated)

    def scroll_branch_dropdown(
        self, delta: float, *, max_scroll: int, animated: bool = False
    ) -> int:
        self._branch_dropdown_scroll.scroll_by(
            delta, max_scroll=float(max(0, max_scroll)), animated=animated
        )
        return self.branch_dropdown_scroll

    def _clamp_diff_scroll(self) -> None:
        max_vertical = self._max_diff_scroll()
        max_horizontal = self._max_diff_horizontal_scroll()
        self.diff_scroll_offset = max(0.0, min(self.diff_scroll_offset, max_vertical))
        self.target_diff_scroll_offset = max(0.0, min(self.target_diff_scroll_offset, max_vertical))
        self.diff_horizontal_scroll_offset = max(
            0.0, min(self.diff_horizontal_scroll_offset, max_horizontal)
        )
        self.target_diff_horizontal_scroll_offset = max(
            0.0, min(self.target_diff_horizontal_scroll_offset, max_horizontal)
        )

    def set_diff(
        self, parsed_diff: ParsedDiff, language: str, *, preserve_scroll: bool = False
    ) -> None:
        if (
            preserve_scroll
            and self.diff_unavailable_file is None
            and self.diff_language == language
            and self.active_diff == parsed_diff
        ):
            return
        self.active_diff = parsed_diff
        self.diff_language = language
        self.diff_unavailable_file = None
        if not preserve_scroll:
            self.diff_selection = None
        if preserve_scroll:
            self._clamp_diff_scroll()
        else:
            self._reset_diff_scroll()

    def show_diff_unavailable(self, path: str) -> None:
        self.active_diff = ParsedDiff()
        self.diff_language = DEFAULT_LANGUAGE
        self.diff_unavailable_file = Path(path).name
        self._reset_diff_scroll()

    def toggle_view_mode(self) -> bool:
        self.show_diff = not self.show_diff
        return self.show_diff

    def toggle_diff_side_by_side(self) -> bool:
        self.diff_side_by_side = not self.diff_side_by_side
        self._reset_diff_scroll()
        return self.diff_side_by_side

    def ensure_commit_visible(self, index: int) -> None:
        if index < self.commit_list_scroll:
            self.commit_list_scroll = max(0, index)
        elif index > self.commit_list_scroll + 14:
            self.commit_list_scroll = max(0, index - 14)

    def _hunk_scroll_indices(self, target_diff: ParsedDiff) -> tuple[int, ...]:
        if self.diff_side_by_side:
            return tuple(
                row_index
                for row_index, row in enumerate(build_side_by_side_rows(target_diff))
                if row.is_hunk
            )
        return target_diff.hunk_indices

    def current_hunk_position(self, *, diff: ParsedDiff | None = None) -> tuple[int, int]:
        target_diff = diff if diff is not None else self.active_diff
        hunks = self._hunk_scroll_indices(target_diff)
        if not hunks:
            return (0, 0)
        current_line = int(self.target_diff_scroll_offset)
        active_hunk = 1
        for hunk_position, line_index in enumerate(hunks, start=1):
            if line_index <= current_line:
                active_hunk = hunk_position
            else:
                break
        return (active_hunk, len(hunks))

    def jump_hunk(
        self, direction: int, animated: bool = False, *, diff: ParsedDiff | None = None
    ) -> int | None:
        target_diff = diff if diff is not None else self.active_diff
        hunks = self._hunk_scroll_indices(target_diff)
        if not hunks:
            return None
        current_line = round(self.target_diff_scroll_offset)
        target: int | None = None
        if direction > 0:
            for line_index in hunks:
                if line_index > current_line:
                    target = line_index
                    break
            if target is None:
                target = hunks[0]
        else:
            for line_index in reversed(hunks):
                if line_index < current_line:
                    target = line_index
                    break
            if target is None:
                target = hunks[-1]
        self.jump_diff_to(target, animated=animated, diff=target_diff)
        return target

    def _max_diff_scroll(self, diff: ParsedDiff | None = None) -> float:
        target_diff = diff if diff is not None else self.active_diff
        if self.diff_side_by_side:
            row_count = len(build_side_by_side_rows(target_diff))
            return float(max(0, row_count - 1))
        return float(max(0, len(target_diff.lines) - 1))

    def _max_diff_horizontal_scroll(
        self, visible_columns: int = 0, diff: ParsedDiff | None = None
    ) -> float:
        target_diff = diff if diff is not None else self.active_diff
        max_len = target_diff.max_line_length
        if visible_columns > 0:
            return float(max(0, max_len - visible_columns + 4))
        return float(max(0, max_len - 1))

    def scroll_diff(
        self, delta: float, animated: bool = False, *, diff: ParsedDiff | None = None
    ) -> None:
        maximum = self._max_diff_scroll(diff=diff)
        self.target_diff_scroll_offset = max(
            0.0, min(self.target_diff_scroll_offset + float(delta), maximum)
        )
        if not animated:
            self.diff_scroll_offset = self.target_diff_scroll_offset

    def scroll_diff_horizontal(
        self,
        delta: float,
        animated: bool = False,
        visible_columns: int = 0,
        *,
        diff: ParsedDiff | None = None,
    ) -> None:
        maximum = self._max_diff_horizontal_scroll(visible_columns=visible_columns, diff=diff)
        self.target_diff_horizontal_scroll_offset = max(
            0.0, min(self.target_diff_horizontal_scroll_offset + float(delta), maximum)
        )
        if not animated:
            self.diff_horizontal_scroll_offset = self.target_diff_horizontal_scroll_offset

    def jump_diff_to(
        self, line: float, animated: bool = False, *, diff: ParsedDiff | None = None
    ) -> None:
        maximum = self._max_diff_scroll(diff=diff)
        self.target_diff_scroll_offset = max(0.0, min(float(line), maximum))
        if not animated:
            self.diff_scroll_offset = self.target_diff_scroll_offset

    def jump_diff_horizontal(
        self,
        column: float,
        animated: bool = False,
        visible_columns: int = 0,
        *,
        diff: ParsedDiff | None = None,
    ) -> None:
        maximum = self._max_diff_horizontal_scroll(visible_columns=visible_columns, diff=diff)
        self.target_diff_horizontal_scroll_offset = max(0.0, min(float(column), maximum))
        if not animated:
            self.diff_horizontal_scroll_offset = self.target_diff_horizontal_scroll_offset

    def jump_diff_end(self, animated: bool = False, *, diff: ParsedDiff | None = None) -> None:
        self.jump_diff_to(self._max_diff_scroll(diff=diff), animated=animated, diff=diff)

    def tick(self, dt: float, animated: bool = True) -> None:
        self._list_scroll.tick(dt, animated=animated)
        self._branch_dropdown_scroll.tick(dt, animated=animated)
        self._commit_list_scroll.tick(dt, animated=animated)
        if not animated:
            self.diff_scroll_offset = self.target_diff_scroll_offset
            self.diff_horizontal_scroll_offset = self.target_diff_horizontal_scroll_offset
            return
        self.diff_scroll_offset = smooth_approach(
            self.diff_scroll_offset, self.target_diff_scroll_offset, dt, speed=SMOOTH_SCROLL_SPEED
        )
        self.diff_horizontal_scroll_offset = smooth_approach(
            self.diff_horizontal_scroll_offset,
            self.target_diff_horizontal_scroll_offset,
            dt,
            speed=SMOOTH_SCROLL_SPEED,
        )

    def _clamp_list_scroll(self) -> None:
        row_count = len(self.visible_rows())
        self.list_scroll = max(0, min(self.list_scroll, max(0, row_count - 1)))

    def _ensure_selected_visible(self) -> None:
        rows = self.visible_rows()
        for row_index, (row_kind, payload) in enumerate(rows):
            if (
                row_kind == 'item'
                and isinstance(payload, GitChangeItem)
                and payload.key == self.selected_key
            ):
                if row_index < self.list_scroll:
                    self.list_scroll = max(0, row_index - 1)
                return
