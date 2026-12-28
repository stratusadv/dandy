import pygame

from dandy_ide.domain.discover import DiscoverChat, DiscoverLibrary, IdeLink
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.discover_thinking import draw_thinking_badge
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.markdown import (
    WrapCache,
    draw_markdown,
    measure_markdown,
    measured_markdown_content_width,
)
from dandy_ide.infrastructure.workspace_renderer.planning_rows import (
    draw_detail_header,
    draw_ghost_button,
    draw_list_section_divider,
    draw_status_dot,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.domain.markdown import MarkdownBlock


def _blend_color(
    first: tuple[int, int, int], second: tuple[int, int, int], ratio: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * ratio),
        round(first[1] + (second[1] - first[1]) * ratio),
        round(first[2] + (second[2] - first[2]) * ratio),
    )


def _chat_status(chat: DiscoverChat) -> WorkStatus:
    """Map Discover chat state onto the universal WorkStatus bullet palette."""
    if chat.running:
        return WorkStatus.IN_PROGRESS
    if chat.has_new_output:
        return WorkStatus.COMPLETE
    return WorkStatus.PLANNING


def _draw_thinking_status(
    painter: Painter, status_rect: pygame.Rect, pulse_clock: float, thinking_elapsed: float = 0.0
) -> None:
    draw_thinking_badge(painter, status_rect, pulse_clock, thinking_elapsed=thinking_elapsed)


def _draw_compact(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: DiscoverLibrary,
    accent: tuple[int, int, int],  # noqa: ARG001
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, panel_rect)

    active_chats = library.active_chats
    chat_rows: list[tuple[str, pygame.Rect]] = widgets.get('chat_rows', [])
    if not chat_rows:
        painter.centered('No chats', widgets['compact_area'], theme.muted, small=True)
        return

    selected_id = library.selected_chat.id if library.selected_chat else None
    chats_by_id = {chat.id: chat for chat in active_chats}
    hovered_compact_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in chat_rows])
    for row_idx, (chat_id, row_rect) in enumerate(chat_rows):
        chat = chats_by_id.get(chat_id)
        if chat is None:
            continue
        is_selected = chat.id == selected_id
        is_hovered = row_idx == hovered_compact_idx
        if is_selected:
            pygame.draw.rect(
                painter.surface,
                theme.selected_row,
                row_rect,
                border_radius=painter.scaled_pixels(4),
            )
        elif is_hovered:
            pygame.draw.rect(
                painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
            )

        dot_radius = painter.scaled_pixels(3)
        dot_x = row_rect.left + painter.scaled_pixels(8)
        draw_status_dot(
            painter, (dot_x, row_rect.centery), _chat_status(chat), archived=chat.archived
        )

        title_left = dot_x + dot_radius + painter.scaled_pixels(6)
        title_rect = pygame.Rect(
            title_left,
            row_rect.top,
            max(8, row_rect.right - title_left - painter.scaled_pixels(4)),
            row_rect.height,
        )
        title_color = (
            theme.text
            if is_selected or is_hovered or chat.has_new_output or chat.running
            else theme.muted
        )
        painter.clipped(chat.title, title_rect, title_color, small=True, pad=0)


