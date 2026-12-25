import pygame

from dandy_ide.domain.settings import WorkspaceSettings
from dandy_ide.infrastructure.workspace_renderer.constants import (
    BORDER_RADIUS,
    ICON_BUTTON_PX,
    ICON_HEADER_PX,
    ICON_MICRO_PX,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SettingsDropdownWidgets,
    SettingsWidgets,
)
from dandy_ide.infrastructure.workspace_renderer.icons import draw_gear_icon
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def draw(
    painter: Painter,
    widgets: SettingsWidgets,
    settings: WorkspaceSettings,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    painter.dim_backdrop(alpha=100)

    rect = widgets['rect']
    header = widgets['header']
    close_rect = widgets['close']
    sidebar = widgets['sidebar']
    content_pane = widgets['content_pane']
    viewport = widgets['viewport']
    dropdown = widgets['dropdown']
    dropdown_blocks_hover = (
        dropdown is not None
        and mouse_pos is not None
        and dropdown['menu_rect'].collidepoint(mouse_pos)
    )
    radius = painter.scaled_pixels(BORDER_RADIUS)

    painter.box(rect, border=theme.border_strong, fill=theme.overlay, radius=radius)

    sidebar_fill_rect = pygame.Rect(
        sidebar.left + 1, sidebar.top, max(1, sidebar.width - 1), max(1, sidebar.height - 1)
    )
    pygame.draw.rect(
        painter.surface,
        theme.surface,
        sidebar_fill_rect,
        border_bottom_left_radius=max(1, radius - 1),
    )

    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + 1, header.bottom),
        (rect.right - 2, header.bottom),
        1,
    )
    pygame.draw.line(
        painter.surface,
        theme.border,
        (sidebar.right, sidebar.top),
        (sidebar.right, rect.bottom - 2),
        1,
    )

    icon_size = painter.scaled_pixels(ICON_HEADER_PX)
    icon_x = header.left + painter.scaled_pixels(16) + icon_size // 2
    draw_gear_icon(painter, (icon_x, header.centery), icon_size, theme.icon)
    title_surf = painter.glyphs(painter.font, 'Settings', theme.text)
    painter.surface.blit(
        title_surf,
        (
            icon_x + icon_size // 2 + painter.scaled_pixels(10),
            header.centery - title_surf.get_height() // 2,
        ),
    )
    close_hovered = (
        not dropdown_blocks_hover and mouse_pos is not None and close_rect.collidepoint(mouse_pos)
    )
    if close_hovered:
        painter.box(close_rect, fill=theme.selected_row, radius=painter.scaled_pixels(4))
    painter.icon(
        'ui/close',
        close_rect.center,
        painter.scaled_pixels(13),
        theme.icon_active if close_hovered else theme.icon_muted,
    )

    active_top = widgets['active_top_category']
    row_radius = painter.scaled_pixels(5)
    for key, cat_rect in widgets['categories']:
        is_selected = key == active_top
        is_hovered = (
            not dropdown_blocks_hover and mouse_pos is not None and cat_rect.collidepoint(mouse_pos)
        )
        if is_selected:
            pygame.draw.rect(
                painter.surface, theme.selected_row, cat_rect, border_radius=row_radius
            )
        elif is_hovered:
            pygame.draw.rect(painter.surface, theme.box, cat_rect, border_radius=row_radius)
        label_color = theme.text if (is_selected or is_hovered) else theme.muted
        label_rect = pygame.Rect(
            cat_rect.left + painter.scaled_pixels(10),
            cat_rect.top,
            max(10, cat_rect.width - painter.scaled_pixels(16)),
            cat_rect.height,
        )
        painter.clipped(settings.label(key), label_rect, label_color, small=True, pad=0)

    keymap_btn = widgets['keymap_button']
    divider_y = keymap_btn.top - painter.scaled_pixels(8)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (sidebar.left + painter.scaled_pixels(10), divider_y),
        (sidebar.right - painter.scaled_pixels(10), divider_y),
        1,
    )
    keymap_hovered = (
        not dropdown_blocks_hover and mouse_pos is not None and keymap_btn.collidepoint(mouse_pos)
    )
    painter.box(
        keymap_btn,
        border=theme.accent if keymap_hovered else theme.border,
        fill=theme.selected_row if keymap_hovered else theme.box,
        radius=row_radius,
    )
    kb_icon_size = painter.scaled_pixels(ICON_BUTTON_PX)
    kb_icon_x = keymap_btn.left + painter.scaled_pixels(10) + kb_icon_size // 2
    painter.icon(
        'ui/keyboard',
        (kb_icon_x, keymap_btn.centery),
        kb_icon_size,
        theme.accent if keymap_hovered else theme.icon,
    )
    kb_label_rect = pygame.Rect(
        kb_icon_x + kb_icon_size // 2 + painter.scaled_pixels(8),
        keymap_btn.top,
        max(10, keymap_btn.right - (kb_icon_x + kb_icon_size // 2 + painter.scaled_pixels(14))),
        keymap_btn.height,
    )
    painter.clipped(
        'Keybindings',
        kb_label_rect,
        theme.text if keymap_hovered else theme.muted,
        small=True,
        pad=0,
    )

    active_category = widgets['active_category']
    category_title = settings.label(active_category) if active_category is not None else 'Settings'
    title_x = viewport.left
    title_top_rect = pygame.Rect(
        title_x,
        content_pane.top,
        max(
            20,
            (
                widgets['back_button'].left - painter.scaled_pixels(8)
                if widgets['back_button'] is not None
                else content_pane.right - painter.scaled_pixels(16)
            )
            - title_x,
        ),
        viewport.top - content_pane.top,
    )
    painter.clipped(category_title, title_top_rect, theme.text, small=False, pad=0)

    if widgets['back_button'] is not None:
        painter.button(widgets['back_button'], '← Back', theme.muted)

    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(
        previous_clip.clip(viewport) if previous_clip is not None else viewport
    )
    control_rects = widgets['control_rects']
    sound_play_buttons = widgets['sound_play_buttons']
    notification_test_buttons = widgets['notification_test_buttons']
    segmented_options = widgets['segmented_options']
    for key, row_rect in widgets['rows']:
        row_hovered = (
            not dropdown_blocks_hover
            and mouse_pos is not None
            and viewport.collidepoint(mouse_pos)
            and row_rect.collidepoint(mouse_pos)
        )
        _draw_setting_row(
            painter,
            row_rect,
            key,
            settings,
            control_rect=control_rects[key],
            play_rect=sound_play_buttons.get(key) or notification_test_buttons.get(key),
            segments=segmented_options.get(key, ()),
            hovered=row_hovered,
            dropdown_open=(dropdown is not None and dropdown['key'] == key),
            mouse_pos=None if dropdown_blocks_hover else mouse_pos,
        )
    painter.surface.set_clip(previous_clip)

    track = widgets['scrollbar_track']
    thumb = widgets['scrollbar_thumb']
    if track is not None and thumb is not None:
        track_radius = max(1, track.width // 2)
        bar_hot = painter.active_scrollbar == 'settings' or (
            not dropdown_blocks_hover
            and mouse_pos is not None
            and track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
        )
        pygame.draw.rect(painter.surface, theme.box, track, border_radius=track_radius)
        pygame.draw.rect(
            painter.surface,
            theme.accent if bar_hot else theme.border_strong,
            thumb,
            border_radius=track_radius,
        )
        painter.register_scrollbar(
            'settings',
            track,
            thumb,
            max_scroll=float(widgets['max_scroll']),
            current_scroll=float(settings.scroll_offset),
            orientation='vertical',
        )

    hint_text = (
        'Click to toggle or choose · Scroll for more · Esc closes'
        if widgets['max_scroll'] > 0
        else 'Click a setting to toggle or choose · Esc closes'
    )
    hint_rect = pygame.Rect(
        viewport.left,
        viewport.bottom + painter.scaled_pixels(4),
        viewport.width,
        max(12, content_pane.bottom - viewport.bottom - painter.scaled_pixels(6)),
    )
    painter.clipped(hint_text, hint_rect, theme.muted, small=True, pad=0)

    if dropdown is not None:
        _draw_dropdown_menu(painter, dropdown, settings, mouse_pos=mouse_pos)


def _draw_setting_row(
    painter: Painter,
    row_rect: pygame.Rect,
    key: str,
    settings: WorkspaceSettings,
    *,
    control_rect: pygame.Rect,
    play_rect: pygame.Rect | None = None,
    segments: list[tuple[str, pygame.Rect]] | tuple[tuple[str, pygame.Rect], ...],
    hovered: bool,
    dropdown_open: bool,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    is_group = settings.is_group(key)
    is_inactive = not is_group and settings.is_inactive(key)
    kind = settings.kind(key)
    is_chord = not is_group and settings.chord_command(key) is not None

    row_fill = theme.selected_row if ((hovered or dropdown_open) and not is_inactive) else theme.box
    row_border = (
        theme.accent
        if dropdown_open and not is_inactive
        else (theme.border_strong if (hovered and not is_inactive) else theme.border)
    )
    painter.box(
        row_rect, border=row_border, fill=row_fill, radius=painter.scaled_pixels(BORDER_RADIUS)
    )

    if play_rect is not None:
        play_hovered = (
            not is_inactive and mouse_pos is not None and play_rect.collidepoint(mouse_pos)
        )
        _draw_sound_play_button(
            painter, play_rect, is_inactive=is_inactive, row_hovered=hovered, hovered=play_hovered
        )

    _draw_setting_control(
        painter,
        control_rect,
        key,
        settings,
        kind=kind,
        is_group=is_group,
        is_chord=is_chord,
        is_inactive=is_inactive,
        segments=segments,
        hovered=hovered,
        dropdown_open=dropdown_open,
        mouse_pos=mouse_pos,
    )

    label_color = theme.muted if is_inactive else theme.text
    label_left = row_rect.left + painter.scaled_pixels(12)
    right_edge = play_rect.left if play_rect is not None else control_rect.left
    label_width = max(16, right_edge - label_left - painter.scaled_pixels(10))
    label_rect = pygame.Rect(label_left, row_rect.top, label_width, row_rect.height)
    painter.clipped(settings.label(key), label_rect, label_color, small=True, pad=0)


def _draw_sound_play_button(
    painter: Painter, rect: pygame.Rect, *, is_inactive: bool, row_hovered: bool, hovered: bool
) -> None:
    theme = painter.theme
    if is_inactive:
        fill = theme.surface
        border = theme.border
        icon_color = theme.border_strong
    elif hovered:
        fill = theme.accent
        border = theme.accent
        icon_color = theme.contrast_ink(theme.accent)
    else:
        fill = theme.surface
        border = theme.border_strong if row_hovered else theme.border
        icon_color = theme.text if row_hovered else theme.icon
    painter.box(rect, border=border, fill=fill, radius=painter.scaled_pixels(5))
    painter.icon('ui/play', rect.center, painter.scaled_pixels(ICON_MICRO_PX), icon_color)


def _draw_setting_control(
    painter: Painter,
    control_rect: pygame.Rect,
    key: str,
    settings: WorkspaceSettings,
    *,
    kind: str,
    is_group: bool,
    is_chord: bool,
    is_inactive: bool,
    segments: list[tuple[str, pygame.Rect]] | tuple[tuple[str, pygame.Rect], ...],
    hovered: bool,
    dropdown_open: bool,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme

    if is_group:
        painter.icon(
            'ui/chevron_right',
            control_rect.center,
            painter.scaled_pixels(ICON_MICRO_PX),
            theme.text if hovered else theme.muted,
        )
        return

    if kind == 'boolean':
        _draw_toggle_switch(
            painter,
            control_rect,
            enabled=bool(settings.get(key)),
            is_inactive=is_inactive,
            hovered=hovered,
        )
        return

    if segments:
        _draw_segmented_control(
            painter,
            control_rect,
            key,
            settings,
            segments=segments,
            is_inactive=is_inactive,
            mouse_pos=mouse_pos,
        )
        return

    if is_chord:
        chord_text = settings.display(key)
        painter.box(
            control_rect,
            border=theme.border_strong if not is_inactive else theme.border,
            fill=theme.surface,
            radius=painter.scaled_pixels(4),
        )
        painter.clipped(
            chord_text, control_rect, theme.muted if is_inactive else theme.text, small=True, pad=8
        )
        return

    value_text = settings.display(key)
    trigger_hovered = (
        not is_inactive and mouse_pos is not None and control_rect.collidepoint(mouse_pos)
    )
    trigger_border = (
        theme.border
        if is_inactive
        else (
            theme.accent
            if dropdown_open
            else (theme.border_strong if (trigger_hovered or hovered) else theme.border)
        )
    )
    trigger_fill = (
        theme.surface if is_inactive else (theme.selected_row if dropdown_open else theme.surface)
    )
    painter.box(
        control_rect, border=trigger_border, fill=trigger_fill, radius=painter.scaled_pixels(5)
    )

    chevron_size = painter.scaled_pixels(ICON_MICRO_PX)
    chevron_cx = control_rect.right - painter.scaled_pixels(8) - chevron_size // 2
    chevron_name = 'ui/chevron_up' if dropdown_open else 'ui/chevron_down'
    chevron_color = theme.muted if is_inactive else (theme.accent if dropdown_open else theme.icon)
    painter.icon(chevron_name, (chevron_cx, control_rect.centery), chevron_size, chevron_color)

    text_left = control_rect.left + painter.scaled_pixels(9)
    text_right = chevron_cx - chevron_size // 2 - painter.scaled_pixels(4)
    text_rect = pygame.Rect(
        text_left, control_rect.top, max(12, text_right - text_left), control_rect.height
    )
    painter.clipped(
        value_text, text_rect, theme.muted if is_inactive else theme.text, small=True, pad=0
    )


def _draw_toggle_switch(
    painter: Painter, rect: pygame.Rect, *, enabled: bool, is_inactive: bool, hovered: bool
) -> None:
    theme = painter.theme
    radius = rect.height // 2
    if enabled and not is_inactive:
        track_fill = theme.accent
        track_border = theme.accent
        thumb_color = theme.contrast_ink(theme.accent)
    elif is_inactive:
        track_fill = theme.surface
        track_border = theme.border
        thumb_color = theme.border_strong
    else:
        track_fill = theme.surface
        track_border = theme.border_strong if hovered else theme.border
        thumb_color = theme.text if hovered else theme.muted

    pygame.draw.rect(painter.surface, track_fill, rect, border_radius=radius)
    pygame.draw.rect(painter.surface, track_border, rect, width=1, border_radius=radius)

    inset = max(2, painter.scaled_pixels(3))
    thumb_diameter = max(8, rect.height - 2 * inset)
    thumb_radius = thumb_diameter // 2
    thumb_cx = rect.right - inset - thumb_radius if enabled else rect.left + inset + thumb_radius
    pygame.draw.circle(painter.surface, thumb_color, (thumb_cx, rect.centery), thumb_radius)


def _draw_segmented_control(
    painter: Painter,
    container_rect: pygame.Rect,
    key: str,
    settings: WorkspaceSettings,
    *,
    segments: list[tuple[str, pygame.Rect]] | tuple[tuple[str, pygame.Rect], ...],
    is_inactive: bool,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    outer_radius = painter.scaled_pixels(5)
    inner_radius = painter.scaled_pixels(4)
    painter.box(container_rect, border=theme.border, fill=theme.surface, radius=outer_radius)
    current_value = str(settings.get(key))
    for option, seg_rect in segments:
        is_selected = option == current_value
        is_hovered = not is_inactive and mouse_pos is not None and seg_rect.collidepoint(mouse_pos)
        if is_selected:
            painter.box(
                seg_rect,
                border=theme.border if is_inactive else theme.accent,
                fill=theme.box if is_inactive else theme.selected_row,
                radius=inner_radius,
            )
        elif is_hovered:
            pygame.draw.rect(painter.surface, theme.box, seg_rect, border_radius=inner_radius)
        label_color = (
            theme.muted
            if is_inactive
            else (theme.accent if is_selected else (theme.text if is_hovered else theme.muted))
        )
        painter.centered(settings.display_choice(key, option), seg_rect, label_color, small=True)


def _draw_dropdown_menu(
    painter: Painter,
    dropdown: SettingsDropdownWidgets,
    settings: WorkspaceSettings,
    *,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    menu_rect = dropdown['menu_rect']
    key = dropdown['key']
    current_value = str(settings.get(key))
    radius = painter.scaled_pixels(6)

    shadow_offset = max(2, painter.scaled_pixels(3))
    shadow_rect = menu_rect.move(0, shadow_offset)
    shadow_surf = painter.acquire_scratch_surface(
        'settings_dropdown_shadow', shadow_rect.width, shadow_rect.height
    )
    pygame.draw.rect(
        shadow_surf,
        (0, 0, 0, 56),
        pygame.Rect(0, 0, shadow_rect.width, shadow_rect.height),
        border_radius=radius,
    )
    painter.surface.blit(shadow_surf, shadow_rect.topleft)

    painter.box(menu_rect, border=theme.border_strong, fill=theme.overlay, radius=radius)

    item_radius = painter.scaled_pixels(4)
    check_size = painter.scaled_pixels(ICON_MICRO_PX)
    check_pad = painter.scaled_pixels(8)
    for option, item_rect in dropdown['items']:
        is_selected = option == current_value
        is_hovered = mouse_pos is not None and item_rect.collidepoint(mouse_pos)
        if is_selected or is_hovered:
            selected_bg = (
                round((theme.overlay[0] + theme.selected_row[0]) * 0.5),
                round((theme.overlay[1] + theme.selected_row[1]) * 0.5),
                round((theme.overlay[2] + theme.selected_row[2]) * 0.5),
            )
            pygame.draw.rect(
                painter.surface,
                theme.selected_row if is_hovered else selected_bg,
                item_rect,
                border_radius=item_radius,
            )

        text_left = item_rect.left + painter.scaled_pixels(9)
        text_right = item_rect.right - check_pad - check_size - painter.scaled_pixels(4)
        text_rect = pygame.Rect(
            text_left, item_rect.top, max(12, text_right - text_left), item_rect.height
        )
        label_color = theme.accent if is_selected else (theme.text if is_hovered else theme.muted)
        painter.clipped(
            settings.display_choice(key, option), text_rect, label_color, small=True, pad=0
        )
        if is_selected:
            painter.icon(
                'ui/check',
                (item_rect.right - check_pad - check_size // 2, item_rect.centery),
                check_size,
                theme.accent,
            )

    track = dropdown['scrollbar_track']
    thumb = dropdown['scrollbar_thumb']
    if track is not None and thumb is not None:
        track_radius = max(1, track.width // 2)
        dd_hot = mouse_pos is not None and track.inflate(painter.scaled_pixels(10), 0).collidepoint(
            mouse_pos
        )
        pygame.draw.rect(painter.surface, theme.box, track, border_radius=track_radius)
        pygame.draw.rect(
            painter.surface,
            theme.accent if dd_hot else theme.border_strong,
            thumb,
            border_radius=track_radius,
        )
