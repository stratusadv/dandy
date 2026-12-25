from collections.abc import Sequence
from dataclasses import dataclass

from dandy_ide.domain.animation import smooth_approach
from dandy_ide.domain.explorer.text_selection import (
    TextPosition,
    TextSelection,
    clamp_text_position,
)

TAB_WIDTH = 4
MAX_UNDO_HISTORY = 200
UNDO_COALESCE_SECONDS = 0.65
CURSOR_BLINK_IDLE_DELAY = 0.55
CURSOR_BLINK_PERIOD = 1.06
CURSOR_HEAD_GLIDE_SPEED = 42.0
CURSOR_TRAIL_GLIDE_SPEED = 5.2
CURSOR_GLIDE_EPSILON = 0.04


def detect_line_ending(content: str) -> str:
    return '\r\n' if '\r\n' in content else '\n'


def detect_indent_unit(lines: Sequence[str]) -> str:
    tab_lines = 0
    space_widths: list[int] = []
    for line in lines[:400]:
        if not line or not line.strip():
            continue
        if line[0] == '\t':
            tab_lines += 1
        elif line[0] == ' ':
            count = len(line) - len(line.lstrip(' '))
            if count > 0:
                space_widths.append(count)
    if tab_lines > 0 and tab_lines >= len(space_widths):
        return '\t'
    if space_widths:
        two_space = sum(1 for w in space_widths if w == 2)
        four_space = sum(1 for w in space_widths if w == 4)
        odd_two = sum(1 for w in space_widths if w % 4 == 2)
        if two_space > 0 and odd_two >= max(1, four_space // 2):
            return '  '
    return '    '


def expand_tabs_line(line: str, tab_width: int = TAB_WIDTH) -> str:
    if '\t' not in line:
        return line
    parts: list[str] = []
    col = 0
    for ch in line:
        if ch == '\t':
            spaces = tab_width - (col % tab_width)
            parts.append(' ' * spaces)
            col += spaces
        else:
            parts.append(ch)
            col += 1
    return ''.join(parts)


def visual_column_for_index(line: str, char_index: int, tab_width: int = TAB_WIDTH) -> int:
    clamped = max(0, min(char_index, len(line)))
    if '\t' not in line[:clamped]:
        return clamped
    col = 0
    for ch in line[:clamped]:
        if ch == '\t':
            col += tab_width - (col % tab_width)
        else:
            col += 1
    return col


def char_index_for_visual_column(line: str, visual_col: int, tab_width: int = TAB_WIDTH) -> int:
    target = max(0, visual_col)
    if '\t' not in line:
        return min(target, len(line))
    col = 0
    for idx, ch in enumerate(line):
        if ch == '\t':
            step = tab_width - (col % tab_width)
            if target < col + step / 2.0:
                return idx
            col += step
        else:
            if target <= col:
                return idx
            col += 1
    return len(line)


def serialize_buffer(lines: Sequence[str], *, line_ending: str, trailing_newline: bool) -> str:
    if not lines:
        return ''
    if len(lines) == 1 and lines[0] == '' and not trailing_newline:
        return ''
    body = line_ending.join(lines)
    if trailing_newline:
        return body + line_ending
    return body


def _word_char_kind(ch: str) -> str:
    if ch.isalnum() or ch == '_':
        return 'word'
    if ch.isspace():
        return 'space'
    return 'punct'


def previous_word_column(line: str, column: int) -> int:
    idx = max(0, min(column, len(line)))
    while idx > 0 and line[idx - 1].isspace():
        idx -= 1
    if idx == 0:
        return 0
    kind = _word_char_kind(line[idx - 1])
    while idx > 0 and _word_char_kind(line[idx - 1]) == kind:
        idx -= 1
    return idx


def next_word_column(line: str, column: int) -> int:
    length = len(line)
    idx = max(0, min(column, length))
    while idx < length and line[idx].isspace():
        idx += 1
    if idx >= length:
        return length
    kind = _word_char_kind(line[idx])
    while idx < length and _word_char_kind(line[idx]) == kind:
        idx += 1
    return idx


@dataclass(frozen=True)
class EditSnapshot:
    lines: tuple[str, ...]
    cursor: TextPosition
    selection: TextSelection | None
    trailing_newline: bool


@dataclass(frozen=True)
class CaretVisual:
    head_line: float
    head_col: float
    trail_line: float
    trail_col: float
    visible: bool
    gliding: bool


class CodeEditorState:
    def __init__(self) -> None:
        self.editing: bool = False
        self.cursor: TextPosition = TextPosition(0, 0)
        self.preferred_column: int | None = None
        self.dirty: bool = False
        self.external_conflict: bool = False
        self.saved_content: str = ''
        self.line_ending: str = '\n'
        self.trailing_newline: bool = True
        self.indent_unit: str = '    '
        self.visual_line: float = 0.0
        self.visual_col: float = 0.0
        self.trail_line: float = 0.0
        self.trail_col: float = 0.0
        self.idle_seconds: float = 0.0
        self._target_visual_line: float = 0.0
        self._target_visual_col: float = 0.0
        self._undo_stack: list[EditSnapshot] = []
        self._redo_stack: list[EditSnapshot] = []
        self._last_group: str | None = None
        self._last_edit_time: float = 0.0

    def _compute_target_visual(self, lines: Sequence[str]) -> tuple[float, float]:
        if not lines:
            return (0.0, 0.0)
        line_idx = max(0, min(self.cursor.line, len(lines) - 1))
        vcol = visual_column_for_index(lines[line_idx], self.cursor.column)
        return (float(line_idx), float(vcol))

    def snap_cursor_visual(self, lines: Sequence[str]) -> None:
        target_line, target_col = self._compute_target_visual(lines)
        self._target_visual_line = target_line
        self._target_visual_col = target_col
        self.visual_line = target_line
        self.visual_col = target_col
        self.trail_line = target_line
        self.trail_col = target_col
        self.idle_seconds = 0.0

    def notify_cursor_activity(self, lines: Sequence[str]) -> None:
        target_line, target_col = self._compute_target_visual(lines)
        self._target_visual_line = target_line
        self._target_visual_col = target_col
        self.idle_seconds = 0.0

    @property
    def is_cursor_gliding(self) -> bool:
        if not self.editing:
            return False
        return (
            abs(self.visual_line - self._target_visual_line) > CURSOR_GLIDE_EPSILON
            or abs(self.visual_col - self._target_visual_col) > CURSOR_GLIDE_EPSILON
            or abs(self.trail_line - self._target_visual_line) > CURSOR_GLIDE_EPSILON
            or abs(self.trail_col - self._target_visual_col) > CURSOR_GLIDE_EPSILON
        )

    @property
    def is_cursor_visible(self) -> bool:
        if not self.editing:
            return False
        if self.is_cursor_gliding:
            return True
        if self.idle_seconds < CURSOR_BLINK_IDLE_DELAY:
            return True
        phase = (self.idle_seconds - CURSOR_BLINK_IDLE_DELAY) % CURSOR_BLINK_PERIOD
        return phase < (CURSOR_BLINK_PERIOD * 0.52)

    def caret_visual(self) -> CaretVisual:
        return CaretVisual(
            head_line=self.visual_line,
            head_col=self.visual_col,
            trail_line=self.trail_line,
            trail_col=self.trail_col,
            visible=self.is_cursor_visible,
            gliding=self.is_cursor_gliding,
        )

    def tick(self, dt: float, lines: Sequence[str], *, animated: bool = True) -> None:
        if not self.editing:
            return
        dt = max(0.0, dt)
        target_line, target_col = self._compute_target_visual(lines)
        self._target_visual_line = target_line
        self._target_visual_col = target_col
        if not animated:
            self.visual_line = target_line
            self.visual_col = target_col
            self.trail_line = target_line
            self.trail_col = target_col
        else:
            self.visual_line = smooth_approach(
                self.visual_line, target_line, dt, speed=CURSOR_HEAD_GLIDE_SPEED
            )
            self.visual_col = smooth_approach(
                self.visual_col, target_col, dt, speed=CURSOR_HEAD_GLIDE_SPEED
            )
            self.trail_line = smooth_approach(
                self.trail_line, target_line, dt, speed=CURSOR_TRAIL_GLIDE_SPEED
            )
            self.trail_col = smooth_approach(
                self.trail_col, target_col, dt, speed=CURSOR_TRAIL_GLIDE_SPEED
            )
            if abs(self.visual_line - target_line) <= CURSOR_GLIDE_EPSILON:
                self.visual_line = target_line
            if abs(self.visual_col - target_col) <= CURSOR_GLIDE_EPSILON:
                self.visual_col = target_col
            if abs(self.trail_line - target_line) <= CURSOR_GLIDE_EPSILON:
                self.trail_line = target_line
            if abs(self.trail_col - target_col) <= CURSOR_GLIDE_EPSILON:
                self.trail_col = target_col
        if not self.is_cursor_gliding:
            self.idle_seconds += dt
        else:
            self.idle_seconds = 0.0

    def reset_for_content(self, content: str, lines: Sequence[str]) -> None:
        self.editing = False
        self.cursor = TextPosition(0, 0)
        self.preferred_column = None
        self.dirty = False
        self.external_conflict = False
        self.saved_content = content
        self.line_ending = detect_line_ending(content)
        self.trailing_newline = content.endswith('\n') if content else True
        self.indent_unit = detect_indent_unit(lines)
        self.snap_cursor_visual(lines)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._last_group = None
        self._last_edit_time = 0.0

    def sync_clean_reload(self, content: str, lines: Sequence[str]) -> None:
        self.saved_content = content
        self.dirty = False
        self.external_conflict = False
        self.line_ending = detect_line_ending(content)
        self.trailing_newline = content.endswith('\n') if content else True
        self.indent_unit = detect_indent_unit(lines)
        self.cursor = clamp_text_position(lines, self.cursor)
        self.snap_cursor_visual(lines)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._last_group = None

    def clear_history(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._last_group = None

    def push_undo(
        self,
        lines: tuple[str, ...],
        selection: TextSelection | None,
        *,
        group: str | None = None,
        now: float = 0.0,
    ) -> None:
        coalesce = (
            group is not None
            and group == self._last_group
            and bool(self._undo_stack)
            and (now <= 0.0 or (now - self._last_edit_time) <= UNDO_COALESCE_SECONDS)
        )
        if not coalesce:
            self._undo_stack.append(
                EditSnapshot(
                    lines=lines,
                    cursor=self.cursor,
                    selection=selection,
                    trailing_newline=self.trailing_newline,
                )
            )
            if len(self._undo_stack) > MAX_UNDO_HISTORY:
                del self._undo_stack[0]
        self._redo_stack.clear()
        self._last_group = group
        self._last_edit_time = now

    def pop_undo(
        self, current_lines: tuple[str, ...], current_selection: TextSelection | None
    ) -> EditSnapshot | None:
        if not self._undo_stack:
            return None
        self._redo_stack.append(
            EditSnapshot(
                lines=current_lines,
                cursor=self.cursor,
                selection=current_selection,
                trailing_newline=self.trailing_newline,
            )
        )
        self._last_group = None
        return self._undo_stack.pop()

    def pop_redo(
        self, current_lines: tuple[str, ...], current_selection: TextSelection | None
    ) -> EditSnapshot | None:
        if not self._redo_stack:
            return None
        self._undo_stack.append(
            EditSnapshot(
                lines=current_lines,
                cursor=self.cursor,
                selection=current_selection,
                trailing_newline=self.trailing_newline,
            )
        )
        self._last_group = None
        return self._redo_stack.pop()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo_stack)
