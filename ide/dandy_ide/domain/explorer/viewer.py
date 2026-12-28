from pathlib import Path
import re

from dandy_ide.domain.animation import smooth_approach
from dandy_ide.domain.explorer.editor import (
    CaretVisual,
    CodeEditorState,
    next_word_column,
    previous_word_column,
    serialize_buffer,
    visual_column_for_index,
)
from dandy_ide.domain.explorer.gutter_changes import FileGutterChanges
from dandy_ide.domain.explorer.image_preview import (
    ImageMetadata,
    ImagePreview,
    is_vector_image_path,
)
from dandy_ide.domain.explorer.text_selection import (
    TextPosition,
    TextSelection,
    clamp_text_position,
    full_line_selection,
    word_selection,
)
from dandy_ide.domain.text.emoji import next_grapheme_index, previous_grapheme_index
from dandy_ide.domain.highlight.languages import DEFAULT_LANGUAGE, language_for_path
from dandy_ide.domain.highlight.tokens import Token, tokenize


_MD_TASK_RE = re.compile(r'^([ \t]*)([-*+])([ \t]+)\[[ xX]\]([ \t]+)(.*)$')
_MD_UNORDERED_RE = re.compile(r'^([ \t]*)([-*+])([ \t]+)(.*)$')
_MD_ORDERED_RE = re.compile(r'^([ \t]*)(\d+)([.)])([ \t]+)(.*)$')
_MD_QUOTE_PREFIX_RE = re.compile(r'^([ \t]*)(>[ \t]?)(.*)$')


def _first_non_ws_col(lines: tuple[str, ...], line_index: int) -> int:
    if not lines or line_index < 0 or line_index >= len(lines):
        return 0
    line = lines[line_index]
    return len(line) - len(line.lstrip(' \t'))


