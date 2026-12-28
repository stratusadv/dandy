from typing import TYPE_CHECKING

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

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

DISCOVER_INPUT_MAX_LINES = 4


def _discover_input_height(
    buffer: str, input_width: int, max_height: int, metrics: Metrics, painter: 'Painter | None'
) -> tuple[int, int]:
    if not buffer:
        return metrics.input_height, 1
    inner_pad = metrics.scaled_pixels(8)
    content_width = max(20, input_width - 2 * inner_pad)
    if painter is not None:
        wrapped = painter._wrap_with_spans(buffer, content_width, painter.small_font)
        line_count = max(1, len(wrapped))
        line_height = painter.small_font.get_height() + painter.scaled_pixels(3)
    else:
        approx_char_width = max(1, metrics.scaled_pixels(7))
        chars_per_line = max(1, content_width // approx_char_width)
        line_count = sum(
            max(1, (len(paragraph) + chars_per_line - 1) // chars_per_line)
            for paragraph in buffer.split('\n')
        )
        line_height = metrics.scaled_pixels(19)
    if line_count <= 1:
        return metrics.input_height, 1
    visible_lines = min(DISCOVER_INPUT_MAX_LINES, line_count)
    desired_height = max(
        metrics.input_height, visible_lines * line_height + metrics.scaled_pixels(12)
    )
    clamped_max = max(metrics.input_height, max_height)
    return min(desired_height, clamped_max), line_count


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
    discover_buffer: str = '',
    painter: 'Painter | None' = None,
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
    attach_size = metrics.input_height
    input_left = chat_pane.left + padding + attach_size + gap
    input_width = max(40, chat_pane.right - padding - send_width - gap - input_left)
    has_pending_attachments = bool(library.pending_images or library.pending_files)
    pending_bar_height = metrics.scaled_pixels(26) if has_pending_attachments else 0
    pending_bar_gap = metrics.scaled_pixels(6) if has_pending_attachments else 0
    max_composer_height = max(
        metrics.input_height,
        chat_pane.height
        - metrics.detail_header_height
        - pending_bar_height
        - pending_bar_gap
        - 3 * gap
        - padding
        - metrics.scaled_pixels(48),
    )
    input_height, input_line_count = _discover_input_height(
        discover_buffer, input_width, max_composer_height, metrics, painter
    )
    input_bottom = chat_pane.bottom - padding
    input_top = input_bottom - input_height
    button_top = input_bottom - metrics.input_height
    attach_button = pygame.Rect(chat_pane.left + padding, button_top, attach_size, attach_size)
    input_rect = pygame.Rect(input_left, input_top, input_width, input_height)
    send_button = pygame.Rect(input_rect.right + gap, button_top, send_width, metrics.input_height)
    if has_pending_attachments:
        pending_image_bar = pygame.Rect(
            chat_pane.left + padding,
            input_rect.top - pending_bar_gap - pending_bar_height,
            max(40, chat_pane.width - 2 * padding),
            pending_bar_height,
        )
        out['pending_image_bar'] = pending_image_bar
        messages_bottom = pending_image_bar.top - gap
    else:
        messages_bottom = input_rect.top - gap
    messages_area = pygame.Rect(
        chat_pane.left + padding,
        chat_header.bottom + gap,
        max(40, chat_pane.width - 2 * padding),
        max(40, messages_bottom - chat_header.bottom - gap),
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
            'attach_image': attach_button,
            'input': input_rect,
            'input_line_count': input_line_count,
            'send': send_button,
            'remove_pending_image_buttons': [],
            'remove_pending_file_buttons': [],
            'link_buttons': [],
            'diagram_toggle_buttons': [],
            'diagram_expand_buttons': [],
            'user_message_rects': [],
        }
    )
    return out
