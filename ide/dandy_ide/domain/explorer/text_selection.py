from collections.abc import Sequence
from dataclasses import dataclass

from dandy_ide.domain.text.emoji import (
    clamp_grapheme_boundary,
    iter_grapheme_spans,
    split_emoji_runs,
)


@dataclass(frozen=True, order=True)
class TextPosition:
    line: int
    column: int


def clamp_text_position(lines: Sequence[str], position: TextPosition) -> TextPosition:
    if not lines:
        return TextPosition(0, 0)
    line_index = max(0, min(position.line, len(lines) - 1))
    line_text = lines[line_index]
    column = clamp_grapheme_boundary(line_text, max(0, min(position.column, len(line_text))))
    return TextPosition(line_index, column)


def _char_class(ch: str) -> str:
    if ch.isalnum() or ch == '_':
        return 'word'
    if ch.isspace():
        return 'space'
    return 'punct'


def word_bounds_in_line(line: str, column: int) -> tuple[int, int]:
    if not line:
        return (0, 0)
    length = len(line)
    if not line.isascii():
        clamped_column = max(0, min(column, length - 1))
        for segment in split_emoji_runs(line):
            if segment.is_emoji and segment.start <= clamped_column < segment.end:
                return (segment.start, segment.end)
        graphemes = iter_grapheme_spans(line)
        target_index = 0
        for grapheme_index, (span_start, span_end) in enumerate(graphemes):
            if span_start <= clamped_column < span_end:
                target_index = grapheme_index
                break
        target_start, target_end = graphemes[target_index]
        target_kind = _char_class(line[target_start:target_end])
        start_grapheme = target_index
        while start_grapheme > 0:
            prev_start, prev_end = graphemes[start_grapheme - 1]
            prev_slice = line[prev_start:prev_end]
            if any(seg.is_emoji for seg in split_emoji_runs(prev_slice)):
                break
            if _char_class(prev_slice) != target_kind:
                break
            start_grapheme -= 1
        end_grapheme = target_index + 1
        while end_grapheme < len(graphemes):
            next_start, next_end = graphemes[end_grapheme]
            next_slice = line[next_start:next_end]
            if any(seg.is_emoji for seg in split_emoji_runs(next_slice)):
                break
            if _char_class(next_slice) != target_kind:
                break
            end_grapheme += 1
        return (graphemes[start_grapheme][0], graphemes[end_grapheme - 1][1])
    idx = max(0, min(column, length - 1))
    if column >= length > 0:
        idx = length - 1
    kind = _char_class(line[idx])
    start = idx
    while start > 0 and _char_class(line[start - 1]) == kind:
        start -= 1
    end = idx + 1
    while end < length and _char_class(line[end]) == kind:
        end += 1
    return (start, end)


@dataclass(frozen=True)
class TextSelection:
    anchor: TextPosition
    focus: TextPosition
    line_mode: bool = False

    @property
    def is_empty(self) -> bool:
        return not self.line_mode and self.anchor == self.focus

    @property
    def ordered(self) -> tuple[TextPosition, TextPosition]:
        if self.anchor <= self.focus:
            return (self.anchor, self.focus)
        return (self.focus, self.anchor)

    @property
    def line_range(self) -> tuple[int, int]:
        start, end = self.ordered
        return (start.line, end.line)

    def clamped(self, lines: Sequence[str]) -> 'TextSelection | None':
        if not lines:
            return None
        anchor = clamp_text_position(lines, self.anchor)
        focus = clamp_text_position(lines, self.focus)
        if self.line_mode:
            lo = min(anchor.line, focus.line)
            hi = max(anchor.line, focus.line)
            return TextSelection(
                anchor=TextPosition(lo, 0), focus=TextPosition(hi, len(lines[hi])), line_mode=True
            )
        return TextSelection(anchor=anchor, focus=focus, line_mode=False)

    def line_column_span(self, line_index: int, line_length: int) -> tuple[int, int] | None:
        if self.is_empty:
            return None
        start, end = self.ordered
        if line_index < start.line or line_index > end.line:
            return None
        if self.line_mode:
            return (0, line_length)
        if start.line == end.line:
            lo = max(0, min(start.column, line_length))
            hi = max(0, min(end.column, line_length))
            return (lo, hi) if lo < hi else None
        if line_index == start.line:
            lo = max(0, min(start.column, line_length))
            return (lo, line_length)
        if line_index == end.line:
            hi = max(0, min(end.column, line_length))
            return (0, hi)
        return (0, line_length)

    def extract(self, lines: Sequence[str]) -> str:
        if not lines or self.is_empty:
            return ''
        clamped = self.clamped(lines)
        if clamped is None or clamped.is_empty:
            return ''
        start, end = clamped.ordered
        if clamped.line_mode:
            return '\n'.join(lines[start.line : end.line + 1])
        if start.line == end.line:
            return lines[start.line][start.column : end.column]
        parts = [lines[start.line][start.column :]]
        parts.extend(lines[start.line + 1 : end.line])
        parts.append(lines[end.line][: end.column])
        return '\n'.join(parts)


def full_line_selection(
    lines: Sequence[str], start_line: int, end_line: int | None = None
) -> TextSelection | None:
    if not lines:
        return None
    last = len(lines) - 1
    anchor_line = max(0, min(start_line, last))
    focus_line = anchor_line if end_line is None else max(0, min(end_line, last))
    return TextSelection(
        anchor=TextPosition(anchor_line, 0),
        focus=TextPosition(focus_line, len(lines[focus_line])),
        line_mode=True,
    )


def word_selection(lines: Sequence[str], line_index: int, column: int) -> TextSelection | None:
    if not lines:
        return None
    clamped_line = max(0, min(line_index, len(lines) - 1))
    start_col, end_col = word_bounds_in_line(lines[clamped_line], column)
    if start_col == end_col:
        return full_line_selection(lines, clamped_line)
    return TextSelection(
        anchor=TextPosition(clamped_line, start_col),
        focus=TextPosition(clamped_line, end_col),
        line_mode=False,
    )
