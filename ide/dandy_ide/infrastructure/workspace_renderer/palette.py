import pygame

from dandy_ide.domain.animation import ease_out_cubic
from dandy_ide.domain.keymap import hint_item, join_hints
from dandy_ide.domain.palette import (
    CATEGORY_LABELS,
    CommandPalette,
    PaletteCategory,
    match_positions,
)
from dandy_ide.infrastructure.workspace_renderer.constants import (
    BORDER_RADIUS,
    ICON_INLINE_PX,
    ICON_ROW_PX,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PaletteWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import (
    HAIRLINE_WIDTH,
    ActiveFieldHitbox,
    Painter,
)

_CATEGORY_ICON: dict[PaletteCategory, str] = {
    PaletteCategory.FILE: 'files/file',
    PaletteCategory.CHAT: 'panels/discover',
    PaletteCategory.SPEC: 'panels/spec',
    PaletteCategory.PLAN: 'panels/plan',
    PaletteCategory.TASK: 'ui/check',
    PaletteCategory.DEVIATION: 'ui/warning',
    PaletteCategory.SETTING: 'ui/gear',
    PaletteCategory.COMMAND: 'ui/terminal',
}


def _draw_highlighted_text(
    painter: Painter,
    text: str,
    matched_positions: tuple[int, ...],
    rect: pygame.Rect,
    base_color: tuple[int, int, int],
    match_color: tuple[int, int, int],
    *,
    font: pygame.font.Font,
    scratch_key: str = 'palette_title',
) -> None:
    if not text or rect.width <= 0:
        return
    prefix, truncated = painter._clip_prefix(font, text, rect.width)
    positions = {pos for pos in matched_positions if 0 <= pos < len(prefix)}
    if not positions:
        painter.clipped(text, rect, base_color, small=True, pad=0, font=font)
        return
    if not truncated:
        x = rect.left
        y = rect.centery - font.get_height() // 2
        limit = rect.right
        run_start = 0
        while run_start < len(prefix):
            in_match = run_start in positions
            run_end = run_start + 1
            while run_end < len(prefix) and (run_end in positions) == in_match:
                run_end += 1
            chunk = prefix[run_start:run_end]
            surf = painter.glyphs(font, chunk, match_color if in_match else base_color)
            remaining = limit - x
            if remaining <= 0:
                break
            if surf.get_width() > remaining:
                painter.surface.blit(
                    surf, (x, y), area=pygame.Rect(0, 0, remaining, surf.get_height())
                )
                break
            painter.surface.blit(surf, (x, y))
            x += surf.get_width()
            run_start = run_end
        return
    line_h = font.get_height()
    composed = painter.acquire_scratch_surface(scratch_key, rect.width, line_h)
    x = 0
    run_start = 0
    while run_start < len(prefix) and x < rect.width:
        in_match = run_start in positions
        run_end = run_start + 1
        while run_end < len(prefix) and (run_end in positions) == in_match:
            run_end += 1
        chunk = prefix[run_start:run_end]
        surf = painter.glyphs(font, chunk, match_color if in_match else base_color)
        composed.blit(surf, (x, 0))
        x += surf.get_width()
        run_start = run_end
    clip_height = min(rect.height, line_h)
    source_top = max(0, (line_h - clip_height) // 2)
    painter._blit_with_right_fade(
        composed,
        (rect.left, rect.centery - clip_height // 2),
        source_top=source_top,
        visible_width=min(rect.width, x),
        clip_height=clip_height,
    )


def _draw_highlighted_title(
    painter: Painter,
    text: str,
    query: str,
    rect: pygame.Rect,
    base_color: tuple[int, int, int],
    match_color: tuple[int, int, int],
) -> None:
    _draw_highlighted_text(
        painter,
        text,
        match_positions(query, text),
        rect,
        base_color,
        match_color,
        font=painter.small_font,
        scratch_key='palette_title',
    )


def _draw_search_header(
    painter: Painter, input_rect: pygame.Rect, palette: CommandPalette, total_count: int
) -> None:
    theme = painter.theme
    pad_x = painter.scaled_pixels(14)
    icon_size = painter.scaled_pixels(ICON_INLINE_PX)
    icon_center = (input_rect.left + pad_x + icon_size // 2, input_rect.centery)
    icon_color = theme.accent if palette.query else theme.icon
    painter.icon('ui/search', icon_center, icon_size, icon_color)

    line_number = palette.parsed_query.line_number
    count_label = (
        f':L{line_number} · {total_count}' if line_number is not None else f'{total_count}'
    )
    count_surf = painter.glyphs(
        painter.hint_font, count_label, theme.accent if line_number is not None else theme.muted
    )
    count_x = input_rect.right - pad_x - count_surf.get_width()
    painter.surface.blit(count_surf, (count_x, input_rect.centery - count_surf.get_height() // 2))

    text_left = input_rect.left + pad_x + icon_size + painter.scaled_pixels(10)
    text_right = count_x - painter.scaled_pixels(10)
    text_w = max(20, text_right - text_left)
    font = painter.font
    text_y = input_rect.centery - font.get_height() // 2

    caret_h = max(painter.scaled_pixels(14), font.get_height())
    caret_y = input_rect.centery - caret_h // 2
    clip_rect = pygame.Rect(text_left, input_rect.top, text_w, input_rect.height)

    if not palette.query:
        placeholder = 'Search files, commands (>cmd), or file:line...'
        painter.clipped(placeholder, clip_rect, theme.muted, small=False, pad=0)
        painter.active_field_hitbox = ActiveFieldHitbox(
            field_name='command_palette',
            rect=input_rect.copy(),
            text='',
            font=font,
            text_left=text_left,
            scroll_x=0,
            window_start=0,
            window_text='',
        )
        painter.draw_tracked_laser_caret(
            'command_palette', float(text_left), float(caret_y), 2, caret_h, clip_rect
        )
        return

    value = palette.query
    cursor_index = max(0, min(palette.cursor, len(value)))
    prefix_w = painter._measure_text(font, value[:cursor_index])
    scroll_x = max(0, prefix_w - max(12, text_w - 6))
    painter.active_field_hitbox = ActiveFieldHitbox(
        field_name='command_palette',
        rect=input_rect.copy(),
        text=value,
        font=font,
        text_left=text_left,
        scroll_x=scroll_x,
        window_start=0,
        window_text=value,
    )
    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(
        previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
    )
    sel_span = palette.selection_range
    if sel_span is not None:
        sel_start, sel_end = sel_span
        x0 = text_left + painter._measure_text(font, value[:sel_start]) - scroll_x
        x1 = text_left + painter._measure_text(font, value[:sel_end]) - scroll_x
        clamped_x0 = max(text_left, min(text_right, x0))
        clamped_x1 = max(text_left, min(text_right, x1))
        if clamped_x1 > clamped_x0:
            pygame.draw.rect(
                painter.surface,
                theme.text_selection,
                pygame.Rect(clamped_x0, caret_y, clamped_x1 - clamped_x0, caret_h),
                border_radius=2,
            )
    text_surf = painter.glyphs(font, value, theme.text)
    painter.surface.blit(text_surf, (text_left - scroll_x, text_y))
    caret_x = max(text_left, min(text_right - 2, text_left + prefix_w - scroll_x))
    painter.draw_tracked_laser_caret(
        'command_palette', float(caret_x), float(caret_y), 2, caret_h, clip_rect
    )
    painter.surface.set_clip(previous_clip)


def draw(
    painter: Painter,
    widgets: PaletteWidgets,
    palette: CommandPalette,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    open_t = ease_out_cubic(palette.open_progress if palette.open_progress > 0.0 else 1.0)
    dim_alpha = int(112 * max(0.35, min(1.0, open_t)))
    painter.dim_backdrop(alpha=dim_alpha)

    slide_y = round((1.0 - open_t) * painter.scaled_pixels(10))
    rect = widgets['rect'].move(0, slide_y)
    input_rect = widgets['input'].move(0, slide_y)
    filter_bar = widgets['filter_bar'].move(0, slide_y)
    list_area = widgets['list_area'].move(0, slide_y)
    footer_rect = widgets['footer'].move(0, slide_y)
    radius = painter.scaled_pixels(BORDER_RADIUS)

    painter.box(rect, border=theme.border_strong, fill=theme.overlay, radius=radius)

    pygame.draw.rect(
        painter.surface,
        theme.surface,
        pygame.Rect(
            filter_bar.left + 1, filter_bar.top, max(1, filter_bar.width - 2), filter_bar.height
        ),
    )
    pygame.draw.rect(
        painter.surface,
        theme.surface,
        pygame.Rect(
            footer_rect.left + 1,
            footer_rect.top,
            max(1, footer_rect.width - 2),
            max(1, footer_rect.height - 1),
        ),
        border_bottom_left_radius=max(1, radius - 1),
        border_bottom_right_radius=max(1, radius - 1),
    )

    for line_y in (input_rect.bottom, filter_bar.bottom, footer_rect.top):
        pygame.draw.line(
            painter.surface,
            theme.border,
            (rect.left + 1, line_y),
            (rect.right - 2, line_y),
            HAIRLINE_WIDTH,
        )

    total_count = widgets['total_count']
    scroll_offset = widgets['scroll_offset']
    visible_capacity = widgets['visible_capacity']

    _draw_search_header(painter, input_rect, palette, total_count)

    effective_filter = palette.effective_category_filter
    active_cat = effective_filter.value if effective_filter is not None else None
    chip_radius = painter.scaled_pixels(4)
    for cat_key, label, raw_chip_rect in widgets['category_chips']:
        chip_rect = raw_chip_rect.move(0, slide_y)
        is_active = cat_key == active_cat
        is_hovered = mouse_pos is not None and chip_rect.collidepoint(mouse_pos)
        if is_active:
            pygame.draw.rect(
                painter.surface, theme.selected_row, chip_rect, border_radius=chip_radius
            )
            label_color = theme.accent
        elif is_hovered:
            pygame.draw.rect(painter.surface, theme.box, chip_rect, border_radius=chip_radius)
            label_color = theme.text
        else:
            label_color = theme.muted
        surf = painter.glyphs(painter.hint_font, label, label_color)
        painter.surface.blit(surf, surf.get_rect(center=chip_rect.center))

    all_items = palette.filtered()
    visible_items = all_items[scroll_offset : scroll_offset + visible_capacity]
    rows = [(item_id, r.move(0, slide_y)) for item_id, r in widgets['rows']]

    if not visible_items:
        painter.centered('No matching objects or commands', list_area, theme.muted, small=True)
    else:
        row_radius = painter.scaled_pixels(4)
        if rows:
            first_rect = rows[0][1]
            stride = (rows[1][1].top - rows[0][1].top) if len(rows) > 1 else first_rect.height
            relative_highlight = palette.highlight_index - float(scroll_offset)
            if -0.5 <= relative_highlight <= float(len(rows) - 1) + 0.5:
                clamped_idx = max(0.0, min(relative_highlight, float(len(rows) - 1)))
                glide_y = round(first_rect.top + clamped_idx * stride)
                glide_rect = pygame.Rect(
                    first_rect.left, glide_y, first_rect.width, first_rect.height
                )
                pygame.draw.rect(
                    painter.surface, theme.selected_row, glide_rect, border_radius=row_radius
                )

        icon_size = painter.scaled_pixels(ICON_ROW_PX)
        hovered_row_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in rows])
        for local_idx, (item, (_item_id, row_rect)) in enumerate(
            zip(visible_items, rows, strict=False)
        ):
            abs_idx = scroll_offset + local_idx
            is_selected = abs_idx == palette.selected_index
            is_hovered = local_idx == hovered_row_idx
            if is_hovered and not is_selected:
                pygame.draw.rect(painter.surface, theme.box, row_rect, border_radius=row_radius)

            icon_name = _CATEGORY_ICON.get(item.category, 'files/file')
            if item.category == PaletteCategory.DEVIATION:
                icon_color = theme.warning
            elif is_selected:
                icon_color = theme.icon_active
            else:
                icon_color = theme.icon
            icon_center = (row_rect.left + painter.scaled_pixels(16), row_rect.centery)
            painter.icon(icon_name, icon_center, icon_size, icon_color)

            right_limit = row_rect.right - painter.scaled_pixels(10)
            cat_label = CATEGORY_LABELS.get(item.category, item.category.badge)
            cat_color = theme.warning if item.category == PaletteCategory.DEVIATION else theme.muted
            cat_surf = painter.glyphs(painter.hint_font, cat_label, cat_color)
            cat_x = right_limit - cat_surf.get_width()
            painter.surface.blit(cat_surf, (cat_x, row_rect.centery - cat_surf.get_height() // 2))
            right_limit = cat_x - painter.scaled_pixels(10)

            if item.shortcut:
                sc_surf = painter.glyphs(painter.hint_font, item.shortcut, theme.muted)
                sc_h = painter.scaled_pixels(18)
                sc_w = sc_surf.get_width() + painter.scaled_pixels(10)
                sc_r = pygame.Rect(right_limit - sc_w, row_rect.centery - sc_h // 2, sc_w, sc_h)
                painter.box(
                    sc_r, border=theme.border, fill=theme.surface, radius=painter.scaled_pixels(4)
                )
                painter.surface.blit(sc_surf, sc_surf.get_rect(center=sc_r.center))
                right_limit = sc_r.left - painter.scaled_pixels(8)

            text_x = row_rect.left + painter.scaled_pixels(34)
            text_w = max(20, right_limit - text_x)
            title_h = painter.scaled_pixels(18)
            sub_h = painter.scaled_pixels(14)
            display_subtitle = (
                '' if item.subtitle.strip().lower() == cat_label.strip().lower() else item.subtitle
            )
            if display_subtitle:
                title_r = pygame.Rect(
                    text_x, row_rect.top + painter.scaled_pixels(3), text_w, title_h
                )
                sub_r = pygame.Rect(text_x, title_r.bottom, text_w, sub_h)
            else:
                title_r = pygame.Rect(text_x, row_rect.centery - title_h // 2, text_w, title_h)
                sub_r = None

            title_positions, subtitle_positions = palette.match_positions_for(item)
            _draw_highlighted_text(
                painter,
                item.title,
                title_positions,
                title_r,
                theme.text,
                theme.accent,
                font=painter.small_font,
                scratch_key='palette_title',
            )
            if sub_r is not None and display_subtitle:
                _draw_highlighted_text(
                    painter,
                    display_subtitle,
                    subtitle_positions,
                    sub_r,
                    theme.muted,
                    theme.accent,
                    font=painter.hint_font,
                    scratch_key='palette_subtitle',
                )

        if total_count > visible_capacity:
            list_hot = mouse_pos is not None and list_area.collidepoint(mouse_pos)
            painter._draw_vertical_scrollbar(
                list_area,
                total_count,
                visible_capacity,
                scroll_offset,
                thumb_color=theme.accent if list_hot else None,
                scroll_target='palette',
            )

    footer_pad = painter.scaled_pixels(12)
    pos_text = f'{palette.selected_index + 1} of {total_count}' if total_count > 0 else '0 results'
    pos_surf = painter.glyphs(painter.hint_font, pos_text, painter.hint_color())
    pos_x = footer_rect.right - footer_pad - pos_surf.get_width()
    painter.surface.blit(pos_surf, (pos_x, footer_rect.centery - pos_surf.get_height() // 2))
    hint_rect = pygame.Rect(
        footer_rect.left + footer_pad,
        footer_rect.top,
        max(20, pos_x - footer_rect.left - footer_pad - painter.scaled_pixels(8)),
        footer_rect.height,
    )
    palette_hint = join_hints(
        '↑↓ navigate',
        hint_item(painter.keymap, 'field_next_field', 'filter'),
        '> cmd',
        ':line',
        hint_item(painter.keymap, 'field_commit', 'open'),
        hint_item(painter.keymap, 'field_cancel', 'close'),
    )
    painter.clipped(
        palette_hint, hint_rect, painter.hint_color(), small=True, pad=0, font=painter.hint_font
    )


def draw_impact_pulse(painter: Painter, palette: CommandPalette) -> None:
    if not palette.impact.active:
        return
    intensity = palette.impact.intensity
    w, _h = painter.surface.get_size()
    accent = painter.theme.accent
    overlay_bg = painter.theme.overlay

    label = palette.impact.label or 'Executed'
    text_surf = painter.glyphs(painter.small_font, label, painter.theme.text)
    core_w = max(painter.scaled_pixels(180), text_surf.get_width() + painter.scaled_pixels(36))
    core_h = painter.scaled_pixels(30)
    expand = int((1.0 - intensity) * painter.scaled_pixels(26))
    halo_w = core_w + expand * 2
    halo_h = core_h + int(expand * 0.55)

    canvas = painter.acquire_scratch_surface('palette_impact', halo_w + 4, halo_h + 4)
    canvas_rect = canvas.get_rect()

    halo_alpha = int(140 * intensity)
    pygame.draw.rect(
        canvas,
        (*accent, halo_alpha),
        canvas_rect.inflate(-2, -2),
        width=2,
        border_radius=halo_h // 2,
    )

    core_rect = pygame.Rect(0, 0, core_w, core_h)
    core_rect.center = canvas_rect.center
    pygame.draw.rect(
        canvas, (*overlay_bg, int(235 * intensity)), core_rect, border_radius=core_h // 2
    )
    pygame.draw.rect(
        canvas, (*accent, int(235 * intensity)), core_rect, width=1, border_radius=core_h // 2
    )
    faded_text = text_surf.copy()
    faded_text.set_alpha(int(255 * intensity))
    canvas.blit(faded_text, faded_text.get_rect(center=core_rect.center))

    target_rect = canvas.get_rect(center=(w // 2, painter.scaled_pixels(72)))
    painter.surface.blit(canvas, target_rect.topleft)
