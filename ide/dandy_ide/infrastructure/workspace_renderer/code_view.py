from collections.abc import Sequence
import math

import pygame

from dandy_ide.domain.explorer import (
    GUTTER_ADDED,
    GUTTER_MODIFIED,
    CaretVisual,
    FileGutterChanges,
    TextPosition,
    TextSelection,
    expand_tabs_line,
)
from dandy_ide.domain.highlight import DEFAULT_LANGUAGE, Token, tokenize
from dandy_ide.infrastructure.workspace_renderer.geometry import SelectableLineHit, SelectableRunHit
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


CODE_LINE_GAP = 3
_TOKEN_CACHE_LIMIT = 2048


def _cached_tokenize(painter: Painter, line: str, language: str) -> list[Token]:
    key = (language, line)
    cached = painter._token_cache.get(key)
    if cached is not None:
        painter._token_cache.move_to_end(key)
        return cached
    resolved = tokenize(line, language)
    if len(painter._token_cache) >= _TOKEN_CACHE_LIMIT:
        painter._token_cache.popitem(last=False)
    painter._token_cache[key] = resolved
    return resolved


def code_line_height(painter: Painter) -> int:
    return painter.code_font.get_height() + painter.scaled_pixels(CODE_LINE_GAP)


def code_block_header_height(painter: Painter) -> int:
    return painter.scaled_pixels(24)


def code_gutter_width(painter: Painter, total_lines: int) -> int:
    digit_count = max(2, len(str(max(1, total_lines))))
    digits_width = painter._measure_text(painter.code_font, '9' * digit_count)
    return digits_width + painter.scaled_pixels(16)


def measure_code_block_height(painter: Painter, line_count: int) -> int:
    header_height = code_block_header_height(painter)
    body_pad_y = painter.scaled_pixels(6)
    effective_lines = max(1, line_count)
    return header_height + 2 * body_pad_y + effective_lines * code_line_height(painter) + 2


def draw_code_line(
    painter: Painter,
    raw_line: str,
    language: str,
    line_rect: pygame.Rect,
    *,
    space_width: int = 0,  # noqa: ARG001
    scroll_x_pixels: int = 0,
    tokens: list[Token] | None = None,
) -> None:
    if '\t' in raw_line:
        display_line = expand_tabs_line(raw_line)
        resolved_tokens = _cached_tokenize(painter, display_line, language)
    else:
        resolved_tokens = (
            tokens if tokens is not None else _cached_tokenize(painter, raw_line, language)
        )
    painter.tokens(
        resolved_tokens,
        line_rect,
        small=True,
        pad=0,
        scroll_x=scroll_x_pixels,
        font=painter.code_font,
    )


