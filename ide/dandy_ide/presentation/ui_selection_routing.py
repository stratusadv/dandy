from dataclasses import dataclass

from dandy_ide.domain.explorer.editor import expand_tabs_line
from dandy_ide.domain.explorer.text_selection import word_bounds_in_line
from dandy_ide.domain.text.emoji import iter_grapheme_spans
from dandy_ide.domain.text.ui_selection import UiTextPoint, UiTextSelection, extract_selected_text
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SceneLayout,
    SelectableDocumentGeometry,
    SelectableLineHit,
    SelectableRunHit,
)
from dandy_ide.infrastructure.workspace_renderer.markdown_measure import _font_for_kind
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter
from dandy_ide.presentation.copy_routing import allowed_copy_scopes

UI_SELECTION_DRAG_THRESHOLD_PX = 4

_SURFACE_TO_COPY_SCOPE: dict[str, str] = {
    'discover': 'discover',
    'spec': 'spec',
    'plan': 'plan',
    'explore_markdown': 'explore',
    'deviation_inspector': 'deviation_inspector',
    'question_inspector': 'question_inspector',
}

_SURFACE_TO_SCROLL_TARGET: dict[str, str] = {
    'discover': 'discover_messages',
    'spec': 'spec_detail',
    'plan': 'plan_detail',
    'explore_markdown': 'explore_markdown',
    'deviation_inspector': 'deviation_inspector',
    'question_inspector': 'question_inspector',
}


@dataclass
class PendingUiSelectionDrag:
    surface: str
    scope_id: str
    anchor: UiTextPoint
    down_pos: tuple[int, int]
    shift_held: bool
    started_drag: bool = False
    had_existing_selection: bool = False


def surface_copy_scope(surface: str) -> str:
    return _SURFACE_TO_COPY_SCOPE.get(surface, surface)


def surface_scroll_target(surface: str) -> str | None:
    return _SURFACE_TO_SCROLL_TARGET.get(surface)


def hit_test_selectable_document(
    documents: dict[str, SelectableDocumentGeometry],
    position: tuple[int, int],
    rects: SceneLayout,
    *,
    require_line_hit: bool = False,
) -> SelectableDocumentGeometry | None:
    scopes = allowed_copy_scopes(rects)
    for surface in (
        'deviation_inspector',
        'question_inspector',
        'discover',
        'spec',
        'plan',
        'explore_markdown',
    ):
        if surface_copy_scope(surface) not in scopes:
            continue
        document = documents.get(surface)
        if document is None or not document.lines:
            continue
        if not document.clip_rect.collidepoint(position):
            continue
        if require_line_hit:
            if any(line.rect.collidepoint(position) for line in document.lines):
                return document
            continue
        return document
    return None


