from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.explorer import extract_markdown_outline
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SelectableDocumentGeometry,
    SelectableLineHit,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import (
    MeasuredMarkdown,
    draw_markdown,
    selection_span_for_item,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.measure import (
    measure_markdown_text,
    parse_markdown_cached,
)

if TYPE_CHECKING:
    from dandy_ide.domain.discover.links import IdeLink
    from dandy_ide.domain.explorer import Explorer
    from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_OUTLINE_MIN_VIEWPORT_WIDTH = 560
_MAX_PROSE_WIDTH = 720


def _active_outline_line(outline_lines: tuple[int, ...], top_visible_line: int) -> int | None:
    if not outline_lines:
        return None
    active = outline_lines[0]
    for start_line in outline_lines:
        if start_line <= top_visible_line:
            active = start_line
        else:
            break
    return active


def draw_markdown_reader(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    reader = explorer.markdown_reader
    viewer_body: pygame.Rect = widgets['viewer_body']

    link_buttons: list[tuple[IdeLink, pygame.Rect]] = []
    checkbox_buttons: list[tuple[int, pygame.Rect]] = []
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]] = []
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]] = []
    block_rects: list[tuple[int, pygame.Rect]] = []
    outline_rows: list[tuple[int, pygame.Rect]] = []

    widgets['link_buttons'] = link_buttons
    widgets['markdown_checkboxes'] = checkbox_buttons
    widgets['diagram_toggle_buttons'] = diagram_toggle_buttons
    widgets['diagram_expand_buttons'] = diagram_expand_buttons
    widgets['markdown_blocks'] = block_rects
    widgets['markdown_outline_rows'] = outline_rows

    pygame.draw.rect(painter.surface, theme.background, viewer_body)

    raw_blocks = (
        parse_markdown_cached(painter, explorer.content, reflow_paragraphs=True)
        if explorer.content
        else ()
    )
    outline_items = extract_markdown_outline(raw_blocks)

    min_outline_viewer_w = painter.scaled_pixels(_OUTLINE_MIN_VIEWPORT_WIDTH)
    show_outline = (
        reader.outline_open
        and len(outline_items) >= 2
        and viewer_body.width >= min_outline_viewer_w
    )
    outline_rect: pygame.Rect | None = None
    if show_outline:
        outline_w = min(
            painter.scaled_pixels(196), max(painter.scaled_pixels(148), viewer_body.width // 4)
        )
        outline_rect = pygame.Rect(
            viewer_body.right - outline_w, viewer_body.top, outline_w, viewer_body.height
        )
        doc_area = pygame.Rect(
            viewer_body.left,
            viewer_body.top,
            max(40, viewer_body.width - outline_w - 1),
            viewer_body.height,
        )
    else:
        doc_area = viewer_body.copy()

    widgets['markdown_doc_area'] = doc_area

    if not explorer.content.strip():
        edit_key = painter.hint_key('explore_edit')
        empty_msg = (
            f'Empty Markdown document — press {edit_key} to start writing'
            if edit_key
            else 'Empty Markdown document'
        )
        painter.centered(empty_msg, doc_area, theme.muted, small=True)
        return

    # measured: lock prose wrapping to the settled target panel width during slide animations so
    # multi-page Markdown files hit _markdown_measure_cache instead of re-wrapping every frame.
    settled_viewer_width = max(
        viewer_body.width, int(widgets.get('target_viewer_width', viewer_body.width))
    )
    settled_show_outline = (
        reader.outline_open
        and len(outline_items) >= 2
        and settled_viewer_width >= min_outline_viewer_w
    )
    if settled_show_outline:
        settled_outline_w = min(
            painter.scaled_pixels(196), max(painter.scaled_pixels(148), settled_viewer_width // 4)
        )
        settled_doc_width = max(40, settled_viewer_width - settled_outline_w - 1)
    else:
        settled_doc_width = settled_viewer_width

    scrollbar_reserve = painter.scaled_pixels(14)
    min_side_pad = painter.scaled_pixels(24)
    available_prose = max(120, settled_doc_width - 2 * min_side_pad - scrollbar_reserve)
    prose_width = min(available_prose, painter.scaled_pixels(_MAX_PROSE_WIDTH))
    prose_left = doc_area.left + max(
        min_side_pad, (doc_area.width - scrollbar_reserve - prose_width) // 2
    )
    top_pad = painter.scaled_pixels(18)
    bottom_pad = painter.scaled_pixels(36)
    block_gap = painter.scaled_pixels(12)

    measured = measure_markdown_text(
        painter,
        explorer.content,
        prose_width,
        diagram_source_keys=reader.diagram_source_keys,
        reflow_paragraphs=True,
    )

    block_positions: list[tuple[int, int]] = []
    cursor_doc_y = top_pad
    for idx, block in enumerate(measured.blocks):
        if idx > 0:
            cursor_doc_y += block_gap
        block_positions.append((cursor_doc_y, block.height))
        cursor_doc_y += block.height

    total_doc_height = cursor_doc_y + bottom_pad
    max_scroll = max(0.0, float(total_doc_height - doc_area.height))
    reader.clamp_scroll(max_scroll)

    if reader.pending_scroll_to_line is not None:
        target_line = reader.pending_scroll_to_line
        reader.pending_scroll_to_line = None
        target_doc_y: int | None = None
        for idx, block in enumerate(measured.blocks):
            if block.start_line <= target_line <= block.end_line:
                target_doc_y = block_positions[idx][0]
                break
            if block.start_line >= target_line:
                target_doc_y = block_positions[idx][0]
                break
        if target_doc_y is None and block_positions:
            target_doc_y = block_positions[-1][0]
        if target_doc_y is not None:
            margin = painter.scaled_pixels(18)
            reader.jump_to(max(0.0, float(target_doc_y - margin)), animated=False)

    scroll_y = reader.scroll_offset
    top_visible_line: int | None = None
    previous_clip = painter.surface.get_clip()
    effective_clip = doc_area.clip(previous_clip)

    selectable_lines: list[SelectableLineHit] = []
    md_scope_id = explorer.selected_file or ''
    md_item_order = {'md:doc': 0}
    md_selection_span = selection_span_for_item(
        painter, 'explore_markdown', md_scope_id, 'md:doc', len(measured.plain_text), md_item_order
    )

    if effective_clip.width > 0 and effective_clip.height > 0:
        painter.surface.set_clip(effective_clip)
        try:
            top_threshold = effective_clip.top + painter.scaled_pixels(24)
            for idx, block in enumerate(measured.blocks):
                doc_y, height = block_positions[idx]
                screen_y = doc_area.top + doc_y - round(scroll_y)
                screen_bottom = screen_y + height
                if top_visible_line is None and screen_bottom >= top_threshold:
                    top_visible_line = block.start_line
                if screen_bottom < effective_clip.top:
                    continue
                if screen_y > effective_clip.bottom:
                    break

                hit_rect = pygame.Rect(
                    prose_left - painter.scaled_pixels(6),
                    screen_y - painter.scaled_pixels(2),
                    prose_width + painter.scaled_pixels(12),
                    height + painter.scaled_pixels(4),
                )
                clipped_hit = hit_rect.clip(effective_clip)
                if clipped_hit.width > 0 and clipped_hit.height > 0:
                    block_rects.append((block.start_line, clipped_hit))

                draw_markdown(
                    painter,
                    MeasuredMarkdown(
                        blocks=(block,), height=block.height, plain_text=measured.plain_text
                    ),
                    prose_left,
                    screen_y,
                    prose_width,
                    effective_clip,
                    link_buttons=link_buttons,
                    checkbox_buttons=checkbox_buttons,
                    diagram_toggle_buttons=diagram_toggle_buttons,
                    diagram_expand_buttons=diagram_expand_buttons,
                    mouse_pos=mouse_pos,
                    copy_scope='explore',
                    selection_item_id='md:doc',
                    selection_span=md_selection_span,
                    selection_collector=selectable_lines,
                )
        finally:
            painter.surface.set_clip(previous_clip)

    if measured.plain_text:
        painter.register_selectable_document(
            SelectableDocumentGeometry(
                surface='explore_markdown',
                scope_id=md_scope_id,
                clip_rect=effective_clip.copy(),
                ordered_items=(('md:doc', measured.plain_text),),
                lines=tuple(selectable_lines),
            )
        )

    if top_visible_line is not None:
        reader.top_visible_line = top_visible_line

    if max_scroll > 0.5 and doc_area.height > 20:
        visible_ratio = min(1.0, doc_area.height / max(1.0, float(total_doc_height)))
        bar_h = max(painter.scaled_pixels(24), int(doc_area.height * visible_ratio))
        bar_y = doc_area.top + int(
            (doc_area.height - bar_h) * min(1.0, scroll_y / max(1.0, max_scroll))
        )
        bar_w = painter.scaled_pixels(4)
        v_track = pygame.Rect(doc_area.right - bar_w - 3, doc_area.top, bar_w, doc_area.height)
        v_thumb = pygame.Rect(v_track.left, bar_y, bar_w, bar_h)
        v_hot = painter.active_scrollbar == 'explore_markdown_v' or (
            mouse_pos is not None
            and v_track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
        )
        bar_col = (
            theme.accent if (v_hot or explorer.focus_area == 'viewer') else theme.border_strong
        )
        pygame.draw.rect(painter.surface, bar_col, v_thumb, border_radius=2)
        painter.register_scrollbar(
            'explore_markdown_v',
            v_track,
            v_thumb,
            max_scroll=max_scroll,
            current_scroll=scroll_y,
            orientation='vertical',
        )

    if outline_rect is not None:
        _draw_outline_rail(
            painter,
            outline_rect,
            outline_items,
            top_visible_line=reader.top_visible_line,
            accent=accent,
            outline_rows=outline_rows,
            mouse_pos=mouse_pos,
        )


def _draw_outline_rail(
    painter: Painter,
    outline_rect: pygame.Rect,
    outline_items: tuple,
    *,
    top_visible_line: int,
    accent: tuple[int, int, int],
    outline_rows: list[tuple[int, pygame.Rect]],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, outline_rect)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (outline_rect.left, outline_rect.top),
        (outline_rect.left, outline_rect.bottom),
        1,
    )

    pad_x = painter.scaled_pixels(10)
    header_h = painter.scaled_pixels(26)
    header_rect = pygame.Rect(
        outline_rect.left + pad_x,
        outline_rect.top + painter.scaled_pixels(6),
        max(10, outline_rect.width - 2 * pad_x),
        header_h,
    )
    painter.clipped('OUTLINE', header_rect, theme.muted, small=True, pad=0, font=painter.hint_font)

    min_level = min((item.level for item in outline_items), default=1)
    active_line = _active_outline_line(
        tuple(item.start_line for item in outline_items), top_visible_line
    )

    row_h = painter.scaled_pixels(22)
    row_gap = painter.scaled_pixels(2)
    indent_step = painter.scaled_pixels(10)
    cursor_y = header_rect.bottom + painter.scaled_pixels(2)
    bottom_limit = outline_rect.bottom - painter.scaled_pixels(8)
    bar_w = max(2, painter.scaled_pixels(2))

    visible_outline = []
    for item in outline_items:
        if cursor_y + row_h > bottom_limit:
            break
        row_rect = pygame.Rect(
            outline_rect.left + painter.scaled_pixels(4),
            cursor_y,
            max(10, outline_rect.width - painter.scaled_pixels(8)),
            row_h,
        )
        outline_rows.append((item.start_line, row_rect))
        visible_outline.append((item, row_rect))
        cursor_y += row_h + row_gap

    hovered_outline_idx = hovered_vertical_row_index(mouse_pos, [r for _item, r in visible_outline])
    for row_idx, (item, row_rect) in enumerate(visible_outline):
        is_active = item.start_line == active_line
        is_hovered = row_idx == hovered_outline_idx
        if is_active:
            pygame.draw.rect(
                painter.surface,
                theme.selected_row,
                row_rect,
                border_radius=painter.scaled_pixels(4),
            )
            pygame.draw.rect(
                painter.surface,
                accent,
                pygame.Rect(
                    row_rect.left,
                    row_rect.top + painter.scaled_pixels(3),
                    bar_w,
                    max(4, row_rect.height - painter.scaled_pixels(6)),
                ),
                border_radius=1,
            )
        elif is_hovered:
            pygame.draw.rect(
                painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
            )

        depth = max(0, min(3, item.level - min_level))
        text_left = row_rect.left + painter.scaled_pixels(8) + depth * indent_step
        text_rect = pygame.Rect(
            text_left,
            row_rect.top,
            max(10, row_rect.right - text_left - painter.scaled_pixels(6)),
            row_rect.height,
        )
        text_color = (
            accent if is_active else (theme.text if (is_hovered or depth == 0) else theme.muted)
        )
        painter.clipped(
            item.title,
            text_rect,
            text_color,
            small=True,
            pad=0,
            font=painter.small_font if depth == 0 else painter.hint_font,
        )