def draw_code_viewport(
    painter: Painter,
    viewer_body: pygame.Rect,
    gutter: pygame.Rect,
    code_area: pygame.Rect,
    lines: Sequence[str],
    language: str,
    *,
    first_line: int = 0,
    visible_lines: int | None = None,
    fractional_offset: int = 0,
    scroll_x_pixels: int = 0,
    top_padding: int | None = None,
    code_left_pad: int | None = None,
    code_right_pad: int | None = None,
    bottom_reserve: int = 0,
    gutter_changes: FileGutterChanges | None = None,
    include_git_indicator: bool = True,
    blame_lines: dict[int, str] | None = None,
    line_tokens: Sequence[list[Token]] | None = None,
    selected_line_range: tuple[int, int] | None = None,
    text_selection: TextSelection | None = None,
    search_matches_by_line: dict[int, list[tuple[int, int, bool]]] | None = None,
    cursor_pos: TextPosition | None = None,
    cursor_visible: bool = True,
    caret_visual: CaretVisual | None = None,
    active_line: int | None = None,
    active_line_focused: bool = False,
) -> None:
    theme = painter.theme
    line_height = code_line_height(painter)
    space_width = painter.space_width(painter.code_font)
    resolved_top_pad = painter.scaled_pixels(8) if top_padding is None else top_padding
    resolved_left_pad = painter.scaled_pixels(8) if code_left_pad is None else code_left_pad
    resolved_right_pad = painter.scaled_pixels(22) if code_right_pad is None else code_right_pad
    code_origin_x = code_area.left + resolved_left_pad
    code_viewport_width = max(1, code_area.width - resolved_left_pad - resolved_right_pad)
    total_lines = len(lines)
    row_count = visible_lines if visible_lines is not None else max(0, total_lines - first_line)

    code_clip_rect = pygame.Rect(
        viewer_body.left,
        viewer_body.top,
        viewer_body.width,
        max(0, viewer_body.height - bottom_reserve),
    )

    indicator_width = max(3, painter.scaled_pixels(3))
    indicator_x = gutter.right - indicator_width - painter.scaled_pixels(1)
    number_right_edge = (
        indicator_x - painter.scaled_pixels(6)
        if include_git_indicator
        else gutter.right - painter.scaled_pixels(8)
    )
    deletion_seams: list[int] = []

    previous_clip = painter.surface.get_clip()
    effective_clip = code_clip_rect.clip(previous_clip)
    if effective_clip.width <= 0 or effective_clip.height <= 0:
        return
    painter.surface.set_clip(effective_clip)
    try:
        for row_index in range(row_count):
            line_index = first_line + row_index
            if line_index >= total_lines:
                break
            one_based_line = line_index + 1
            row_y = viewer_body.top + resolved_top_pad + row_index * line_height - fractional_offset
            if row_y + line_height < effective_clip.top:
                continue
            if row_y > effective_clip.bottom:
                break

            is_active_row = (cursor_pos is not None and cursor_pos.line == line_index) or (
                cursor_pos is None and active_line is not None and active_line == line_index
            )
            if is_active_row and (text_selection is None or text_selection.is_empty):
                pygame.draw.rect(
                    painter.surface,
                    theme.surface,
                    pygame.Rect(code_area.left, row_y, code_area.width, line_height),
                )

            if text_selection is not None and not text_selection.is_empty:
                if text_selection.line_mode:
                    lo, hi = text_selection.line_range
                    if lo <= line_index <= hi:
                        pygame.draw.rect(
                            painter.surface,
                            theme.text_selection,
                            pygame.Rect(code_area.left, row_y, code_area.width, line_height),
                        )
                else:
                    raw_line = lines[line_index]
                    col_span = text_selection.line_column_span(line_index, len(raw_line))
                    if col_span is not None:
                        start_col, end_col = col_span
                        sx0 = (
                            code_origin_x
                            + painter._measure_text(
                                painter.code_font, expand_tabs_line(raw_line[:start_col])
                            )
                            - scroll_x_pixels
                        )
                        sx1 = (
                            code_origin_x
                            + painter._measure_text(
                                painter.code_font, expand_tabs_line(raw_line[:end_col])
                            )
                            - scroll_x_pixels
                        )
                        _sel_start, sel_end = text_selection.ordered
                        if line_index < sel_end.line:
                            sx1 += space_width
                        vis_left = max(code_area.left, sx0)
                        vis_right = min(code_area.right, sx1)
                        if vis_right > vis_left:
                            pygame.draw.rect(
                                painter.surface,
                                theme.text_selection,
                                pygame.Rect(
                                    vis_left, row_y, max(2, vis_right - vis_left), line_height
                                ),
                                border_radius=2,
                            )
            elif (
                selected_line_range is not None
                and selected_line_range[0] <= line_index <= selected_line_range[1]
            ):
                pygame.draw.rect(
                    painter.surface,
                    theme.text_selection,
                    pygame.Rect(code_area.left, row_y, code_area.width, line_height),
                )

            if search_matches_by_line is not None:
                line_matches = search_matches_by_line.get(line_index)
                if line_matches:
                    raw_line = lines[line_index]
                    for start_col, end_col, is_current in line_matches:
                        mx0 = (
                            code_origin_x
                            + painter._measure_text(painter.code_font, raw_line[:start_col])
                            - scroll_x_pixels
                        )
                        mx1 = (
                            code_origin_x
                            + painter._measure_text(painter.code_font, raw_line[:end_col])
                            - scroll_x_pixels
                        )
                        if mx1 > code_area.left and mx0 < code_area.right:
                            hl_color = theme.accent if is_current else theme.warning
                            hl_rect = pygame.Rect(
                                max(code_area.left, mx0),
                                row_y + 1,
                                max(2, min(code_area.right, mx1) - max(code_area.left, mx0)),
                                max(4, line_height - 2),
                            )
                            pygame.draw.rect(
                                painter.surface, theme.selected_row, hl_rect, border_radius=2
                            )
                            pygame.draw.rect(
                                painter.surface,
                                hl_color,
                                hl_rect,
                                width=2 if is_current else 1,
                                border_radius=2,
                            )

            if cursor_pos is not None and cursor_pos.line == line_index:
                number_color = theme.accent
            elif cursor_pos is None and active_line is not None and active_line == line_index:
                number_color = theme.accent if active_line_focused else theme.text
            else:
                number_color = theme.color('code_line_number')
            number_surface = painter.glyphs(painter.code_font, str(one_based_line), number_color)
            number_x = number_right_edge - number_surface.get_width()
            painter.surface.blit(
                number_surface, (number_x, row_y + (line_height - number_surface.get_height()) // 2)
            )

            if gutter_changes is not None:
                gutter_kind = gutter_changes.kind_for_line(one_based_line)
                if gutter_kind == GUTTER_ADDED:
                    pygame.draw.rect(
                        painter.surface,
                        theme.color('git_added'),
                        (indicator_x, row_y, indicator_width, line_height),
                    )
                elif gutter_kind == GUTTER_MODIFIED:
                    pygame.draw.rect(
                        painter.surface,
                        theme.color('git_modified'),
                        (indicator_x, row_y, indicator_width, line_height),
                    )

                if one_based_line == 1 and gutter_changes.has_deletion_at_top():
                    deletion_seams.append(row_y + max(3, painter.scaled_pixels(3)))
                if gutter_changes.has_deletion_after(one_based_line):
                    deletion_seams.append(row_y + line_height)

            line_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
            precomputed_tokens = (
                line_tokens[line_index]
                if line_tokens is not None and line_index < len(line_tokens)
                else None
            )
            draw_code_line(
                painter,
                lines[line_index],
                language,
                line_rect,
                space_width=space_width,
                scroll_x_pixels=scroll_x_pixels,
                tokens=precomputed_tokens,
            )
            if blame_lines:
                blame_label = blame_lines.get(one_based_line)
                if blame_label:
                    text_end_x = (
                        code_origin_x
                        + painter._measure_text(
                            painter.code_font, expand_tabs_line(lines[line_index])
                        )
                        - scroll_x_pixels
                        + painter.scaled_pixels(20)
                    )
                    blame_surf = painter.glyphs(painter.hint_font, blame_label, theme.muted)
                    blame_x = min(
                        code_area.right - blame_surf.get_width() - painter.scaled_pixels(12),
                        max(
                            text_end_x,
                            code_area.right - blame_surf.get_width() - painter.scaled_pixels(12),
                        ),
                    )
                    if blame_x >= text_end_x:
                        painter.surface.blit(
                            blame_surf,
                            (blame_x, row_y + (line_height - blame_surf.get_height()) // 2),
                        )

        if cursor_pos is not None:
            _draw_editor_caret(
                painter,
                lines,
                viewer_body=viewer_body,
                code_area=code_area,
                effective_clip=effective_clip,
                code_origin_x=code_origin_x,
                resolved_top_pad=resolved_top_pad,
                line_height=line_height,
                space_width=space_width,
                first_line=first_line,
                fractional_offset=fractional_offset,
                scroll_x_pixels=scroll_x_pixels,
                cursor_pos=cursor_pos,
                cursor_visible=cursor_visible,
                caret_visual=caret_visual,
            )

        if deletion_seams:
            triangle_width = max(5, painter.scaled_pixels(5))
            triangle_half_height = max(4, painter.scaled_pixels(4))
            triangle_tip_x = gutter.right - painter.scaled_pixels(1)
            triangle_left_x = triangle_tip_x - triangle_width
            delete_color = theme.color('git_deleted')
            for seam_y in deletion_seams:
                pygame.draw.polygon(
                    painter.surface,
                    delete_color,
                    [
                        (triangle_left_x, seam_y - triangle_half_height),
                        (triangle_tip_x, seam_y),
                        (triangle_left_x, seam_y + triangle_half_height),
                    ],
                )
    finally:
        painter.surface.set_clip(previous_clip)


def _blend_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * factor),
        round(first[1] + (second[1] - first[1]) * factor),
        round(first[2] + (second[2] - first[2]) * factor),
    )