def _is_interactive_control_hit(
    surface: str, position: tuple[int, int], rects: SceneLayout
) -> bool:
    if surface == 'discover':
        widgets = rects['widgets'].get('discover', {})
        for _link, link_rect in widgets.get('link_buttons', ()):
            if link_rect.collidepoint(position):
                return True
        for _key, toggle_rect in widgets.get('diagram_toggle_buttons', ()):
            if toggle_rect.collidepoint(position):
                return True
        for _src, _title, expand_rect in widgets.get('diagram_expand_buttons', ()):
            if expand_rect.collidepoint(position):
                return True
        return False

    if surface == 'spec':
        widgets = rects['widgets'].get('spec', {})
        for _link, link_rect in widgets.get('link_buttons', ()):
            if link_rect.collidepoint(position):
                return True
        for key in (
            'source_chat_btn',
            'regenerate_zero_state',
            'validate_criteria',
            'suggest_criteria',
            'question_action',
            'question_banner',
            'add_criterion',
            'criterion_field',
        ):
            control_rect = widgets.get(key)
            if control_rect is not None and control_rect.collidepoint(position):
                return True
        for _crit_index, _row_rect, remove_rect in widgets.get('criteria_rows', ()):
            if remove_rect.collidepoint(position):
                return True
        for _key, toggle_rect in widgets.get('diagram_toggle_buttons', ()):
            if toggle_rect.collidepoint(position):
                return True
        for _src, _title, expand_rect in widgets.get('diagram_expand_buttons', ()):
            if expand_rect.collidepoint(position):
                return True
        return False

    if surface == 'plan':
        widgets = rects['widgets'].get('plan', {})
        for _link, link_rect in widgets.get('link_buttons', ()):
            if link_rect.collidepoint(position):
                return True
        for key in (
            'toggle_steer',
            'toggle_archived_tasks',
            'checkpoint_diff',
            'checkpoint_rollback',
            'steer_send',
            'steer_input',
            'add_task',
            'new_task_input',
        ):
            control_rect = widgets.get(key)
            if control_rect is not None and control_rect.collidepoint(position):
                return True
        for ack_rect in widgets.get('task_deviation_acks', {}).values():
            if ack_rect.collidepoint(position):
                return True
        for dev_rect in widgets.get('task_deviation_banners', {}).values():
            if dev_rect.collidepoint(position):
                return True
        for _task_id, _row_rect, status_rect in widgets.get('task_rows', ()):
            if status_rect.collidepoint(position):
                return True
        for _key, toggle_rect in widgets.get('diagram_toggle_buttons', ()):
            if toggle_rect.collidepoint(position):
                return True
        for _src, _title, expand_rect in widgets.get('diagram_expand_buttons', ()):
            if expand_rect.collidepoint(position):
                return True
        return False

    if surface == 'explore_markdown':
        widgets = rects['widgets'].get('explore', {})
        for _link, link_rect in widgets.get('link_buttons', ()):
            if link_rect.collidepoint(position):
                return True
        for _line, box_rect in widgets.get('markdown_checkboxes', ()):
            if box_rect.collidepoint(position):
                return True
        for _key, toggle_rect in widgets.get('diagram_toggle_buttons', ()):
            if toggle_rect.collidepoint(position):
                return True
        for _src, _title, expand_rect in widgets.get('diagram_expand_buttons', ()):
            if expand_rect.collidepoint(position):
                return True
        return False

    return False


def is_interactive_control_hit(surface: str, position: tuple[int, int], rects: SceneLayout) -> bool:
    return _is_interactive_control_hit(surface, position, rects)


def _offset_in_run(run: SelectableRunHit, target_x: int, painter: Painter) -> int:
    text = run.text
    if not text or target_x <= run.text_left:
        return run.text_start
    font = _font_for_kind(painter, run.font_kind)
    expand_tabs = run.font_kind == 'code' and '\t' in text

    def _measure_prefix(end_index: int) -> int:
        prefix = text[:end_index]
        return painter._measure_text(font, expand_tabs_line(prefix) if expand_tabs else prefix)

    rel_x = target_x - run.text_left
    full_width = _measure_prefix(len(text))
    if rel_x >= full_width:
        return run.text_end
    graphemes = iter_grapheme_spans(text)
    boundaries = [0, *(span_end for _span_start, span_end in graphemes)]
    low_index = 0
    high_index = len(boundaries) - 1
    while low_index < high_index:
        mid_index = (low_index + high_index + 1) // 2
        if _measure_prefix(boundaries[mid_index]) <= rel_x:
            low_index = mid_index
        else:
            high_index = mid_index - 1
    left_offset = boundaries[low_index]
    if low_index + 1 >= len(boundaries):
        return run.text_start + left_offset
    right_offset = boundaries[low_index + 1]
    left_width = _measure_prefix(left_offset)
    right_width = _measure_prefix(right_offset)
    if abs(rel_x - right_width) < abs(rel_x - left_width):
        return run.text_start + right_offset
    return run.text_start + left_offset


def _pick_line_for_position(
    lines: tuple[SelectableLineHit, ...], position: tuple[int, int]
) -> SelectableLineHit:
    pos_x, pos_y = position
    overlapping = [line for line in lines if line.rect.top <= pos_y <= line.rect.bottom]
    if overlapping:
        return min(
            overlapping,
            key=lambda line: (
                0
                if line.rect.left <= pos_x <= line.rect.right
                else min(abs(pos_x - line.rect.left), abs(pos_x - line.rect.right))
            ),
        )
    return min(
        lines,
        key=lambda line: (
            min(abs(pos_y - line.rect.top), abs(pos_y - line.rect.bottom)),
            0
            if line.rect.left <= pos_x <= line.rect.right
            else min(abs(pos_x - line.rect.left), abs(pos_x - line.rect.right)),
        ),
    )


