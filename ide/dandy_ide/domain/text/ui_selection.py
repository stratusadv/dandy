from collections.abc import Sequence
from dataclasses import dataclass

from dandy_ide.domain.text.emoji import clamp_grapheme_boundary


@dataclass(frozen=True)
class UiTextPoint:
    item_id: str
    offset: int


@dataclass(frozen=True)
class UiTextSelection:
    surface: str
    scope_id: str
    anchor: UiTextPoint
    focus: UiTextPoint

    @property
    def is_empty(self) -> bool:
        return self.anchor == self.focus


def ordered_ui_selection(
    selection: UiTextSelection, item_order: dict[str, int]
) -> tuple[UiTextPoint, UiTextPoint] | None:
    anchor_rank = item_order.get(selection.anchor.item_id)
    focus_rank = item_order.get(selection.focus.item_id)
    if anchor_rank is None or focus_rank is None:
        return None
    if (anchor_rank, selection.anchor.offset) <= (focus_rank, selection.focus.offset):
        return (selection.anchor, selection.focus)
    return (selection.focus, selection.anchor)


def ui_selection_item_span(
    selection: UiTextSelection, item_id: str, item_length: int, item_order: dict[str, int]
) -> tuple[int, int] | None:
    if selection.is_empty:
        return None
    ordered = ordered_ui_selection(selection, item_order)
    if ordered is None:
        return None
    start_point, end_point = ordered
    item_rank = item_order.get(item_id)
    if item_rank is None:
        return None
    start_rank = item_order[start_point.item_id]
    end_rank = item_order[end_point.item_id]
    if item_rank < start_rank or item_rank > end_rank:
        return None
    if start_rank == end_rank:
        low_offset = max(0, min(start_point.offset, item_length))
        high_offset = max(0, min(end_point.offset, item_length))
        return (low_offset, high_offset) if low_offset < high_offset else None
    if item_rank == start_rank:
        low_offset = max(0, min(start_point.offset, item_length))
        return (low_offset, item_length) if low_offset < item_length else None
    if item_rank == end_rank:
        high_offset = max(0, min(end_point.offset, item_length))
        return (0, high_offset) if high_offset > 0 else None
    return (0, item_length) if item_length > 0 else None


def extract_selected_text(
    selection: UiTextSelection, ordered_items: Sequence[tuple[str, str]]
) -> str:
    if selection.is_empty or not ordered_items:
        return ''
    item_order = {item_id: index for index, (item_id, _text) in enumerate(ordered_items)}
    ordered = ordered_ui_selection(selection, item_order)
    if ordered is None:
        return ''
    start_point, end_point = ordered
    start_rank = item_order[start_point.item_id]
    end_rank = item_order[end_point.item_id]
    chunks: list[str] = []
    for item_rank in range(start_rank, end_rank + 1):
        _item_id, item_text = ordered_items[item_rank]
        if start_rank == end_rank:
            low_offset = clamp_grapheme_boundary(item_text, start_point.offset)
            high_offset = clamp_grapheme_boundary(item_text, end_point.offset, prefer_right=True)
            chunk = item_text[low_offset:high_offset]
        elif item_rank == start_rank:
            low_offset = clamp_grapheme_boundary(item_text, start_point.offset)
            chunk = item_text[low_offset:]
        elif item_rank == end_rank:
            high_offset = clamp_grapheme_boundary(item_text, end_point.offset, prefer_right=True)
            chunk = item_text[:high_offset]
        else:
            chunk = item_text
        if chunk:
            chunks.append(chunk)
    return '\n\n'.join(chunks)