def _draw_editor_caret(
    painter: Painter,
    lines: Sequence[str],
    *,
    viewer_body: pygame.Rect,
    code_area: pygame.Rect,
    effective_clip: pygame.Rect,
    code_origin_x: int,
    resolved_top_pad: int,
    line_height: int,
    space_width: int,
    first_line: int,
    fractional_offset: int,
    scroll_x_pixels: int,
    cursor_pos: TextPosition,
    cursor_visible: bool,
    caret_visual: CaretVisual | None,
) -> None:
    theme = painter.theme
    cursor_color = theme.cursor
    caret_w = max(2, painter.scaled_pixels(2))
    caret_h = max(4, line_height - 2)
    visible = caret_visual.visible if caret_visual is not None else cursor_visible

    if caret_visual is not None:
        head_x = code_origin_x + caret_visual.head_col * space_width - scroll_x_pixels
        head_y = (
            viewer_body.top
            + resolved_top_pad
            + (caret_visual.head_line - first_line) * line_height
            - fractional_offset
        )
        trail_x = code_origin_x + caret_visual.trail_col * space_width - scroll_x_pixels
        trail_y = (
            viewer_body.top
            + resolved_top_pad
            + (caret_visual.trail_line - first_line) * line_height
            - fractional_offset
        )
    else:
        raw_line = lines[cursor_pos.line] if 0 <= cursor_pos.line < len(lines) else ''
        prefix = expand_tabs_line(raw_line[: cursor_pos.column])
        head_x = float(
            code_origin_x + painter._measure_text(painter.code_font, prefix) - scroll_x_pixels
        )
        head_y = float(
            viewer_body.top
            + resolved_top_pad
            + (cursor_pos.line - first_line) * line_height
            - fractional_offset
        )
        trail_x, trail_y = head_x, head_y

    dx = head_x - trail_x
    dy = head_y - trail_y
    dist = math.hypot(dx, dy)

    if dist < 1.5:
        if not visible:
            return
        if 0 <= cursor_pos.line < len(lines):
            raw_line = lines[cursor_pos.line]
            prefix = expand_tabs_line(raw_line[: cursor_pos.column])
            draw_x = (
                code_origin_x + painter._measure_text(painter.code_font, prefix) - scroll_x_pixels
            )
            draw_y = (
                viewer_body.top
                + resolved_top_pad
                + (cursor_pos.line - first_line) * line_height
                - fractional_offset
            )
        else:
            draw_x = round(head_x)
            draw_y = round(head_y)
        if (
            code_area.left <= draw_x <= code_area.right - 1
            and draw_y + line_height >= effective_clip.top
            and draw_y <= effective_clip.bottom
        ):
            pygame.draw.rect(
                painter.surface, cursor_color, pygame.Rect(draw_x, draw_y + 1, caret_w, caret_h)
            )
        return

    clip_bounds = code_area.clip(effective_clip)
    if clip_bounds.width <= 0 or clip_bounds.height <= 0:
        return
    pad = max(6, painter.scaled_pixels(8))
    min_x = math.floor(min(head_x, trail_x)) - pad
    max_x = math.ceil(max(head_x, trail_x) + caret_w) + pad
    min_y = math.floor(min(head_y, trail_y)) - pad
    max_y = math.ceil(max(head_y, trail_y) + line_height) + pad
    box = pygame.Rect(min_x, min_y, max(1, max_x - min_x), max(1, max_y - min_y)).clip(clip_bounds)
    if box.width <= 0 or box.height <= 0:
        return

    overlay = painter.acquire_scratch_surface('caret_trail', box.width, box.height)
    hx = head_x - box.left
    hy = head_y - box.top
    tx = trail_x - box.left
    ty = trail_y - box.top

    half_h = caret_h / 2.0
    h_cx = hx + caret_w * 0.5
    h_cy = hy + 1.0 + half_h
    t_cx = tx + caret_w * 0.5
    t_cy = ty + 1.0 + half_h

    is_light = theme.is_light
    glow_color = _blend_rgb(cursor_color, (255, 255, 255), 0.48 if not is_light else 0.42)
    body_color = _blend_rgb(cursor_color, (255, 255, 255), 0.56 if not is_light else 0.48)
    core_color = _blend_rgb(cursor_color, (255, 255, 255), 0.88 if not is_light else 0.78)
    glow_alpha = 36 if not is_light else 42
    far_ribbon_alpha = 44 if not is_light else 48
    near_ribbon_alpha = 90 if not is_light else 94
    far_core_alpha = 115 if not is_light else 110
    near_core_alpha = 215 if not is_light else 195

    m_cx = (t_cx + h_cx) * 0.5
    m_cy = (t_cy + h_cy) * 0.5

    nx = -dy / dist
    ny = dx / dist
    bloom_head_r = max(4.5, half_h * 0.62)
    bloom_tail_r = 1.2
    bloom_quad = [
        (t_cx + nx * bloom_tail_r, t_cy + ny * bloom_tail_r),
        (h_cx + nx * bloom_head_r, h_cy + ny * bloom_head_r),
        (h_cx - nx * bloom_head_r, h_cy - ny * bloom_head_r),
        (t_cx - nx * bloom_tail_r, t_cy - ny * bloom_tail_r),
    ]
    pygame.draw.polygon(overlay, (*glow_color, glow_alpha), bloom_quad)

    if abs(dx) >= 2.0:
        tail_h = max(1.0, half_h * 0.12)
        mid_h = half_h * 0.54
        far_quad = [
            (t_cx, t_cy - tail_h),
            (m_cx, m_cy - mid_h),
            (m_cx, m_cy + mid_h),
            (t_cx, t_cy + tail_h),
        ]
        near_quad = [
            (m_cx, m_cy - mid_h),
            (h_cx, h_cy - half_h),
            (h_cx, h_cy + half_h),
            (m_cx, m_cy + mid_h),
        ]
    else:
        head_w = max(2.2, caret_w * 1.35)
        mid_w = max(1.4, caret_w * 0.78)
        tail_w = 0.6
        far_quad = [
            (t_cx - tail_w, t_cy),
            (m_cx - mid_w, m_cy),
            (m_cx + mid_w, m_cy),
            (t_cx + tail_w, t_cy),
        ]
        near_quad = [
            (m_cx - mid_w, m_cy),
            (h_cx - head_w, h_cy),
            (h_cx + head_w, h_cy),
            (m_cx + mid_w, m_cy),
        ]
    pygame.draw.polygon(overlay, (*body_color, far_ribbon_alpha), far_quad)
    pygame.draw.polygon(overlay, (*body_color, near_ribbon_alpha), near_quad)

    core_width = max(2, painter.scaled_pixels(2))
    pygame.draw.line(
        overlay,
        (*core_color, far_core_alpha),
        (round(t_cx), round(t_cy)),
        (round(m_cx), round(m_cy)),
        max(1, core_width - 1),
    )
    pygame.draw.line(
        overlay,
        (*core_color, near_core_alpha),
        (round(m_cx), round(m_cy)),
        (round(h_cx), round(h_cy)),
        core_width,
    )

    head_glow_rect = pygame.Rect(round(hx) - 2, round(hy), caret_w + 4, caret_h + 2)
    pygame.draw.rect(overlay, (*glow_color, 54), head_glow_rect, border_radius=2)
    blade_rect = pygame.Rect(round(hx), round(hy) + 1, caret_w, caret_h)
    pygame.draw.rect(overlay, (*cursor_color, 255), blade_rect)

    painter.surface.blit(overlay, box.topleft)