def draw(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: DiscoverLibrary,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    pulse_clock: float = 0.0,
    mouse_pos: tuple[int, int] | None = None,
    show_archived: bool = False,
) -> None:
    view_state: PanelViewState = widgets['view_state']
    theme = painter.theme
    accent = theme.panel('discover')

    if view_state != PanelViewState.FULL:
        _draw_compact(painter, panel_rect, widgets, library, accent, mouse_pos=mouse_pos)
        return

    sidebar_pane: pygame.Rect = widgets['sidebar_pane']
    chat_pane: pygame.Rect = widgets['chat_pane']
    pygame.draw.rect(painter.surface, theme.surface, sidebar_pane)
    pygame.draw.rect(painter.surface, theme.background, chat_pane)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (sidebar_pane.right, sidebar_pane.top),
        (sidebar_pane.right, sidebar_pane.bottom),
        1,
    )

    chat_focused = library.focus_area == 'chat' or active_field == 'discover_input'

    visible_chats = library.visible_chats(include_archived=show_archived)
    selected_chat = library.selected_chat
    selected_id = selected_chat.id if selected_chat is not None else None
    chats_by_id = {chat.id: chat for chat in visible_chats}
    chat_rows: list[tuple[str, pygame.Rect]] = widgets.get('chat_rows', [])
    if not chat_rows:
        empty_label = (
            'All chats archived'
            if library.archived_chat_count > 0 and not show_archived
            else 'No Chats Yet'
        )
        painter.centered(empty_label, widgets['list_area'], theme.muted, small=True)
    else:
        for label, divider_rect in widgets.get('section_dividers', []):
            draw_list_section_divider(painter, label, divider_rect)
        hovered_chat_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in chat_rows])
        for row_idx, (chat_id, row_rect) in enumerate(chat_rows):
            chat = chats_by_id.get(chat_id)
            if chat is None:
                continue
            is_selected = chat.id == selected_id
            is_hovered = row_idx == hovered_chat_idx
            if is_selected:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    row_rect,
                    border_radius=painter.scaled_pixels(4),
                )
            elif is_hovered:
                pygame.draw.rect(
                    painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
                )

            dot_radius = painter.scaled_pixels(3)
            dot_x = row_rect.left + painter.scaled_pixels(8)
            draw_status_dot(
                painter, (dot_x, row_rect.centery), _chat_status(chat), archived=chat.archived
            )

            title_left = dot_x + dot_radius + painter.scaled_pixels(6)
            title_rect = pygame.Rect(
                title_left,
                row_rect.top,
                max(10, row_rect.right - title_left - painter.scaled_pixels(6)),
                row_rect.height,
            )
            title_color = (
                theme.color('status_archived')
                if chat.archived
                else (
                    theme.text
                    if is_selected or is_hovered or chat.has_new_output or chat.running
                    else theme.muted
                )
            )
            painter.clipped(chat.title, title_rect, title_color, small=True, pad=0)

        list_area: pygame.Rect | None = widgets.get('list_area')
        list_total = int(widgets.get('list_total', 0))
        list_capacity = int(widgets.get('list_capacity', 0))
        if list_area is not None and list_capacity > 0 and list_total > list_capacity:
            hot = mouse_pos is not None and sidebar_pane.collidepoint(mouse_pos)
            painter._draw_vertical_scrollbar(
                list_area,
                list_total,
                list_capacity,
                library.sidebar_scroll,
                thumb_color=theme.accent if hot else None,
                scroll_target='discover_list',
            )

    chat_header: pygame.Rect = widgets['chat_header']
    draw_detail_header(painter, chat_header, focused=chat_focused)

    header_title = selected_chat.title if selected_chat is not None else 'Discover Chat'
    header_pad = painter.scaled_pixels(10)
    header_right = chat_header.right - header_pad
    if selected_chat is not None and selected_chat.messages:
        transcript = '\n\n'.join(
            f'{"User" if m.role == "user" else "Assistant"}:\n{m.content}'
            for m in selected_chat.messages
            if m.content
        )
        if transcript:
            copy_btn_size = max(14, min(chat_header.height - 4, painter.scaled_pixels(20)))
            copy_chat_rect = pygame.Rect(
                header_right - copy_btn_size,
                chat_header.centery - copy_btn_size // 2,
                copy_btn_size,
                copy_btn_size,
            )
            if copy_chat_rect.left > chat_header.left + painter.scaled_pixels(40):
                painter.copy_button(
                    copy_chat_rect,
                    transcript,
                    'Copied conversation',
                    scope='discover',
                    mouse_pos=mouse_pos,
                    accent=accent,
                )
                header_right = copy_chat_rect.left - painter.scaled_pixels(6)
    title_rect = pygame.Rect(
        chat_header.left + header_pad,
        chat_header.top,
        max(20, header_right - (chat_header.left + header_pad)),
        chat_header.height,
    )
    painter.clipped(
        header_title, title_rect, _blend_color(theme.text, theme.muted, 0.35), small=True, pad=0
    )

    messages_area: pygame.Rect = widgets['messages_area']
    link_buttons: list[tuple[IdeLink, pygame.Rect]] = []
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]] = []
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]] = []
    user_message_rects: list[pygame.Rect] = []
    widgets['link_buttons'] = link_buttons
    widgets['diagram_toggle_buttons'] = diagram_toggle_buttons
    widgets['diagram_expand_buttons'] = diagram_expand_buttons
    widgets['user_message_rects'] = user_message_rects
    widgets['messages_max_scroll'] = 0

    if selected_chat is None or not selected_chat.messages:
        prompt_hint = (
            'Ask about the codebase, architecture, or ideas — Discover is read-only and never edits files.'
            if selected_chat is not None
            else 'Start a new Discover chat (+ Chat or press n) to explore the project read-only.'
        )
        painter.wrapped_text(messages_area, prompt_hint, color=theme.muted, small=True)
    else:
        user_pad_x = painter.scaled_pixels(12)
        user_pad_y = painter.scaled_pixels(8)
        assistant_pad_x = painter.scaled_pixels(12)
        assistant_pad_y = painter.scaled_pixels(10)
        chip_height = painter.scaled_pixels(22)
        chip_gap = painter.scaled_pixels(6)
        turn_gap = painter.scaled_pixels(14)
        same_role_gap = painter.scaled_pixels(10)
        scrollbar_reserve = painter.scaled_pixels(10)
        indent_step = painter.scaled_pixels(16)
        layout_width = max(
            messages_area.width, int(widgets.get('target_messages_width', messages_area.width))
        )
        content_width = max(80, layout_width - scrollbar_reserve)
        max_user_bubble_width = max(80, int(content_width * 0.78))
        max_user_inner_width = max(20, max_user_bubble_width - 2 * user_pad_x)
        assistant_width = max(80, int(content_width * 0.92))
        assistant_inner_width = max(20, assistant_width - 2 * assistant_pad_x)

        last_message = selected_chat.messages[-1]
        if painter.message_blocks_chat_id != selected_chat.id:
            painter.message_blocks.clear()
            painter.message_blocks_chat_id = selected_chat.id
        layout_cache_key = (
            selected_chat.id,
            len(selected_chat.messages),
            last_message.timestamp,
            len(last_message.content),
            len(last_message.links),
            frozenset(library.diagram_source_keys),
            content_width,
            painter.scale,
        )
        cached_layout = painter._chat_layout_cache.get(layout_cache_key)
        if cached_layout is not None:
            painter._chat_layout_cache.move_to_end(layout_cache_key)
            measured_messages, base_total_height = cached_layout  # type: ignore[misc]
        else:
            measured_messages = []
            base_total_height = 0
            min_body_height = painter.small_font.get_height()
            shared_wrap_cache: WrapCache = {}
            message_count = len(selected_chat.messages)
            for message_index, message in enumerate(selected_chat.messages):
                is_user = message.role == 'user'
                measure_width = max_user_inner_width if is_user else assistant_inner_width
                parsed_blocks: list[MarkdownBlock] = painter.message_blocks.get_or_parse(
                    f'{selected_chat.id}#{message_index}', message.content
                )
                measured_body = measure_markdown(
                    painter,
                    parsed_blocks,
                    measure_width,
                    wrap_cache=shared_wrap_cache,
                    diagram_source_keys=library.diagram_source_keys,
                )
                body_height = max(min_body_height, measured_body.height)
                if is_user:
                    tight_inner = measured_markdown_content_width(
                        measured_body, max_user_inner_width, indent_step
                    )
                    item_width = min(
                        max_user_bubble_width,
                        max(painter.scaled_pixels(48), tight_inner + 2 * user_pad_x),
                    )
                    inner_width = max(20, item_width - 2 * user_pad_x)
                else:
                    item_width = assistant_width
                    inner_width = assistant_inner_width

                chip_rows: list[list[tuple[IdeLink, str, int]]] = []
                if message.links:
                    current_row: list[tuple[IdeLink, str, int]] = []
                    current_row_width = 0
                    for link in message.links:
                        chip_label = f'→ {link.label}'
                        chip_width = min(
                            inner_width,
                            painter.text_width(chip_label, small=True) + painter.scaled_pixels(14),
                        )
                        projected = (
                            chip_width
                            if not current_row
                            else current_row_width + chip_gap + chip_width
                        )
                        if current_row and projected > inner_width:
                            chip_rows.append(current_row)
                            current_row = [(link, chip_label, chip_width)]
                            current_row_width = chip_width
                        else:
                            current_row.append((link, chip_label, chip_width))
                            current_row_width = projected
                    if current_row:
                        chip_rows.append(current_row)
                links_rows_height = (
                    len(chip_rows) * chip_height
                    + max(0, len(chip_rows) - 1) * chip_gap
                    + painter.scaled_pixels(10)
                    if chip_rows
                    else 0
                )
                item_height = (
                    (2 * user_pad_y if is_user else 2 * assistant_pad_y)
                    + body_height
                    + links_rows_height
                )
                next_role = (
                    selected_chat.messages[message_index + 1].role
                    if message_index + 1 < message_count
                    else None
                )
                trailing_gap = same_role_gap if next_role == message.role else turn_gap
                measured_messages.append(
                    (
                        message,
                        measured_body,
                        body_height,
                        chip_rows,
                        item_width,
                        inner_width,
                        item_height,
                        trailing_gap,
                    )
                )
                base_total_height += item_height + (
                    trailing_gap if message_index + 1 < message_count else 0
                )
            if len(painter._chat_layout_cache) >= 32:
                painter._chat_layout_cache.popitem(last=False)
            painter._chat_layout_cache[layout_cache_key] = (measured_messages, base_total_height)

        status_height = painter.scaled_pixels(40)
        total_height = base_total_height
        if selected_chat.running:
            total_height += (turn_gap if measured_messages else 0) + status_height

        max_scroll = max(0, total_height - messages_area.height)
        widgets['messages_max_scroll'] = max_scroll
        if selected_chat.follow_tail:
            selected_chat.scroll_offset = float(max_scroll)
            selected_chat.target_scroll_offset = float(max_scroll)
        else:
            selected_chat.scroll_offset = max(
                0.0, min(float(max_scroll), selected_chat.scroll_offset)
            )
            selected_chat.target_scroll_offset = max(
                0.0, min(float(max_scroll), selected_chat.target_scroll_offset)
            )

        content_right = (
            messages_area.right - scrollbar_reserve if max_scroll > 0 else messages_area.right
        )
        previous_clip = painter.surface.get_clip()
        painter.surface.set_clip(messages_area)
        cursor_y = messages_area.top - round(selected_chat.scroll_offset)
        user_radius = painter.scaled_pixels(8)
        chip_radius = painter.scaled_pixels(4)
        is_light_theme = (
            0.299 * theme.background[0] + 0.587 * theme.background[1] + 0.114 * theme.background[2]
        ) > 140.0
        user_inline_code_bg = (
            _blend_color(theme.panel_header_focused_bg, theme.box, 0.55)
            if is_light_theme
            else _blend_color(theme.panel_header_focused_bg, theme.background, 0.56)
        )
        assistant_inline_code_bg = _blend_color(theme.surface, theme.border, 0.30)
        chip_idle_bg = _blend_color(theme.surface, theme.border, 0.28)
        chip_idle_fg = _blend_color(theme.text, theme.muted, 0.35)

        for (
            message,
            measured_body,
            body_height,
            chip_rows,
            item_width,
            inner_width,
            item_height,
            trailing_gap,
        ) in measured_messages:
            is_user = message.role == 'user'
            item_left = content_right - item_width if is_user else messages_area.left
            item_rect = pygame.Rect(item_left, cursor_y, item_width, item_height)
            if item_rect.bottom >= messages_area.top and item_rect.top <= messages_area.bottom:
                if is_user:
                    pygame.draw.rect(
                        painter.surface,
                        theme.panel_header_focused_bg,
                        item_rect,
                        border_radius=user_radius,
                    )
                    if messages_area.top <= item_rect.top <= messages_area.bottom:
                        visible_bubble = item_rect.clip(messages_area)
                        if visible_bubble.width > 0 and visible_bubble.height > 0:
                            user_message_rects.append(visible_bubble)
                    body_left = item_rect.left + user_pad_x
                    body_top = item_rect.top + user_pad_y
                    inline_code_bg = user_inline_code_bg
                else:
                    pygame.draw.rect(
                        painter.surface, theme.surface, item_rect, border_radius=user_radius
                    )
                    body_left = item_rect.left + assistant_pad_x
                    body_top = item_rect.top + assistant_pad_y
                    inline_code_bg = assistant_inline_code_bg

                draw_markdown(
                    painter,
                    measured_body,
                    body_left,
                    body_top,
                    inner_width,
                    messages_area,
                    inline_code_bg=inline_code_bg,
                    link_buttons=link_buttons,
                    diagram_toggle_buttons=diagram_toggle_buttons,
                    diagram_expand_buttons=diagram_expand_buttons,
                    mouse_pos=mouse_pos,
                    copy_scope='discover',
                )

                if message.content:
                    msg_copy_size = painter.scaled_pixels(18)
                    if is_user:
                        msg_copy_rect = pygame.Rect(
                            max(
                                messages_area.left,
                                item_rect.left - msg_copy_size - painter.scaled_pixels(4),
                            ),
                            item_rect.top + painter.scaled_pixels(4),
                            msg_copy_size,
                            msg_copy_size,
                        )
                    else:
                        msg_copy_rect = pygame.Rect(
                            item_rect.right - msg_copy_size - painter.scaled_pixels(6),
                            item_rect.top + painter.scaled_pixels(6),
                            msg_copy_size,
                            msg_copy_size,
                        )
                    hover_zone = item_rect.union(msg_copy_rect)
                    msg_hovered = (
                        mouse_pos is not None
                        and messages_area.collidepoint(mouse_pos)
                        and hover_zone.collidepoint(mouse_pos)
                    )
                    painter.copy_button(
                        msg_copy_rect,
                        message.content,
                        'Copied message',
                        scope='discover',
                        mouse_pos=mouse_pos,
                        accent=accent,
                        idle_visible=msg_hovered,
                        clip_rect=messages_area,
                        icon_px=11,
                    )

                if chip_rows:
                    chip_y = body_top + body_height + painter.scaled_pixels(10)
                    for row_items in chip_rows:
                        chip_x = body_left
                        for link, chip_label, chip_width in row_items:
                            chip_rect = pygame.Rect(chip_x, chip_y, chip_width, chip_height)
                            chip_hovered = (
                                mouse_pos is not None
                                and chip_rect.collidepoint(mouse_pos)
                                and messages_area.collidepoint(mouse_pos)
                            )
                            pygame.draw.rect(
                                painter.surface,
                                theme.selected_row if chip_hovered else chip_idle_bg,
                                chip_rect,
                                border_radius=chip_radius,
                            )
                            painter.centered(
                                chip_label,
                                chip_rect,
                                theme.accent if chip_hovered else chip_idle_fg,
                                small=True,
                            )
                            if chip_rect.colliderect(messages_area):
                                link_buttons.append((link, chip_rect.clip(messages_area)))
                            chip_x = chip_rect.right + chip_gap
                        chip_y += chip_height + chip_gap
            cursor_y += item_height + trailing_gap

        if selected_chat.running:
            status_rect = pygame.Rect(
                messages_area.left, cursor_y, content_right - messages_area.left, status_height
            )
            if status_rect.top <= messages_area.bottom:
                _draw_thinking_status(
                    painter,
                    status_rect,
                    pulse_clock,
                    thinking_elapsed=selected_chat.thinking_elapsed,
                )
        painter.surface.set_clip(previous_clip)

        if max_scroll > 0 and messages_area.height > 12:
            bar_width = max(3, painter.scaled_pixels(4))
            track_rect = pygame.Rect(
                messages_area.right - bar_width - painter.scaled_pixels(1),
                messages_area.top + painter.scaled_pixels(2),
                bar_width,
                max(8, messages_area.height - painter.scaled_pixels(4)),
            )
            visible_ratio = min(1.0, messages_area.height / max(1, total_height))
            thumb_height = max(painter.scaled_pixels(20), round(track_rect.height * visible_ratio))
            scroll_fraction = selected_chat.scroll_offset / float(max_scroll)
            thumb_y = track_rect.top + round((track_rect.height - thumb_height) * scroll_fraction)
            thumb_rect = pygame.Rect(track_rect.left, thumb_y, track_rect.width, thumb_height)
            bar_hot = painter.active_scrollbar == 'discover_messages' or (
                mouse_pos is not None
                and track_rect.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
            )
            pygame.draw.rect(
                painter.surface,
                theme.accent if bar_hot else theme.border_strong,
                thumb_rect,
                border_radius=max(1, bar_width // 2),
            )
            painter.register_scrollbar(
                'discover_messages',
                track_rect,
                thumb_rect,
                max_scroll=float(max_scroll),
                current_scroll=float(selected_chat.scroll_offset),
                orientation='vertical',
            )

    input_active = active_field == 'discover_input'
    painter.field(
        widgets['input'],
        buffer if input_active else '',
        active=input_active,
        placeholder='Ask about the project (read-only)...',
        cursor=cursor if input_active else None,
    )
    send_rect: pygame.Rect = widgets['send']
    send_hovered = mouse_pos is not None and send_rect.collidepoint(mouse_pos)
    draw_ghost_button(
        painter,
        send_rect,
        'Send',
        color=accent if (input_active or send_hovered) else theme.text,
        hovered=send_hovered,
        border=accent if input_active else theme.border_strong,
        fill=theme.surface,
    )