def point_from_document(
    document: SelectableDocumentGeometry, position: tuple[int, int], painter: Painter
) -> UiTextPoint | None:
    if not document.lines:
        return None
    pos_x, pos_y = position
    if pos_y < document.clip_rect.top:
        first_line = document.lines[0]
        return UiTextPoint(item_id=first_line.item_id, offset=first_line.line_start)
    if pos_y > document.clip_rect.bottom:
        last_line = document.lines[-1]
        return UiTextPoint(item_id=last_line.item_id, offset=last_line.line_end)

    chosen_line = _pick_line_for_position(document.lines, position)
    if not chosen_line.runs:
        return UiTextPoint(item_id=chosen_line.item_id, offset=chosen_line.line_start)
    if pos_x <= chosen_line.runs[0].rect.left:
        return UiTextPoint(item_id=chosen_line.item_id, offset=chosen_line.line_start)
    if pos_x >= chosen_line.runs[-1].rect.right:
        return UiTextPoint(item_id=chosen_line.item_id, offset=chosen_line.line_end)

    chosen_run = chosen_line.runs[-1]
    for run in chosen_line.runs:
        if pos_x < run.rect.right:
            chosen_run = run
            break
    offset = _offset_in_run(chosen_run, pos_x, painter)
    return UiTextPoint(item_id=chosen_line.item_id, offset=offset)


def word_selection_in_document(
    document: SelectableDocumentGeometry, point: UiTextPoint
) -> UiTextSelection | None:
    item_text = dict(document.ordered_items).get(point.item_id)
    if not item_text:
        return None
    line_start = item_text.rfind('\n', 0, max(0, min(point.offset, len(item_text)))) + 1
    next_newline = item_text.find('\n', max(0, min(point.offset, len(item_text))))
    line_end = len(item_text) if next_newline == -1 else next_newline
    local_col = max(0, min(point.offset - line_start, max(0, line_end - line_start)))
    word_start, word_end = word_bounds_in_line(item_text[line_start:line_end], local_col)
    if word_start == word_end:
        return None
    return UiTextSelection(
        surface=document.surface,
        scope_id=document.scope_id,
        anchor=UiTextPoint(item_id=point.item_id, offset=line_start + word_start),
        focus=UiTextPoint(item_id=point.item_id, offset=line_start + word_end),
    )


def paragraph_selection_in_document(
    document: SelectableDocumentGeometry, point: UiTextPoint
) -> UiTextSelection | None:
    item_text = dict(document.ordered_items).get(point.item_id)
    if not item_text:
        return None
    clamped = max(0, min(point.offset, len(item_text)))
    line_start = item_text.rfind('\n', 0, clamped) + 1
    next_newline = item_text.find('\n', clamped)
    line_end = len(item_text) if next_newline == -1 else next_newline
    if line_start == line_end:
        return UiTextSelection(
            surface=document.surface,
            scope_id=document.scope_id,
            anchor=UiTextPoint(item_id=point.item_id, offset=0),
            focus=UiTextPoint(item_id=point.item_id, offset=len(item_text)),
        )
    return UiTextSelection(
        surface=document.surface,
        scope_id=document.scope_id,
        anchor=UiTextPoint(item_id=point.item_id, offset=line_start),
        focus=UiTextPoint(item_id=point.item_id, offset=line_end),
    )


def select_all_in_document(document: SelectableDocumentGeometry) -> UiTextSelection | None:
    if not document.ordered_items:
        return None
    first_id, _first_text = document.ordered_items[0]
    last_id, last_text = document.ordered_items[-1]
    return UiTextSelection(
        surface=document.surface,
        scope_id=document.scope_id,
        anchor=UiTextPoint(item_id=first_id, offset=0),
        focus=UiTextPoint(item_id=last_id, offset=len(last_text)),
    )


def extract_document_selection(
    selection: UiTextSelection | None,
    documents: dict[str, SelectableDocumentGeometry],
    rects: SceneLayout,
) -> str:
    if selection is None or selection.is_empty:
        return ''
    if surface_copy_scope(selection.surface) not in allowed_copy_scopes(rects):
        return ''
    document = documents.get(selection.surface)
    if document is None or document.scope_id != selection.scope_id:
        return ''
    return extract_selected_text(selection, document.ordered_items)
