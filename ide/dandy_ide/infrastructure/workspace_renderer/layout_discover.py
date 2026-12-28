import pygame

from dandy_ide.domain.discover import DiscoverLibrary
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
    EXPLORE_ROW_GAP,
    EXPLORE_ROW_HEIGHT,
    PANEL_LIST_PADDING,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics


def _compact_widgets(
    panel_rect: pygame.Rect, view_state: PanelViewState, library: DiscoverLibrary, metrics: Metrics
) -> PanelWidgets:
    pad_x = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.width // 2))
    pad_y = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.height // 2))
    inner_left = panel_rect.left + pad_x
    inner_width = max(0, panel_rect.width - 2 * pad_x)

    list_top = min(panel_rect.bottom - pad_y, panel_rect.top + pad_y)
    list_height = max(0, panel_rect.bottom - pad_y - list_top)
    compact_area = pygame.Rect(inner_left, list_top, inner_width, list_height)

    row_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
    row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
    row_step = row_height + row_gap
    chat_rows: list[tuple[str, pygame.Rect]] = []
    cursor_y = compact_area.top
    for chat in library.active_chats:
        if cursor_y + row_height > compact_area.bottom:
            break
        chat_rows.append((chat.id, pygame.Rect(inner_left, cursor_y, inner_width, row_height)))
        cursor_y += row_step

    return {'view_state': view_state, 'compact_area': compact_area, 'chat_rows': chat_rows}


def widgets(
    panel_rect: pygame.Rect,
    header_rect: pygame.Rect,
    view_state: PanelViewState,
    library: DiscoverLibrary,
    metrics: Metrics,
    *,
    show_archived: bool = False,
    target_panel_width: int | None = None,
) -> PanelWidgets:
    if view_state != PanelViewState.FULL:
        return _compact_widgets(panel_rect, view_state, library, metrics)

    padding = metrics.padding
    gap = metrics.gap
    out: PanelWidgets = {'view_state': view_state}

    cell_width = header_rect.height
    new_chat_button = pygame.Rect(
        header_rect.right - cell_width, header_rect.top, cell_width, header_rect.height
    )
    out['new_chat'] = new_chat_button

    if library.archived_chat_count > 0 or show_archived:
        out['toggle_archived'] = pygame.Rect(
            new_chat_button.left - cell_width, header_rect.top, cell_width, header_rect.height
        )

    scaled_sidebar = metrics.scaled_pixels(library.sidebar_width)
    max_sidebar = max(metrics.scaled_pixels(150), panel_rect.width - metrics.scaled_pixels(260))
    sidebar_width = max(metrics.scaled_pixels(150), min(scaled_sidebar, max_sidebar))

    sidebar_pane = pygame.Rect(panel_rect.left, panel_rect.top, sidebar_width, panel_rect.height)
    chat_pane = pygame.Rect(
        sidebar_pane.right + 1,
        panel_rect.top,
        max(0, panel_rect.right - sidebar_pane.right - 1),
        panel_rect.height,
    )

    list_pad = metrics.scaled_pixels(PANEL_LIST_PADDING)
    search_rect = pygame.Rect(
        header_rect.left, header_rect.top, sidebar_pane.width, header_rect.height
    )
    list_area = pygame.Rect(
        sidebar_pane.left + list_pad,
        sidebar_pane.top + list_pad,
        max(40, sidebar_pane.width - 2 * list_pad),
        max(0, sidebar_pane.height - 2 * list_pad),
    )

    row_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
    row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
    divider_h_mid = metrics.scaled_pixels(20)
    divider_h_top = metrics.scaled_pixels(18)
    visible_chats = library.visible_chats(include_archived=show_archived)
    list_total = len(visible_chats)
    has_archived_divider = any(chat.archived for chat in visible_chats)
    usable_list_h = list_area.height - (divider_h_mid + row_gap if has_archived_divider else 0)
    list_capacity = max(1, (usable_list_h + row_gap) // max(1, row_height + row_gap))
    scrollbar_lane = metrics.scaled_pixels(10) if list_total > list_capacity else 0
    row_width = max(40, list_area.width - scrollbar_lane)
    chat_rows: list[tuple[str, pygame.Rect]] = []
    section_dividers: list[tuple[str, pygame.Rect]] = []
    archived_divider_placed = False
    cursor_y = list_area.top
    for chat in visible_chats[library.sidebar_scroll :]:
        if chat.archived and not archived_divider_placed:
            div_h = divider_h_mid if chat_rows else divider_h_top
            if cursor_y + div_h + row_gap + row_height > list_area.bottom:
                break
            section_dividers.append(
                ('ARCHIVED', pygame.Rect(list_area.left, cursor_y, row_width, div_h))
            )
            cursor_y += div_h + row_gap
            archived_divider_placed = True
        if cursor_y + row_height > list_area.bottom:
            break
        chat_rows.append((chat.id, pygame.Rect(list_area.left, cursor_y, row_width, row_height)))
        cursor_y += row_height + row_gap

    chat_header = pygame.Rect(
        chat_pane.left, chat_pane.top, chat_pane.width, metrics.detail_header_height
    )

    send_width = metrics.scaled_pixels(58)
    input_rect = pygame.Rect(
        chat_pane.left + padding,
        chat_pane.bottom - padding - metrics.input_height,
        max(40, chat_pane.width - 2 * padding - send_width - gap),
        metrics.input_height,
    )
    send_button = pygame.Rect(
        input_rect.right + gap, input_rect.top, send_width, metrics.input_height
    )
    messages_area = pygame.Rect(
        chat_pane.left + padding,
        chat_header.bottom + gap,
        max(40, chat_pane.width - 2 * padding),
        max(40, input_rect.top - chat_header.bottom - 2 * gap),
    )

    effective_target_width = (
        max(panel_rect.width, target_panel_width)
        if target_panel_width is not None
        else panel_rect.width
    )
    target_max_sidebar = max(
        metrics.scaled_pixels(150), effective_target_width - metrics.scaled_pixels(260)
    )
    target_sidebar_width = max(metrics.scaled_pixels(150), min(scaled_sidebar, target_max_sidebar))
    target_chat_width = max(0, effective_target_width - target_sidebar_width - 1)
    target_messages_width = max(messages_area.width, 40, target_chat_width - 2 * padding)

    out.update(
        {
            'sidebar_pane': sidebar_pane,
            'chat_pane': chat_pane,
            'search': search_rect,
            'list_area': list_area,
            'list_total': list_total,
            'list_capacity': list_capacity,
            'chat_rows': chat_rows,
            'section_dividers': section_dividers,
            'chat_header': chat_header,
            'messages_area': messages_area,
            'target_messages_width': target_messages_width,
            'input': input_rect,
            'send': send_button,
            'link_buttons': [],
            'diagram_toggle_buttons': [],
            'diagram_expand_buttons': [],
            'user_message_rects': [],
        }
    )
    return out
