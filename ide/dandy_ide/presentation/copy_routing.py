from collections.abc import Sequence
from typing import TYPE_CHECKING

from dandy_ide.domain.explorer.editor import char_index_for_visual_column, expand_tabs_line
from dandy_ide.domain.explorer.text_selection import TextPosition, clamp_text_position
from dandy_ide.domain.text.emoji import iter_grapheme_spans
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    CopyTarget,
    SceneLayout,
    TextViewportMetrics,
)

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def allowed_copy_scopes(rects: SceneLayout) -> set[str]:
    """Return copy scopes eligible at the current modal/dropdown z-layer."""
    if rects['debug_inspector'] is not None:
        return {'debug_inspector'}
    if rects['palette'] is not None:
        return set()
    if rects['repo_search'] is not None:
        return set()
    if rects['deviation_inspector'] is not None:
        return {'deviation_inspector'}
    if rects['question_inspector'] is not None:
        return {'question_inspector'}
    if rects['tension_inspector'] is not None:
        return {'tension_inspector'}
    if rects['diagram_inspector'] is not None:
        return {'diagram_inspector'}
    if rects['keymap'] is not None:
        return set()
    if rects['settings'] is not None:
        return set()
    if rects['project_dropdown'] is not None:
        return {'project_dropdown'}
    if rects['branch_dropdown'] is not None:
        return {'branch_dropdown'}
    if rects['connection_dropdown'] is not None:
        return set()
    if rects['system_dropdown'] is not None:
        return set()
    return {'explore', 'discover', 'spec', 'console', 'top_bar'}


def hit_test_copy_target(
    targets: Sequence[CopyTarget],
    position: tuple[int, int],
    *,
    allowed_scopes: set[str] | None = None,
) -> CopyTarget | None:
    for target in reversed(targets):
        if allowed_scopes is not None and target.scope not in allowed_scopes:
            continue
        if target.rect.collidepoint(position):
            return target
    return None


def _column_for_non_ascii_line(line: str, target_x: float, painter: 'Painter') -> int:
    if not line or target_x <= 0:
        return 0
    font = painter.code_font
    graphemes = iter_grapheme_spans(line)
    boundaries = [0, *(span_end for _span_start, span_end in graphemes)]
    low_index = 0
    high_index = len(boundaries) - 1
    while low_index < high_index:
        mid_index = (low_index + high_index + 1) // 2
        prefix_width = painter._measure_text(font, expand_tabs_line(line[: boundaries[mid_index]]))
        if prefix_width <= target_x:
            low_index = mid_index
        else:
            high_index = mid_index - 1
    left_column = boundaries[low_index]
    if low_index + 1 >= len(boundaries):
        return left_column
    right_column = boundaries[low_index + 1]
    left_width = painter._measure_text(font, expand_tabs_line(line[:left_column]))
    right_width = painter._measure_text(font, expand_tabs_line(line[:right_column]))
    if abs(target_x - right_width) < abs(target_x - left_width):
        return right_column
    return left_column


def position_from_viewport(
    viewport: TextViewportMetrics,
    pos: tuple[int, int],
    lines: Sequence[str],
    *,
    painter: 'Painter | None' = None,
) -> TextPosition:
    if not lines:
        return TextPosition(0, 0)
    line_height = max(1, viewport.line_height)
    char_width = max(1, viewport.char_width)
    rel_y = pos[1] - viewport.origin_y
    if viewport.surface == 'console':
        slot = int(rel_y // line_height)
        line_index = viewport.visible_first_index + slot
    else:
        raw_line = viewport.scroll_y + (rel_y / float(line_height))
        line_index = int(raw_line) if raw_line >= 0 else 0
    line_index = max(0, min(line_index, len(lines) - 1))
    rel_x = pos[0] - viewport.origin_x + viewport.scroll_x_pixels
    line_text = lines[line_index]
    if painter is not None and not line_text.isascii():
        column = _column_for_non_ascii_line(line_text, float(rel_x), painter)
    else:
        visual_column = round(max(0.0, rel_x) / float(char_width))
        column = char_index_for_visual_column(line_text, visual_column)
    return clamp_text_position(lines, TextPosition(line_index, column))


def hit_test_selectable_viewport(
    viewports: dict[str, TextViewportMetrics], position: tuple[int, int], rects: SceneLayout
) -> TextViewportMetrics | None:
    scopes = allowed_copy_scopes(rects)
    if 'console' in scopes and 'console' in viewports:
        vp = viewports['console']
        if vp.text_rect.collidepoint(position):
            return vp
    if 'explore' in scopes:
        for key in ('diff', 'code'):
            vp = viewports.get(key)
            if vp is not None and vp.text_rect.collidepoint(position):
                return vp
    return None