def draw_code_block(
    painter: Painter,
    rect: pygame.Rect,
    lines: Sequence[str],
    language: str,
    *,
    display_language: str = '',
    line_tokens: Sequence[list[Token]] | None = None,
    copy_scope: str | None = None,
    mouse_pos: tuple[int, int] | None = None,
    clip_rect: pygame.Rect | None = None,
    selection_span: tuple[int, int] | None = None,
    line_spans: Sequence[tuple[int, int]] = (),
    selection_item_id: str | None = None,
    selection_collector: list[SelectableLineHit] | None = None,
) -> None:
    if rect.width <= 4 or rect.height <= 4:
        return
    theme = painter.theme
    radius = painter.scaled_pixels(6)
    header_height = code_block_header_height(painter)
    body_pad_y = painter.scaled_pixels(6)
    rendered_lines: Sequence[str] = lines or ('',)

    body_bg = theme.background
    header_bg = (
        round(theme.surface[0] + (theme.border[0] - theme.surface[0]) * 0.24),
        round(theme.surface[1] + (theme.border[1] - theme.surface[1]) * 0.24),
        round(theme.surface[2] + (theme.border[2] - theme.surface[2]) * 0.24),
    )

    pygame.draw.rect(painter.surface, body_bg, rect, border_radius=radius)

    header_rect = pygame.Rect(
        rect.left + 1,
        rect.top + 1,
        max(0, rect.width - 2),
        min(header_height, max(0, rect.height - 2)),
    )
    if header_rect.width > 0 and header_rect.height > 0:
        pygame.draw.rect(
            painter.surface,
            header_bg,
            header_rect,
            border_top_left_radius=max(0, radius - 1),
            border_top_right_radius=max(0, radius - 1),
        )
        pygame.draw.line(
            painter.surface,
            theme.border,
            (header_rect.left, header_rect.bottom),
            (header_rect.right, header_rect.bottom),
            1,
        )
        label = display_language or (language if language != DEFAULT_LANGUAGE else 'text')
        line_count = len(lines)
        meta_text = f'{line_count} line' if line_count == 1 else f'{line_count} lines'
        meta_surface = painter.glyphs(painter.small_font, meta_text, theme.muted)
        right_edge = header_rect.right - painter.scaled_pixels(6)
        if copy_scope is not None and lines:
            btn_size = max(14, min(header_rect.height - 4, painter.scaled_pixels(20)))
            copy_rect = pygame.Rect(
                right_edge - btn_size, header_rect.centery - btn_size // 2, btn_size, btn_size
            )
            if copy_rect.left > header_rect.left + painter.scaled_pixels(30):
                painter.copy_button(
                    copy_rect,
                    '\n'.join(lines),
                    'Copied code block',
                    scope=copy_scope,
                    mouse_pos=mouse_pos,
                    clip_rect=clip_rect,
                    icon_px=12,
                )
                right_edge = copy_rect.left - painter.scaled_pixels(6)
        meta_right = right_edge - painter.scaled_pixels(2)
        meta_left = meta_right - meta_surface.get_width()
        label_width = max(10, meta_left - header_rect.left - painter.scaled_pixels(14))
        show_meta = label_width >= painter.scaled_pixels(36)
        label_rect = pygame.Rect(
            header_rect.left + painter.scaled_pixels(8),
            header_rect.top,
            label_width
            if show_meta
            else max(10, right_edge - header_rect.left - painter.scaled_pixels(12)),
            header_rect.height,
        )
        painter.clipped(label, label_rect, theme.muted, small=True, pad=0)
        if show_meta:
            painter.surface.blit(
                meta_surface, (meta_left, header_rect.centery - meta_surface.get_height() // 2)
            )

    body_top = header_rect.bottom + 1
    body_height = max(0, rect.bottom - 1 - body_top)
    if body_height > 0 and rect.width > 2:
        viewer_body = pygame.Rect(rect.left + 1, body_top, rect.width - 2, body_height)
        gutter_width = min(
            max(painter.scaled_pixels(24), code_gutter_width(painter, len(rendered_lines))),
            max(painter.scaled_pixels(24), viewer_body.width // 4),
        )
        gutter = pygame.Rect(viewer_body.left, viewer_body.top, gutter_width, viewer_body.height)
        code_area = pygame.Rect(
            gutter.right + 1,
            viewer_body.top,
            max(0, viewer_body.right - gutter.right - 1),
            viewer_body.height,
        )
        pygame.draw.rect(
            painter.surface, theme.surface, gutter, border_bottom_left_radius=max(0, radius - 1)
        )
        pygame.draw.line(
            painter.surface,
            theme.border,
            (gutter.right, gutter.top),
            (gutter.right, gutter.bottom - 1),
            1,
        )
        local_selection: TextSelection | None = None
        if selection_span is not None and line_spans:
            sel_start, sel_end = selection_span
            start_pos: TextPosition | None = None
            end_pos: TextPosition | None = None
            for line_index, (span_start, span_end) in enumerate(line_spans):
                if span_end < sel_start or span_start > sel_end:
                    continue
                overlap_start = max(span_start, sel_start)
                overlap_end = min(span_end, sel_end)
                if start_pos is None:
                    start_pos = TextPosition(line_index, overlap_start - span_start)
                end_pos = TextPosition(line_index, overlap_end - span_start)
            if start_pos is not None and end_pos is not None and start_pos != end_pos:
                local_selection = TextSelection(anchor=start_pos, focus=end_pos, line_mode=False)

        code_left_pad = painter.scaled_pixels(8)
        draw_code_viewport(
            painter,
            viewer_body,
            gutter,
            code_area,
            rendered_lines,
            language,
            top_padding=body_pad_y,
            code_left_pad=code_left_pad,
            code_right_pad=painter.scaled_pixels(8),
            include_git_indicator=False,
            line_tokens=line_tokens,
            text_selection=local_selection,
        )
        if selection_collector is not None and selection_item_id is not None and line_spans:
            line_height = code_line_height(painter)
            code_origin_x = code_area.left + code_left_pad
            effective_clip = viewer_body.clip(clip_rect) if clip_rect is not None else viewer_body
            for line_index, (span_start, span_end) in enumerate(line_spans):
                if line_index >= len(rendered_lines):
                    break
                row_y = viewer_body.top + body_pad_y + line_index * line_height
                row_rect = pygame.Rect(
                    code_origin_x, row_y, max(1, code_area.width - code_left_pad), line_height
                )
                clipped_row = row_rect.clip(effective_clip)
                if clipped_row.width <= 0 or clipped_row.height <= 0:
                    continue
                raw_line = rendered_lines[line_index]
                text_width = max(
                    1, painter._measure_text(painter.code_font, expand_tabs_line(raw_line))
                )
                run_rect = pygame.Rect(code_origin_x, row_y, text_width, line_height)
                selection_collector.append(
                    SelectableLineHit(
                        item_id=selection_item_id,
                        rect=clipped_row,
                        runs=(
                            SelectableRunHit(
                                text=raw_line,
                                text_start=span_start,
                                text_end=span_end,
                                rect=run_rect,
                                text_left=code_origin_x,
                                font_kind='code',
                            ),
                        ),
                        line_start=span_start,
                        line_end=span_end,
                    )
                )

    pygame.draw.rect(painter.surface, theme.border, rect, width=1, border_radius=radius)