class DocumentViewer:
    def __init__(self) -> None:
        self.selected_file: str | None = None
        self.content: str = ''
        self.lines: tuple[str, ...] = ()
        self.max_line_length: int = 0
        self.language: str = DEFAULT_LANGUAGE
        self.unavailable_file: str | None = None
        self.image_preview: ImagePreview | None = None
        self.gutter_changes: FileGutterChanges = FileGutterChanges()
        self.scroll_offset: float = 0.0
        self.target_scroll_offset: float = 0.0
        self.horizontal_scroll_offset: float = 0.0
        self.target_horizontal_scroll_offset: float = 0.0
        self._token_cache: dict[int, list[Token]] = {}
        self._indent_cache: dict[int, int] = {}
        self.text_selection: TextSelection | None = None
        self.selection_anchor_line: int | None = None
        self.selection_focus_line: int | None = None
        self.browse_cursor: TextPosition = TextPosition(0, 0)
        self.editor: CodeEditorState = CodeEditorState()

    @property
    def is_previewing_image(self) -> bool:
        return self.image_preview is not None and not self.image_preview.show_source

    @property
    def is_animating(self) -> bool:
        if self.image_preview is not None and self.image_preview.is_animating:
            return True
        if self.editor.is_cursor_gliding:
            return True
        return (
            abs(self.target_scroll_offset - self.scroll_offset) >= 1e-4
            or abs(self.target_horizontal_scroll_offset - self.horizontal_scroll_offset) >= 1e-4
        )

    @property
    def content_scroll(self) -> int:
        return int(self.scroll_offset)

    @property
    def horizontal_scroll(self) -> int:
        return int(self.horizontal_scroll_offset)

    @property
    def line_count(self) -> int:
        return len(self.lines)

    @property
    def browse_line(self) -> int:
        if not self.lines:
            return 0
        return max(0, min(self.browse_cursor.line, len(self.lines) - 1))

    def _clear_line_caches(self) -> None:
        self._token_cache.clear()
        self._indent_cache.clear()

    def _reset_scroll(self) -> None:
        self.scroll_offset = 0.0
        self.target_scroll_offset = 0.0
        self.horizontal_scroll_offset = 0.0
        self.target_horizontal_scroll_offset = 0.0

    def clear_selection(self) -> None:
        self.text_selection = None
        self.selection_anchor_line = None
        self.selection_focus_line = None

    @property
    def has_selection(self) -> bool:
        return self.text_selection is not None and not self.text_selection.is_empty

    @property
    def selected_line_range(self) -> tuple[int, int] | None:
        if self.text_selection is not None and not self.text_selection.is_empty:
            clamped = self.text_selection.clamped(self.lines)
            if clamped is not None and not clamped.is_empty:
                return clamped.line_range
        if (
            self.selection_anchor_line is None
            or self.selection_focus_line is None
            or not self.lines
        ):
            return None
        last = len(self.lines) - 1
        lo = max(0, min(self.selection_anchor_line, self.selection_focus_line, last))
        hi = max(0, min(max(self.selection_anchor_line, self.selection_focus_line), last))
        return (lo, hi)

    def set_text_selection(
        self, anchor: TextPosition, focus: TextPosition, *, line_mode: bool = False
    ) -> None:
        if not self.lines:
            self.clear_selection()
            return
        clamped_anchor = clamp_text_position(self.lines, anchor)
        clamped_focus = clamp_text_position(self.lines, focus)
        if line_mode:
            self.text_selection = TextSelection(
                anchor=TextPosition(clamped_anchor.line, 0),
                focus=TextPosition(clamped_focus.line, len(self.lines[clamped_focus.line])),
                line_mode=True,
            )
            self.selection_anchor_line = clamped_anchor.line
            self.selection_focus_line = clamped_focus.line
            self.browse_cursor = TextPosition(
                clamped_focus.line, _first_non_ws_col(self.lines, clamped_focus.line)
            )
        else:
            self.text_selection = TextSelection(
                anchor=clamped_anchor, focus=clamped_focus, line_mode=False
            )
            self.selection_anchor_line = clamped_anchor.line
            self.selection_focus_line = clamped_focus.line
            self.browse_cursor = clamped_focus

    def extend_text_selection(self, focus: TextPosition, *, line_mode: bool | None = None) -> None:
        if not self.lines:
            self.clear_selection()
            return
        if self.text_selection is None:
            clamped = clamp_text_position(self.lines, focus)
            self.set_text_selection(clamped, clamped, line_mode=bool(line_mode))
            return
        use_line_mode = self.text_selection.line_mode if line_mode is None else line_mode
        self.set_text_selection(self.text_selection.anchor, focus, line_mode=use_line_mode)

    def select_word(self, line_index: int, column: int) -> None:
        sel = word_selection(self.lines, line_index, column)
        if sel is None:
            self.clear_selection()
            return
        self.text_selection = sel
        self.selection_anchor_line = sel.anchor.line
        self.selection_focus_line = sel.focus.line
        self.browse_cursor = sel.focus

    def select_line(self, line_index: int, *, extend: bool = False) -> None:
        if not self.lines:
            self.clear_selection()
            return
        clamped = max(0, min(line_index, len(self.lines) - 1))
        if extend and self.selection_anchor_line is not None:
            anchor_line = max(0, min(self.selection_anchor_line, len(self.lines) - 1))
            self.selection_anchor_line = anchor_line
            self.selection_focus_line = clamped
            self.text_selection = full_line_selection(self.lines, anchor_line, clamped)
        else:
            self.selection_anchor_line = clamped
            self.selection_focus_line = clamped
            self.text_selection = full_line_selection(self.lines, clamped)
        self.browse_cursor = TextPosition(clamped, _first_non_ws_col(self.lines, clamped))

    def select_all_lines(self, *, line_bounds: tuple[int, int] | None = None) -> None:
        if not self.lines:
            self.clear_selection()
            return
        last = len(self.lines) - 1
        lo = 0 if line_bounds is None else max(0, min(line_bounds[0], last))
        hi = last if line_bounds is None else max(lo, min(line_bounds[1], last))
        self.selection_anchor_line = lo
        self.selection_focus_line = hi
        self.text_selection = full_line_selection(self.lines, lo, hi)

    def selected_text(self) -> str:
        if self.text_selection is not None and not self.text_selection.is_empty:
            return self.text_selection.extract(self.lines)
        span = self.selected_line_range
        if span is None:
            return self.content
        lo, hi = span
        return '\n'.join(self.lines[lo : hi + 1])

    def reset(self) -> None:
        self.selected_file = None
        self.content = ''
        self.lines = ()
        self.max_line_length = 0
        self.language = DEFAULT_LANGUAGE
        self.unavailable_file = None
        self.image_preview = None
        self.gutter_changes = FileGutterChanges()
        self.clear_selection()
        self.browse_cursor = TextPosition(0, 0)
        self.editor.reset_for_content('', ())
        self._clear_line_caches()
        self._reset_scroll()

    def open_file(self, path: str) -> None:
        self.selected_file = path
        self.language = language_for_path(path)
        self.unavailable_file = None
        self.image_preview = None
        self.gutter_changes = FileGutterChanges()
        self.clear_selection()
        self.browse_cursor = TextPosition(0, 0)
        self.editor.reset_for_content('', ())
        self._clear_line_caches()
        self._reset_scroll()

    def open_image(
        self, path: str, metadata: ImageMetadata, source_text: str | None = None
    ) -> ImagePreview:
        self.selected_file = path
        self.language = language_for_path(path)
        self.unavailable_file = None
        self.gutter_changes = FileGutterChanges()
        if source_text is not None:
            self.content = source_text
            self.lines = tuple(source_text.splitlines())
            self.max_line_length = max((len(line) for line in self.lines), default=0)
        else:
            self.content = ''
            self.lines = ()
            self.max_line_length = 0
        self.image_preview = ImagePreview(
            path=path,
            width=metadata.width,
            height=metadata.height,
            file_size_bytes=metadata.file_size_bytes,
            format_label=metadata.format_label,
            has_alpha=metadata.has_alpha,
            is_vector=is_vector_image_path(path),
            has_source=source_text is not None,
        )
        self._clear_line_caches()
        self._reset_scroll()
        return self.image_preview

    def show_unavailable(self, path: str) -> None:
        self.selected_file = path
        self.content = ''
        self.lines = ()
        self.max_line_length = 0
        self.language = DEFAULT_LANGUAGE
        self.unavailable_file = Path(path).name
        self.image_preview = None
        self.gutter_changes = FileGutterChanges()
        self._clear_line_caches()
        self._reset_scroll()

    def _clamp_scroll(self) -> None:
        max_vertical = self._max_scroll()
        max_horizontal = self._max_horizontal_scroll()
        self.scroll_offset = max(0.0, min(self.scroll_offset, max_vertical))
        self.target_scroll_offset = max(0.0, min(self.target_scroll_offset, max_vertical))
        self.horizontal_scroll_offset = max(0.0, min(self.horizontal_scroll_offset, max_horizontal))
        self.target_horizontal_scroll_offset = max(
            0.0, min(self.target_horizontal_scroll_offset, max_horizontal)
        )

    def set_content(self, content: str, *, preserve_scroll: bool = False) -> None:
        if preserve_scroll and self.unavailable_file is None and self.content == content:
            return
        self.content = content
        self.lines = tuple(content.splitlines())
        self.max_line_length = max((len(line) for line in self.lines), default=0)
        self.unavailable_file = None
        self._clear_line_caches()
        if preserve_scroll and self.editor.editing:
            self.editor.sync_clean_reload(content, self.lines)
            self.browse_cursor = clamp_text_position(self.lines, self.editor.cursor)
            self._clamp_scroll()
        else:
            self.editor.reset_for_content(content, self.lines)
            if preserve_scroll:
                self.browse_cursor = clamp_text_position(self.lines, self.browse_cursor)
                self._clamp_scroll()
            else:
                self.browse_cursor = TextPosition(0, _first_non_ws_col(self.lines, 0))
                self._reset_scroll()

    @property
    def is_editing(self) -> bool:
        return self.editor.editing

    @property
    def is_dirty(self) -> bool:
        return self.editor.dirty

    @property
    def external_conflict(self) -> bool:
        return self.editor.external_conflict

    @property
    def editor_cursor(self) -> TextPosition:
        return self.editor.cursor

    @property
    def editor_caret_visual(self) -> CaretVisual:
        return self.editor.caret_visual()

    @property
    def editor_cursor_visible(self) -> bool:
        return self.editor.is_cursor_visible

    def notify_editor_activity(self) -> None:
        if self.editor.editing:
            self.editor.notify_cursor_activity(self.lines)

    def can_edit(self) -> bool:
        return (
            self.selected_file is not None
            and self.unavailable_file is None
            and not self.is_previewing_image
        )

    def move_browse_line(self, delta: int, visible_lines: int, *, animated: bool = True) -> int:
        if not self.lines:
            self.browse_cursor = TextPosition(0, 0)
            return 0
        last_line = len(self.lines) - 1
        vis_rows = max(1, visible_lines)
        view_top = max(0, min(int(self.target_scroll_offset), last_line))
        view_bottom = min(last_line, view_top + vis_rows - 1)
        current_line = self.browse_line
        if current_line < view_top or current_line > view_bottom:
            base_line = min(last_line, view_top + vis_rows // 2)
            target_line = max(0, min(last_line, base_line + delta))
        else:
            target_line = max(0, min(last_line, current_line + delta))
        self.browse_cursor = TextPosition(target_line, _first_non_ws_col(self.lines, target_line))
        self.clear_selection()
        margin = min(3, max(0, (vis_rows - 1) // 4))
        if target_line < self.target_scroll_offset + margin:
            self.jump_to(float(max(0, target_line - margin)), animated=animated)
        elif target_line > self.target_scroll_offset + vis_rows - 1 - margin:
            self.jump_to(float(max(0, target_line - vis_rows + 1 + margin)), animated=animated)
        return target_line

    def page_browse_line(self, delta: int, visible_lines: int, *, animated: bool = True) -> int:
        if not self.lines:
            self.browse_cursor = TextPosition(0, 0)
            return 0
        last_line = len(self.lines) - 1
        vis_rows = max(1, visible_lines)
        view_top = max(0, min(int(self.target_scroll_offset), last_line))
        view_bottom = min(last_line, view_top + vis_rows - 1)
        current_line = self.browse_line
        if current_line < view_top or current_line > view_bottom:
            current_line = min(last_line, view_top + vis_rows // 2)
        self.scroll_content(float(delta), animated=animated)
        target_line = max(0, min(last_line, current_line + delta))
        new_top = max(0, min(int(self.target_scroll_offset), last_line))
        new_bottom = min(last_line, new_top + vis_rows - 1)
        target_line = max(new_top, min(new_bottom, target_line))
        self.browse_cursor = TextPosition(target_line, _first_non_ws_col(self.lines, target_line))
        self.clear_selection()
        return target_line

    def jump_browse_line(
        self, line_index: int, visible_lines: int | None = None, *, animated: bool = True
    ) -> int:
        if not self.lines:
            self.browse_cursor = TextPosition(0, 0)
            return 0
        last_line = len(self.lines) - 1
        target_line = max(0, min(last_line, line_index))
        self.browse_cursor = TextPosition(target_line, _first_non_ws_col(self.lines, target_line))
        self.clear_selection()
        if visible_lines is not None and target_line == last_line:
            scroll_target = max(0, last_line - max(1, visible_lines) + 2)
            self.jump_to(float(scroll_target), animated=animated)
        else:
            self.jump_to(float(target_line), animated=animated)
        return target_line

    def enter_edit_mode(
        self, cursor: TextPosition | None = None, *, visible_lines: int | None = None
    ) -> bool:
        if not self.can_edit():
            return False
        if not self.lines:
            self.lines = ('',)
        last_line = len(self.lines) - 1
        if cursor is not None:
            resolved = clamp_text_position(self.lines, cursor)
        elif self.text_selection is not None and not self.text_selection.is_empty:
            resolved = clamp_text_position(self.lines, self.text_selection.focus)
        else:
            browse = clamp_text_position(self.lines, self.browse_cursor)
            if visible_lines is not None:
                vis_rows = max(1, visible_lines)
                view_top = max(0, min(int(self.scroll_offset), last_line))
                view_bottom = min(last_line, view_top + vis_rows - 1)
                if view_top <= browse.line <= view_bottom:
                    resolved = browse
                else:
                    mid_line = min(last_line, view_top + vis_rows // 2)
                    resolved = TextPosition(mid_line, _first_non_ws_col(self.lines, mid_line))
            else:
                resolved = browse
        self.browse_cursor = resolved
        self.editor.editing = True
        self.editor.cursor = resolved
        self.editor.preferred_column = None
        self.editor.snap_cursor_visual(self.lines)
        return True

    def exit_edit_mode(self) -> None:
        if self.lines:
            self.browse_cursor = clamp_text_position(self.lines, self.editor.cursor)
        self.editor.editing = False
        self.editor.preferred_column = None

    def set_editor_cursor(self, position: TextPosition, *, clear_selection: bool = True) -> None:
        if not self.lines:
            self.lines = ('',)
        self.editor.cursor = clamp_text_position(self.lines, position)
        self.editor.preferred_column = None
        self.editor.notify_cursor_activity(self.lines)
        if clear_selection:
            self.clear_selection()

    def _apply_edited_lines(
        self,
        new_lines: list[str],
        new_cursor: TextPosition,
        *,
        new_selection: TextSelection | None = None,
    ) -> None:
        if not new_lines:
            new_lines = ['']
        self.lines = tuple(new_lines)
        self.max_line_length = max((len(line) for line in self.lines), default=0)
        self._clear_line_caches()
        self.content = serialize_buffer(
            self.lines,
            line_ending=self.editor.line_ending,
            trailing_newline=self.editor.trailing_newline,
        )
        self.editor.cursor = clamp_text_position(self.lines, new_cursor)
        self.editor.preferred_column = None
        self.editor.notify_cursor_activity(self.lines)
        self.text_selection = (
            new_selection.clamped(self.lines) if new_selection is not None else None
        )
        if self.text_selection is not None and not self.text_selection.is_empty:
            self.selection_anchor_line = self.text_selection.anchor.line
            self.selection_focus_line = self.text_selection.focus.line
        else:
            self.selection_anchor_line = None
            self.selection_focus_line = None
        self.editor.dirty = self.content != self.editor.saved_content

    def _delete_active_selection_into(
        self, lines: list[str]
    ) -> tuple[list[str], TextPosition, bool]:
        sel = self.text_selection
        if sel is None or sel.is_empty:
            return lines, clamp_text_position(lines, self.editor.cursor), False
        clamped = sel.clamped(lines)
        if clamped is None or clamped.is_empty:
            return lines, clamp_text_position(lines, self.editor.cursor), False
        start, end = clamped.ordered
        if clamped.line_mode:
            start = TextPosition(start.line, 0)
            end = TextPosition(end.line, len(lines[end.line]))
        if start.line == end.line:
            line = lines[start.line]
            lines[start.line] = line[: start.column] + line[end.column :]
            return lines, start, True
        merged = lines[start.line][: start.column] + lines[end.line][end.column :]
        lines[start.line : end.line + 1] = [merged]
        return lines, start, True

    def edit_insert_text(self, text: str, *, now: float = 0.0) -> bool:
        if not self.editor.editing or not text:
            return False
        normalized = text.replace('\r\n', '\n').replace('\r', '\n')
        if not self.lines:
            self.lines = ('',)
        is_single_word_char = (
            len(normalized) == 1
            and normalized != '\n'
            and (normalized.isalnum() or normalized == '_')
            and not self.has_selection
        )
        group = 'type_word' if is_single_word_char else None
        self.editor.push_undo(self.lines, self.text_selection, group=group, now=now)
        lines, pos, _had_sel = self._delete_active_selection_into(list(self.lines))
        parts = normalized.split('\n')
        current = lines[pos.line]
        before = current[: pos.column]
        after = current[pos.column :]
        if len(parts) == 1:
            lines[pos.line] = before + parts[0] + after
            new_cursor = TextPosition(pos.line, pos.column + len(parts[0]))
        else:
            inserted_lines = [before + parts[0], *parts[1:-1], parts[-1] + after]
            lines[pos.line : pos.line + 1] = inserted_lines
            new_cursor = TextPosition(pos.line + len(parts) - 1, len(parts[-1]))
        self._apply_edited_lines(lines, new_cursor)
        return True

    def edit_insert_newline(self, *, now: float = 0.0) -> bool:
        if not self.editor.editing:
            return False
        if not self.lines:
            self.lines = ('',)
        self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
        lines, pos, _had_sel = self._delete_active_selection_into(list(self.lines))
        current = lines[pos.line]
        before = current[: pos.column]
        after = current[pos.column :]

        if self.language == 'markdown':
            task_match = _MD_TASK_RE.match(before)
            if task_match is not None:
                indent, bullet, sp1, sp2, body = task_match.groups()
                if not body.strip() and not after.strip():
                    lines[pos.line] = indent
                    self._apply_edited_lines(lines, TextPosition(pos.line, len(indent)))
                    return True
                continuation = f'{indent}{bullet}{sp1}[ ]{sp2}'
                lines[pos.line : pos.line + 1] = [before, continuation + after]
                self._apply_edited_lines(lines, TextPosition(pos.line + 1, len(continuation)))
                return True

            unordered_match = _MD_UNORDERED_RE.match(before)
            if unordered_match is not None:
                indent, bullet, sp, body = unordered_match.groups()
                if not body.strip() and not after.strip():
                    lines[pos.line] = indent
                    self._apply_edited_lines(lines, TextPosition(pos.line, len(indent)))
                    return True
                continuation = f'{indent}{bullet}{sp}'
                lines[pos.line : pos.line + 1] = [before, continuation + after]
                self._apply_edited_lines(lines, TextPosition(pos.line + 1, len(continuation)))
                return True

            ordered_match = _MD_ORDERED_RE.match(before)
            if ordered_match is not None:
                indent, number_str, delim, sp, body = ordered_match.groups()
                if not body.strip() and not after.strip():
                    lines[pos.line] = indent
                    self._apply_edited_lines(lines, TextPosition(pos.line, len(indent)))
                    return True
                continuation = f'{indent}{int(number_str) + 1}{delim}{sp}'
                lines[pos.line : pos.line + 1] = [before, continuation + after]
                self._apply_edited_lines(lines, TextPosition(pos.line + 1, len(continuation)))
                return True

            quote_match = _MD_QUOTE_PREFIX_RE.match(before)
            if quote_match is not None:
                indent, marker, body = quote_match.groups()
                if not body.strip() and not after.strip():
                    lines[pos.line] = indent
                    self._apply_edited_lines(lines, TextPosition(pos.line, len(indent)))
                    return True
                continuation = f'{indent}{marker}'
                lines[pos.line : pos.line + 1] = [before, continuation + after]
                self._apply_edited_lines(lines, TextPosition(pos.line + 1, len(continuation)))
                return True

        leading_len = len(current) - len(current.lstrip(' \t'))
        indent = current[: min(leading_len, pos.column)]
        lines[pos.line : pos.line + 1] = [before, indent + after]
        self._apply_edited_lines(lines, TextPosition(pos.line + 1, len(indent)))
        return True

    def edit_backspace(
        self, *, by_word: bool = False, now: float = 0.0, line_bounds: tuple[int, int] | None = None
    ) -> bool:
        if not self.editor.editing:
            return False
        if not self.lines:
            return False
        if self.has_selection:
            self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
            lines, pos, _ = self._delete_active_selection_into(list(self.lines))
            self._apply_edited_lines(lines, pos)
            return True
        pos = clamp_text_position(self.lines, self.editor.cursor)
        min_line = 0 if line_bounds is None else max(0, line_bounds[0])
        if pos.line <= min_line and pos.column == 0:
            return False
        group = 'backspace' if not by_word and pos.column > 0 else None
        self.editor.push_undo(self.lines, self.text_selection, group=group, now=now)
        lines = list(self.lines)
        if pos.column == 0:
            prev_line = lines[pos.line - 1]
            new_col = len(prev_line)
            lines[pos.line - 1 : pos.line + 1] = [prev_line + lines[pos.line]]
            self._apply_edited_lines(lines, TextPosition(pos.line - 1, new_col))
            return True
        current = lines[pos.line]
        cut_start = (
            previous_word_column(current, pos.column)
            if by_word
            else previous_grapheme_index(current, pos.column)
        )
        lines[pos.line] = current[:cut_start] + current[pos.column :]
        self._apply_edited_lines(lines, TextPosition(pos.line, cut_start))
        return True

    def edit_delete_forward(
        self, *, by_word: bool = False, now: float = 0.0, line_bounds: tuple[int, int] | None = None
    ) -> bool:
        if not self.editor.editing or not self.lines:
            return False
        if self.has_selection:
            self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
            lines, pos, _ = self._delete_active_selection_into(list(self.lines))
            self._apply_edited_lines(lines, pos)
            return True
        pos = clamp_text_position(self.lines, self.editor.cursor)
        current = self.lines[pos.line]
        max_line = (
            len(self.lines) - 1 if line_bounds is None else min(len(self.lines) - 1, line_bounds[1])
        )
        if pos.line >= max_line and pos.column >= len(current):
            return False
        group = 'delete' if not by_word and pos.column < len(current) else None
        self.editor.push_undo(self.lines, self.text_selection, group=group, now=now)
        lines = list(self.lines)
        if pos.column >= len(current):
            lines[pos.line : pos.line + 2] = [current + lines[pos.line + 1]]
            self._apply_edited_lines(lines, pos)
            return True
        cut_end = (
            next_word_column(current, pos.column)
            if by_word
            else next_grapheme_index(current, pos.column)
        )
        lines[pos.line] = current[: pos.column] + current[cut_end:]
        self._apply_edited_lines(lines, pos)
        return True

    def edit_indent(self, *, dedent: bool = False, now: float = 0.0) -> bool:
        if not self.editor.editing:
            return False
        if not self.lines:
            self.lines = ('',)
        unit = '  ' if self.language == 'markdown' else self.editor.indent_unit
        sel = self.text_selection
        has_sel = sel is not None and not sel.is_empty
        if not dedent and not has_sel:
            pos = clamp_text_position(self.lines, self.editor.cursor)
            is_md_list = self.language == 'markdown' and (
                _MD_UNORDERED_RE.match(self.lines[pos.line]) is not None
                or _MD_ORDERED_RE.match(self.lines[pos.line]) is not None
            )
            if not is_md_list:
                return self.edit_insert_text(unit, now=now)
        self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
        lines = list(self.lines)
        if has_sel and sel is not None:
            clamped = sel.clamped(lines)
            assert clamped is not None
            lo, hi = clamped.line_range
            start_pos, end_pos = clamped.ordered
            if not clamped.line_mode and end_pos.column == 0 and hi > lo:
                hi -= 1
        else:
            pos = clamp_text_position(lines, self.editor.cursor)
            lo = hi = pos.line
            start_pos = end_pos = pos

        changed = False
        first_delta = 0
        last_delta = 0
        for idx in range(lo, hi + 1):
            line = lines[idx]
            if dedent:
                if line.startswith(unit):
                    removed = len(unit)
                elif line.startswith('\t'):
                    removed = 1
                else:
                    leading_spaces = len(line) - len(line.lstrip(' '))
                    removed = min(leading_spaces, len(unit) if unit != '\t' else 4)
                if removed > 0:
                    lines[idx] = line[removed:]
                    changed = True
                    delta = -removed
                else:
                    delta = 0
            else:
                lines[idx] = unit + line
                changed = True
                delta = len(unit)
            if idx == lo:
                first_delta = delta
            if idx == hi:
                last_delta = delta

        if not changed:
            return False
        if has_sel and sel is not None:
            new_start = TextPosition(start_pos.line, max(0, start_pos.column + first_delta))
            new_end = TextPosition(end_pos.line, max(0, end_pos.column + last_delta))
            new_sel = TextSelection(anchor=new_start, focus=new_end, line_mode=sel.line_mode)
            self._apply_edited_lines(lines, new_end, new_selection=new_sel)
        else:
            pos = clamp_text_position(lines, self.editor.cursor)
            new_cursor = TextPosition(pos.line, max(0, pos.column + first_delta))
            self._apply_edited_lines(lines, new_cursor)
        return True

    def edit_wrap_markdown(
        self,
        prefix: str,
        suffix: str | None = None,
        *,
        select_suffix_inner: str | None = None,
        now: float = 0.0,
    ) -> bool:
        """Wrap or unwrap the active selection with Markdown markers (or insert pair at caret)."""
        if not self.editor.editing:
            return False
        if not self.lines:
            self.lines = ('',)
        closing = prefix if suffix is None else suffix
        self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
        lines = list(self.lines)

        sel = self.text_selection
        if sel is not None and not sel.is_empty:
            clamped = sel.clamped(lines)
            if clamped is not None and not clamped.is_empty:
                start, end = clamped.ordered
                if clamped.line_mode:
                    start = TextPosition(start.line, 0)
                    end = TextPosition(end.line, len(lines[end.line]))
                if start.line == end.line:
                    line = lines[start.line]
                    selected = line[start.column : end.column]
                    if (
                        select_suffix_inner is None
                        and selected.startswith(prefix)
                        and selected.endswith(closing)
                        and len(selected) >= len(prefix) + len(closing)
                    ):
                        unwrapped = selected[len(prefix) : len(selected) - len(closing)]
                        lines[start.line] = line[: start.column] + unwrapped + line[end.column :]
                        new_end = TextPosition(start.line, start.column + len(unwrapped))
                        self._apply_edited_lines(
                            lines, new_end, new_selection=TextSelection(start, new_end)
                        )
                        return True
                    if (
                        select_suffix_inner is None
                        and start.column >= len(prefix)
                        and line[start.column - len(prefix) : start.column] == prefix
                        and line[end.column : end.column + len(closing)] == closing
                    ):
                        lines[start.line] = (
                            line[: start.column - len(prefix)]
                            + selected
                            + line[end.column + len(closing) :]
                        )
                        new_start = TextPosition(start.line, start.column - len(prefix))
                        new_end = TextPosition(start.line, new_start.column + len(selected))
                        self._apply_edited_lines(
                            lines, new_end, new_selection=TextSelection(new_start, new_end)
                        )
                        return True
                    wrapped = f'{prefix}{selected}{closing}'
                    lines[start.line] = line[: start.column] + wrapped + line[end.column :]
                    if select_suffix_inner and select_suffix_inner in closing:
                        inner_offset = closing.index(select_suffix_inner)
                        sel_start_col = start.column + len(prefix) + len(selected) + inner_offset
                        sel_end_col = sel_start_col + len(select_suffix_inner)
                        new_start = TextPosition(start.line, sel_start_col)
                        new_end = TextPosition(start.line, sel_end_col)
                        self._apply_edited_lines(
                            lines, new_end, new_selection=TextSelection(new_start, new_end)
                        )
                        return True
                    new_start = TextPosition(start.line, start.column + len(prefix))
                    new_end = TextPosition(start.line, new_start.column + len(selected))
                    self._apply_edited_lines(
                        lines, new_end, new_selection=TextSelection(new_start, new_end)
                    )
                    return True
                # Multi-line selection: wrap start and end directly.
                lines[start.line] = (
                    lines[start.line][: start.column] + prefix + lines[start.line][start.column :]
                )
                lines[end.line] = (
                    lines[end.line][: end.column] + closing + lines[end.line][end.column :]
                )
                new_cursor = TextPosition(end.line, end.column + len(closing))
                self._apply_edited_lines(lines, new_cursor)
                return True

        pos = clamp_text_position(lines, self.editor.cursor)
        line = lines[pos.line]
        lines[pos.line] = line[: pos.column] + prefix + closing + line[pos.column :]
        new_cursor = TextPosition(pos.line, pos.column + len(prefix))
        self._apply_edited_lines(lines, new_cursor)
        return True

    def edit_cut(self, *, now: float = 0.0, line_bounds: tuple[int, int] | None = None) -> str:
        if not self.editor.editing or not self.lines:
            return ''
        if self.has_selection:
            copied = self.selected_text()
            self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
            lines, pos, _ = self._delete_active_selection_into(list(self.lines))
            self._apply_edited_lines(lines, pos)
            return copied
        pos = clamp_text_position(self.lines, self.editor.cursor)
        copied = self.lines[pos.line]
        self.editor.push_undo(self.lines, self.text_selection, group=None, now=now)
        lines = list(self.lines)
        min_line = 0 if line_bounds is None else max(0, line_bounds[0])
        max_line = len(lines) - 1 if line_bounds is None else min(len(lines) - 1, line_bounds[1])
        if len(lines) == 1 or min_line >= max_line:
            lines[pos.line] = ''
            new_cursor = TextPosition(pos.line, 0)
        else:
            del lines[pos.line]
            new_cursor = TextPosition(min(pos.line, len(lines) - 1), 0)
        self._apply_edited_lines(lines, new_cursor)
        return copied

    def edit_move_cursor(
        self,
        *,
        delta_line: int = 0,
        delta_col: int = 0,
        by_word: bool = False,
        edge: str | None = None,
        extend_selection: bool = False,
        line_bounds: tuple[int, int] | None = None,
    ) -> None:
        if not self.lines:
            self.lines = ('',)
        pos = clamp_text_position(self.lines, self.editor.cursor)
        min_line = 0 if line_bounds is None else max(0, min(line_bounds[0], len(self.lines) - 1))
        max_line = (
            len(self.lines) - 1
            if line_bounds is None
            else max(min_line, min(line_bounds[1], len(self.lines) - 1))
        )
        anchor = (
            self.text_selection.anchor
            if (extend_selection and self.text_selection is not None)
            else pos
        )

        if (
            not extend_selection
            and self.has_selection
            and self.text_selection is not None
            and delta_line == 0
            and edge is None
            and not by_word
            and delta_col != 0
        ):
            start, end = self.text_selection.ordered
            target = start if delta_col < 0 else end
            self.editor.cursor = clamp_text_position(self.lines, target)
            self.editor.preferred_column = None
            self.editor.notify_cursor_activity(self.lines)
            self.clear_selection()
            return

        new_line = pos.line
        new_col = pos.column
        keep_preferred = False

        if edge == 'doc_start':
            new_line, new_col = min_line, 0
        elif edge == 'doc_end':
            new_line = max_line
            new_col = len(self.lines[new_line])
        elif edge == 'line_start':
            line_text = self.lines[pos.line]
            first_non_ws = len(line_text) - len(line_text.lstrip(' \t'))
            new_col = 0 if pos.column == first_non_ws else first_non_ws
        elif edge == 'line_end':
            new_col = len(self.lines[pos.line])
        elif delta_line != 0:
            keep_preferred = True
            pref = (
                self.editor.preferred_column
                if self.editor.preferred_column is not None
                else pos.column
            )
            self.editor.preferred_column = pref
            new_line = max(min_line, min(max_line, pos.line + delta_line))
            new_col = min(pref, len(self.lines[new_line]))
        elif delta_col < 0:
            if pos.column == 0:
                if pos.line > min_line:
                    new_line = pos.line - 1
                    new_col = len(self.lines[new_line])
            elif by_word:
                new_col = previous_word_column(self.lines[pos.line], pos.column)
            else:
                new_col = pos.column
                for _step in range(-delta_col):
                    new_col = previous_grapheme_index(self.lines[pos.line], new_col)
        elif delta_col > 0:
            line_len = len(self.lines[pos.line])
            if pos.column >= line_len:
                if pos.line < max_line:
                    new_line = pos.line + 1
                    new_col = 0
            elif by_word:
                new_col = next_word_column(self.lines[pos.line], pos.column)
            else:
                new_col = pos.column
                for _step in range(delta_col):
                    new_col = next_grapheme_index(self.lines[pos.line], new_col)

        new_pos = clamp_text_position(self.lines, TextPosition(new_line, new_col))
        self.editor.cursor = new_pos
        if not keep_preferred:
            self.editor.preferred_column = None
        self.editor.notify_cursor_activity(self.lines)
        if extend_selection:
            self.set_text_selection(anchor, new_pos, line_mode=False)
        else:
            self.clear_selection()

    def edit_undo(self) -> bool:
        if not self.editor.editing:
            return False
        snap = self.editor.pop_undo(self.lines, self.text_selection)
        if snap is None:
            return False
        self.editor.trailing_newline = snap.trailing_newline
        self._apply_edited_lines(list(snap.lines), snap.cursor, new_selection=snap.selection)
        return True

    def edit_redo(self) -> bool:
        if not self.editor.editing:
            return False
        snap = self.editor.pop_redo(self.lines, self.text_selection)
        if snap is None:
            return False
        self.editor.trailing_newline = snap.trailing_newline
        self._apply_edited_lines(list(snap.lines), snap.cursor, new_selection=snap.selection)
        return True

    def apply_direct_lines(self, new_lines: tuple[str, ...]) -> None:
        """Replace buffer lines directly (e.g. toggling a checkbox in Markdown Read mode)."""
        self.lines = new_lines or ('',)
        self.max_line_length = max((len(line) for line in self.lines), default=0)
        self._clear_line_caches()
        self.content = serialize_buffer(
            self.lines,
            line_ending=self.editor.line_ending,
            trailing_newline=self.editor.trailing_newline,
        )
        self.editor.dirty = self.content != self.editor.saved_content

    def mark_saved(self, saved_text: str) -> None:
        self.editor.saved_content = saved_text
        self.editor.dirty = False
        self.editor.external_conflict = False

    def discard_edits(self) -> None:
        saved = self.editor.saved_content
        was_editing = self.editor.editing
        self.content = saved
        self.lines = tuple(saved.splitlines())
        self.max_line_length = max((len(line) for line in self.lines), default=0)
        self._clear_line_caches()
        self.editor.reset_for_content(saved, self.lines)
        self.editor.editing = was_editing
        if was_editing and not self.lines:
            self.lines = ('',)
        self.clear_selection()
        self._clamp_scroll()

    def ensure_cursor_visible(
        self, visible_lines: int, visible_columns: int, *, animated: bool = False
    ) -> None:
        if not self.lines:
            return
        pos = clamp_text_position(self.lines, self.editor.cursor)
        vis_rows = max(1, visible_lines)
        top = self.target_scroll_offset
        if pos.line < top:
            self.jump_to(float(pos.line), animated=animated)
        elif pos.line >= top + vis_rows - 1:
            self.jump_to(float(max(0, pos.line - vis_rows + 2)), animated=animated)

        vis_cols = max(1, visible_columns)
        vcol = visual_column_for_index(self.lines[pos.line], pos.column)
        left = self.target_horizontal_scroll_offset
        if vcol < left:
            self.jump_horizontal(
                float(max(0, vcol - 2)), animated=animated, visible_columns=vis_cols
            )
        elif vcol >= left + vis_cols - 2:
            self.jump_horizontal(
                float(max(0, vcol - vis_cols + 4)), animated=animated, visible_columns=vis_cols
            )

    def set_gutter_changes(self, gutter_changes: FileGutterChanges) -> None:
        self.gutter_changes = gutter_changes

    def tokens_for_line(self, line_index: int) -> list[Token]:
        cached = self._token_cache.get(line_index)
        if cached is not None:
            return cached
        raw_line = self.lines[line_index]
        tokens = tokenize(raw_line, self.language)
        self._token_cache[line_index] = tokens
        return tokens

    def leading_spaces(self, line_index: int) -> int:
        cached = self._indent_cache.get(line_index)
        if cached is not None:
            return cached
        raw_line = self.lines[line_index]
        count = len(raw_line) - len(raw_line.lstrip(' '))
        self._indent_cache[line_index] = count
        return count

    def _max_scroll(self) -> float:
        return float(max(0, len(self.lines) - 1))

    def _max_horizontal_scroll(self, visible_columns: int = 0) -> float:
        if visible_columns > 0:
            return float(max(0, self.max_line_length - visible_columns + 4))
        return float(max(0, self.max_line_length - 1))

    def scroll_content(self, delta: float, animated: bool = False) -> None:
        maximum = self._max_scroll()
        self.target_scroll_offset = max(0.0, min(self.target_scroll_offset + float(delta), maximum))
        if not animated:
            self.scroll_offset = self.target_scroll_offset

    def scroll_horizontal(
        self, delta: float, animated: bool = False, visible_columns: int = 0
    ) -> None:
        maximum = self._max_horizontal_scroll(visible_columns=visible_columns)
        self.target_horizontal_scroll_offset = max(
            0.0, min(self.target_horizontal_scroll_offset + float(delta), maximum)
        )
        if not animated:
            self.horizontal_scroll_offset = self.target_horizontal_scroll_offset

    def jump_to(self, line: float, animated: bool = False) -> None:
        maximum = self._max_scroll()
        self.target_scroll_offset = max(0.0, min(float(line), maximum))
        if not animated:
            self.scroll_offset = self.target_scroll_offset

    def jump_horizontal(
        self, column: float, animated: bool = False, visible_columns: int = 0
    ) -> None:
        maximum = self._max_horizontal_scroll(visible_columns=visible_columns)
        self.target_horizontal_scroll_offset = max(0.0, min(float(column), maximum))
        if not animated:
            self.horizontal_scroll_offset = self.target_horizontal_scroll_offset

    def jump_end(self, animated: bool = False) -> None:
        self.jump_to(max(0, len(self.lines) - 1), animated=animated)

    def tick(self, dt: float, animated: bool = True) -> None:
        if self.image_preview is not None:
            self.image_preview.tick(dt, animated=animated)
        self.editor.tick(dt, self.lines, animated=animated)
        if not animated:
            self.scroll_offset = self.target_scroll_offset
            self.horizontal_scroll_offset = self.target_horizontal_scroll_offset
            return
        self.scroll_offset = smooth_approach(
            self.scroll_offset, self.target_scroll_offset, dt, speed=18.0
        )
        self.horizontal_scroll_offset = smooth_approach(
            self.horizontal_scroll_offset, self.target_horizontal_scroll_offset, dt, speed=18.0
        )
