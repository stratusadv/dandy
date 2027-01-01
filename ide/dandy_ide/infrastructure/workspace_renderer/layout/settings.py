import pygame

from dandy_ide.domain.settings import WorkspaceSettings
from dandy_ide.domain.settings_schema import PATH_SEPARATOR
from dandy_ide.infrastructure.workspace_renderer.constants import SETTINGS_MAX_HEIGHT_RATIO
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SettingsDropdownWidgets,
    SettingsWidgets,
    clamp_to_window,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics

_DROPDOWN_MAX_VISIBLE = 7


def _row_control_layout(
    settings: WorkspaceSettings, key: str, row_rect: pygame.Rect, metrics: Metrics
) -> tuple[pygame.Rect, list[tuple[str, pygame.Rect]]]:
    right_pad = metrics.scaled_pixels(10)
    if settings.is_group(key):
        icon_size = metrics.scaled_pixels(14)
        return (
            pygame.Rect(
                row_rect.right - right_pad - icon_size,
                row_rect.centery - icon_size // 2,
                icon_size,
                icon_size,
            ),
            [],
        )

    kind = settings.kind(key)
    if kind == 'boolean':
        switch_w = metrics.scaled_pixels(38)
        switch_h = metrics.scaled_pixels(20)
        return (
            pygame.Rect(
                row_rect.right - right_pad - switch_w,
                row_rect.centery - switch_h // 2,
                switch_w,
                switch_h,
            ),
            [],
        )

    if settings.is_segmented_choice(key):
        options = settings.choices(key)
        seg_h = min(
            max(metrics.scaled_pixels(20), row_rect.height - metrics.scaled_pixels(10)),
            metrics.scaled_pixels(26),
        )
        has_long_label = any(len(settings.display_choice(key, opt)) > 8 for opt in options)
        cap_px = 248 if has_long_label else 216
        ratio = 0.54 if has_long_label else 0.50
        max_container_w = min(
            metrics.scaled_pixels(cap_px),
            max(metrics.scaled_pixels(120), int(row_rect.width * ratio)),
        )
        inset = metrics.scaled_pixels(2)
        inner_w = max(len(options) * metrics.scaled_pixels(32), max_container_w - 2 * inset)
        container_w = min(
            row_rect.width - right_pad - metrics.scaled_pixels(64), inner_w + 2 * inset
        )
        container_w = max(metrics.scaled_pixels(96), container_w)
        container = pygame.Rect(
            row_rect.right - right_pad - container_w,
            row_rect.centery - seg_h // 2,
            container_w,
            seg_h,
        )
        seg_top = container.top + inset
        seg_inner_h = max(10, container.height - 2 * inset)
        segments: list[tuple[str, pygame.Rect]] = []
        cursor_x = container.left + inset
        for idx, option in enumerate(options):
            remaining = len(options) - idx
            remaining_w = (container.right - inset) - cursor_x
            w = remaining_w if remaining == 1 else max(10, remaining_w // remaining)
            segments.append((option, pygame.Rect(cursor_x, seg_top, w, seg_inner_h)))
            cursor_x += w
        return container, segments

    if settings.chord_command(key) is not None:
        badge_h = min(
            max(metrics.scaled_pixels(20), row_rect.height - metrics.scaled_pixels(12)),
            metrics.scaled_pixels(24),
        )
        badge_w = min(
            metrics.scaled_pixels(196), max(metrics.scaled_pixels(120), int(row_rect.width * 0.37))
        )
        return (
            pygame.Rect(
                row_rect.right - right_pad - badge_w,
                row_rect.centery - badge_h // 2,
                badge_w,
                badge_h,
            ),
            [],
        )

    trigger_h = min(
        max(metrics.scaled_pixels(20), row_rect.height - metrics.scaled_pixels(10)),
        metrics.scaled_pixels(26),
    )
    trigger_w = min(
        metrics.scaled_pixels(216), max(metrics.scaled_pixels(152), int(row_rect.width * 0.46))
    )
    trigger_w = min(
        trigger_w, max(metrics.scaled_pixels(96), row_rect.width // 2 + metrics.scaled_pixels(24))
    )
    return (
        pygame.Rect(
            row_rect.right - right_pad - trigger_w,
            row_rect.centery - trigger_h // 2,
            trigger_w,
            trigger_h,
        ),
        [],
    )


def _dropdown_menu_layout(
    settings: WorkspaceSettings,
    open_key: str,
    trigger: pygame.Rect,
    metrics: Metrics,
    window_size: tuple[int, int],
) -> SettingsDropdownWidgets | None:
    options = settings.choices(open_key)
    if not options:
        return None
    _win_w, win_h = window_size
    margin = metrics.padding
    item_height = metrics.scaled_pixels(28)
    menu_pad = metrics.scaled_pixels(4)
    gap = metrics.scaled_pixels(4)

    max_height_budget = max(item_height + 2 * menu_pad, win_h - 2 * margin)
    visible_cap = max(
        1,
        min(
            len(options),
            _DROPDOWN_MAX_VISIBLE,
            (max_height_budget - 2 * menu_pad) // max(1, item_height),
        ),
    )
    menu_height = visible_cap * item_height + 2 * menu_pad
    menu_width = trigger.width

    below_y = trigger.bottom + gap
    above_y = trigger.top - gap - menu_height
    if below_y + menu_height <= win_h - margin:
        menu_y = below_y
    elif above_y >= margin:
        menu_y = above_y
    else:
        menu_y = max(margin, min(below_y, win_h - margin - menu_height))

    menu_rect = clamp_to_window(
        pygame.Rect(trigger.left, menu_y, menu_width, menu_height), window_size, margin
    )

    max_scroll = max(0, len(options) - visible_cap)
    scroll = max(0, min(settings.dropdown_scroll, max_scroll))
    if (
        settings.consume_scroll_dropdown_to_highlight()
        and settings.dropdown_highlight_index is not None
    ):
        hl_index = max(0, min(len(options) - 1, settings.dropdown_highlight_index))
        if hl_index < scroll:
            scroll = hl_index
        elif hl_index >= scroll + visible_cap:
            scroll = max(0, min(max_scroll, hl_index - visible_cap + 1))
    if scroll != settings.dropdown_scroll:
        settings.dropdown_scroll = scroll

    scrollbar_track: pygame.Rect | None = None
    scrollbar_thumb: pygame.Rect | None = None
    item_width = max(24, menu_rect.width - 2 * menu_pad)
    if max_scroll > 0:
        track_w = max(3, metrics.scaled_pixels(4))
        reserve = track_w + metrics.scaled_pixels(4)
        item_width = max(24, menu_rect.width - 2 * menu_pad - reserve)
        scrollbar_track = pygame.Rect(
            menu_rect.right - menu_pad - track_w,
            menu_rect.top + menu_pad,
            track_w,
            max(10, menu_rect.height - 2 * menu_pad),
        )
        visible_ratio = visible_cap / float(len(options))
        thumb_h = max(
            metrics.scaled_pixels(18),
            min(scrollbar_track.height, round(scrollbar_track.height * visible_ratio)),
        )
        travel = max(0, scrollbar_track.height - thumb_h)
        thumb_y = scrollbar_track.top + round(travel * (scroll / float(max_scroll)))
        scrollbar_thumb = pygame.Rect(scrollbar_track.left, thumb_y, scrollbar_track.width, thumb_h)

    items: list[tuple[str, pygame.Rect]] = []
    item_y = menu_rect.top + menu_pad
    for option in options[scroll : scroll + visible_cap]:
        items.append(
            (option, pygame.Rect(menu_rect.left + menu_pad, item_y, item_width, item_height))
        )
        item_y += item_height

    return {
        'key': open_key,
        'trigger': trigger,
        'menu_rect': menu_rect,
        'items': items,
        'scroll_offset': scroll,
        'max_scroll': max_scroll,
        'scrollbar_track': scrollbar_track,
        'scrollbar_thumb': scrollbar_thumb,
    }


def widgets(
    settings: WorkspaceSettings, metrics: Metrics, window_size: tuple[int, int]
) -> SettingsWidgets:
    width, height = window_size
    margin = metrics.padding
    vertical_margin = max(margin, metrics.top_bar_height + metrics.scaled_pixels(12))
    card_width = min(metrics.settings_width, max(metrics.scaled_pixels(360), width - 2 * margin))
    available_height = max(metrics.scaled_pixels(260), height - 2 * vertical_margin)
    target_height = round(height * SETTINGS_MAX_HEIGHT_RATIO)
    min_height = min(metrics.scaled_pixels(440), available_height)
    card_height = max(min_height, min(target_height, available_height))
    rect = pygame.Rect(0, 0, card_width, card_height)
    rect.center = (width // 2, height // 2)
    rect = clamp_to_window(rect, window_size, margin)

    header_height = metrics.scaled_pixels(42)
    header = pygame.Rect(rect.left, rect.top, rect.width, header_height)
    close_size = metrics.scaled_pixels(24)
    close = pygame.Rect(
        header.right - metrics.padding - close_size,
        header.centery - close_size // 2,
        close_size,
        close_size,
    )

    body_top = header.bottom + 1
    body_height = max(40, rect.bottom - body_top)

    sidebar_width = max(
        metrics.scaled_pixels(184), min(metrics.scaled_pixels(216), int(rect.width * 0.27))
    )
    sidebar_width = min(sidebar_width, max(metrics.scaled_pixels(140), int(rect.width * 0.36)))
    sidebar = pygame.Rect(rect.left, body_top, sidebar_width, body_height)

    sidebar_pad = metrics.scaled_pixels(10)
    category_row_height = metrics.scaled_pixels(32)
    category_gap = metrics.scaled_pixels(4)
    category_limit = sidebar.bottom - sidebar_pad
    categories: list[tuple[str, pygame.Rect]] = []
    category_y = sidebar.top + sidebar_pad
    for entry in settings.entries_at(()):
        if category_y + category_row_height > category_limit:
            break
        categories.append(
            (
                entry,
                pygame.Rect(
                    sidebar.left + sidebar_pad,
                    category_y,
                    max(40, sidebar.width - 2 * sidebar_pad),
                    category_row_height,
                ),
            )
        )
        category_y += category_row_height + category_gap

    content_pane = pygame.Rect(
        sidebar.right + 1, body_top, max(80, rect.right - sidebar.right - 1), body_height
    )
    content_pad = metrics.scaled_pixels(16)
    content_header_height = metrics.scaled_pixels(42)
    footer_height = metrics.scaled_pixels(36)

    active_category = settings.active_category()
    active_top_category = settings.active_top_category()

    back_button: pygame.Rect | None = None
    if len(settings.menu) > 1:
        back_width = metrics.scaled_pixels(28)
        back_height = metrics.scaled_pixels(24)
        back_button = pygame.Rect(
            content_pane.left + content_pad,
            content_pane.top + (content_header_height - back_height) // 2,
            back_width,
            back_height,
        )

    reset_keymap_button: pygame.Rect | None = None
    if active_top_category == 'keybindings':
        reset_width = metrics.scaled_pixels(116)
        reset_height = metrics.scaled_pixels(24)
        reset_keymap_button = pygame.Rect(
            content_pane.right - content_pad - reset_width,
            content_pane.top + (content_header_height - reset_height) // 2,
            reset_width,
            reset_height,
        )

    viewport = pygame.Rect(
        content_pane.left + content_pad,
        content_pane.top + content_header_height,
        max(40, content_pane.width - 2 * content_pad),
        max(40, content_pane.height - content_header_height - footer_height),
    )

    prefix = tuple(active_category.split(PATH_SEPARATOR)) if active_category is not None else ()
    entries = settings.entries_at(prefix)

    row_height = metrics.settings_row_height
    row_gap = metrics.settings_gap
    content_height = (
        len(entries) * row_height + max(0, len(entries) - 1) * row_gap if entries else 0
    )
    max_scroll = max(0, content_height - viewport.height)
    scroll = max(0, min(settings.scroll_offset, max_scroll))
    if (
        settings.consume_scroll_to_focused()
        and settings.focus_area == 'rows'
        and settings.focused_key in entries
    ):
        focused_idx = entries.index(settings.focused_key)
        focused_top = focused_idx * (row_height + row_gap)
        focused_bottom = focused_top + row_height
        if focused_top < scroll:
            scroll = focused_top
        elif focused_bottom > scroll + viewport.height:
            scroll = min(max_scroll, focused_bottom - viewport.height)
    if scroll != settings.scroll_offset:
        settings.scroll_offset = scroll

    scrollbar_track: pygame.Rect | None = None
    scrollbar_thumb: pygame.Rect | None = None
    row_width = viewport.width
    if max_scroll > 0 and viewport.height > metrics.scaled_pixels(20):
        track_width = max(4, metrics.scaled_pixels(5))
        scrollbar_reserve = track_width + metrics.scaled_pixels(8)
        row_width = max(40, viewport.width - scrollbar_reserve)
        scrollbar_track = pygame.Rect(
            viewport.right - track_width,
            viewport.top + metrics.scaled_pixels(2),
            track_width,
            max(12, viewport.height - metrics.scaled_pixels(4)),
        )
        visible_ratio = min(1.0, viewport.height / max(1, content_height))
        thumb_height = max(metrics.scaled_pixels(24), round(scrollbar_track.height * visible_ratio))
        thumb_height = min(scrollbar_track.height, thumb_height)
        scroll_ratio = scroll / max(1, max_scroll)
        thumb_travel = max(0, scrollbar_track.height - thumb_height)
        thumb_y = scrollbar_track.top + round(thumb_travel * scroll_ratio)
        scrollbar_thumb = pygame.Rect(
            scrollbar_track.left, thumb_y, scrollbar_track.width, thumb_height
        )

    rows: list[tuple[str, pygame.Rect]] = []
    control_rects: dict[str, pygame.Rect] = {}
    sound_play_buttons: dict[str, pygame.Rect] = {}
    notification_test_buttons: dict[str, pygame.Rect] = {}
    add_chord_buttons: dict[str, pygame.Rect] = {}
    segmented_options: dict[str, list[tuple[str, pygame.Rect]]] = {}
    row_y = viewport.top - scroll
    for entry in entries:
        row_rect = pygame.Rect(viewport.left, row_y, row_width, row_height)
        if row_rect.bottom > viewport.top and row_rect.top < viewport.bottom:
            rows.append((entry, row_rect))
            control_rect, segments = _row_control_layout(settings, entry, row_rect, metrics)
            control_rects[entry] = control_rect
            if (
                settings.sound_event(entry) is not None
                or settings.notification_kind(entry) is not None
            ):
                play_h = min(
                    metrics.scaled_pixels(22),
                    max(metrics.scaled_pixels(18), row_rect.height - metrics.scaled_pixels(10)),
                )
                play_w = metrics.scaled_pixels(26)
                play_gap = metrics.scaled_pixels(10)
                preview_rect = pygame.Rect(
                    control_rect.left - play_gap - play_w,
                    row_rect.centery - play_h // 2,
                    play_w,
                    play_h,
                )
                if settings.sound_event(entry) is not None:
                    sound_play_buttons[entry] = preview_rect
                else:
                    notification_test_buttons[entry] = preview_rect
            elif not settings.is_group(entry) and settings.chord_command(entry) is not None:
                add_h = control_rect.height
                add_w = metrics.scaled_pixels(24)
                add_gap = metrics.scaled_pixels(6)
                add_chord_buttons[entry] = pygame.Rect(
                    control_rect.left - add_gap - add_w, row_rect.centery - add_h // 2, add_w, add_h
                )
            if segments:
                segmented_options[entry] = segments
        row_y += row_height + row_gap

    dropdown: SettingsDropdownWidgets | None = None
    open_key = settings.open_dropdown
    if open_key is not None and open_key in control_rects:
        trigger = control_rects[open_key]
        if (
            trigger.top >= viewport.top - 2
            and trigger.bottom <= viewport.bottom + 2
            and settings.is_dropdown_choice(open_key)
            and not settings.is_inactive(open_key)
        ):
            dropdown = _dropdown_menu_layout(settings, open_key, trigger, metrics, window_size)

    return {
        'rect': rect,
        'header': header,
        'close': close,
        'sidebar': sidebar,
        'categories': categories,
        'content_pane': content_pane,
        'back_button': back_button,
        'reset_keymap_button': reset_keymap_button,
        'viewport': viewport,
        'rows': rows,
        'control_rects': control_rects,
        'sound_play_buttons': sound_play_buttons,
        'notification_test_buttons': notification_test_buttons,
        'add_chord_buttons': add_chord_buttons,
        'segmented_options': segmented_options,
        'dropdown': dropdown,
        'content_height': content_height,
        'max_scroll': max_scroll,
        'scrollbar_track': scrollbar_track,
        'scrollbar_thumb': scrollbar_thumb,
        'active_category': active_category,
        'active_top_category': active_top_category,
    }
