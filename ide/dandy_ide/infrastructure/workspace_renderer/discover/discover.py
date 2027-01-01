from pathlib import Path

import pygame

from dandy_ide.domain.discover import DiscoverChat, DiscoverLibrary, IdeLink
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.discover.thinking import draw_thinking_badge
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    SelectableDocumentGeometry,
    SelectableLineHit,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import (
    WrapCache,
    draw_markdown,
    measure_markdown,
    measured_markdown_content_width,
    selection_span_for_item,
)
from dandy_ide.infrastructure.workspace_renderer.planning.rows import (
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


def _resolve_attachment_disk_path(image_path: str, project_root: str) -> str:
    candidate = Path(image_path)
    if candidate.is_absolute() or not project_root:
        return str(candidate)
    return str(Path(project_root) / candidate)


def _display_image_label(image_path: str) -> str:
    name = Path(image_path).name
    if '__' in name:
        prefix, remainder = name.split('__', 1)
        if len(prefix) == 15 and prefix[8:9] == 'T' and remainder:
            return remainder
    return name or image_path


def _draw_image_chip(
    painter: Painter,
    chip_rect: pygame.Rect,
    label: str,
    *,
    hovered: bool,
    fill: tuple[int, int, int],
    text_color: tuple[int, int, int],
    accent: tuple[int, int, int],
    removable: bool = False,
    remove_hovered: bool = False,
    icon_name: str = 'ui/image',
) -> pygame.Rect | None:
    theme = painter.theme
    radius = painter.scaled_pixels(4)
    pygame.draw.rect(
        painter.surface, theme.selected_row if hovered else fill, chip_rect, border_radius=radius
    )
    pygame.draw.rect(
        painter.surface,
        accent if hovered else theme.border,
        chip_rect,
        width=1,
        border_radius=radius,
    )
    icon_size = painter.scaled_pixels(12)
    icon_center = (chip_rect.left + painter.scaled_pixels(6) + icon_size // 2, chip_rect.centery)
    painter.icon(icon_name, icon_center, icon_size, accent if hovered else theme.icon)
    text_left = chip_rect.left + painter.scaled_pixels(10) + icon_size
    remove_rect: pygame.Rect | None = None
    text_right = chip_rect.right - painter.scaled_pixels(6)
    if removable:
        rm_size = painter.scaled_pixels(16)
        remove_rect = pygame.Rect(
            chip_rect.right - rm_size - painter.scaled_pixels(3),
            chip_rect.centery - rm_size // 2,
            rm_size,
            rm_size,
        )
        text_right = remove_rect.left - painter.scaled_pixels(2)
        painter.centered(
            '×', remove_rect, theme.text if remove_hovered else theme.muted, small=True
        )
    painter.clipped(
        label,
        pygame.Rect(text_left, chip_rect.top, max(10, text_right - text_left), chip_rect.height),
        accent if hovered else text_color,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    return remove_rect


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

        dot_radius = painter.indicator_dot_radius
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
    project_root: str = '',
    discover_draft: str = '',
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

            dot_radius = painter.indicator_dot_radius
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
        new_chat_key = painter.hint_key('discover_new_chat')
        new_chat_cta = f'+ Chat or press {new_chat_key}' if new_chat_key else '+ Chat'
        prompt_hint = (
            'Ask about the codebase, architecture, or ideas — Discover is read-only and never edits files.'
            if selected_chat is not None
            else f'Start a new Discover chat ({new_chat_cta}) to explore the project read-only.'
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
            sum(len(msg.image_paths) for msg in selected_chat.messages),
            last_message.image_paths,
            sum(len(msg.file_paths) for msg in selected_chat.messages),
            last_message.file_paths,
            frozenset(library.diagram_source_keys),
            content_width,
            painter.scale,
            project_root,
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
                pad_x = user_pad_x if is_user else assistant_pad_x
                pad_y = user_pad_y if is_user else assistant_pad_y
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
                has_text = bool(message.content.strip())
                body_height = max(min_body_height, measured_body.height) if has_text else 0
                available_img_w = max_user_inner_width if is_user else assistant_inner_width
                thumb_max_w = available_img_w
                thumb_max_h = painter.scaled_pixels(360)
                image_items: list[tuple[IdeLink, str, str | None, int, int, int, int]] = []
                if message.image_paths:
                    for image_path in message.image_paths:
                        img_label = _display_image_label(image_path)
                        disk_path = _resolve_attachment_disk_path(image_path, project_root)
                        preview_surf = painter.images.thumbnail_for(
                            disk_path,
                            max(24, thumb_max_w),
                            max(24, thumb_max_h),
                            corner_radius=0,
                            target_surface=painter.surface,
                        )
                        if preview_surf is not None:
                            pw, ph = preview_surf.get_size()
                            image_items.append(
                                (
                                    IdeLink(label=img_label, kind='file', target=image_path),
                                    img_label,
                                    disk_path,
                                    min(available_img_w, pw),
                                    ph,
                                    pw,
                                    ph,
                                )
                            )
                        else:
                            chip_w = min(
                                available_img_w,
                                painter.glyphs(painter.hint_font, img_label, theme.text).get_width()
                                + painter.scaled_pixels(30),
                            )
                            image_items.append(
                                (
                                    IdeLink(label=img_label, kind='file', target=image_path),
                                    img_label,
                                    None,
                                    chip_w,
                                    chip_height,
                                    0,
                                    0,
                                )
                            )
                file_items: list[tuple[IdeLink, str, int]] = []
                if message.file_paths:
                    file_avail_w = max_user_inner_width if is_user else assistant_inner_width
                    for file_path in message.file_paths:
                        file_label = _display_image_label(file_path)
                        file_chip_w = min(
                            file_avail_w,
                            painter.glyphs(painter.hint_font, file_label, theme.text).get_width()
                            + painter.scaled_pixels(30),
                        )
                        file_items.append(
                            (
                                IdeLink(label=file_label, kind='file', target=file_path),
                                file_label,
                                file_chip_w,
                            )
                        )
                if is_user:
                    tight_inner = (
                        measured_markdown_content_width(
                            measured_body, max_user_inner_width, indent_step
                        )
                        if has_text
                        else 0
                    )
                    if image_items:
                        max_image_width = max(item_w for _, _, _, item_w, _, _, _ in image_items)
                        tight_inner = max(tight_inner, min(max_user_inner_width, max_image_width))
                    if file_items:
                        files_total_w = sum(w for _, _, w in file_items) + chip_gap * max(
                            0, len(file_items) - 1
                        )
                        tight_inner = max(tight_inner, min(max_user_inner_width, files_total_w))
                    item_width = min(
                        max_user_bubble_width,
                        max(painter.scaled_pixels(48), tight_inner + 2 * user_pad_x),
                    )
                    inner_width = max(20, item_width - 2 * user_pad_x)
                else:
                    item_width = assistant_width
                    inner_width = assistant_inner_width

                image_gap = pad_x
                image_rows: list[
                    tuple[int, list[tuple[IdeLink, str, str | None, int, int, int, int]]]
                ] = [
                    (
                        item_h,
                        [
                            (
                                img_link,
                                img_label,
                                disk_path,
                                min(inner_width, item_w),
                                item_h,
                                pw,
                                ph,
                            )
                        ],
                    )
                    for img_link, img_label, disk_path, item_w, item_h, pw, ph in image_items
                ]
                images_rows_height = (
                    sum(row_h for row_h, _items in image_rows)
                    + max(0, len(image_rows) - 1) * image_gap
                    + (image_gap if has_text else 0)
                    if image_rows
                    else 0
                )

                file_rows: list[list[tuple[IdeLink, str, int]]] = []
                if file_items:
                    current_file_row: list[tuple[IdeLink, str, int]] = []
                    current_file_w = 0
                    for file_link, file_label, file_w in file_items:
                        clamped_fw = min(inner_width, file_w)
                        projected = (
                            clamped_fw
                            if not current_file_row
                            else current_file_w + chip_gap + clamped_fw
                        )
                        if current_file_row and projected > inner_width:
                            file_rows.append(current_file_row)
                            current_file_row = [(file_link, file_label, clamped_fw)]
                            current_file_w = clamped_fw
                        else:
                            current_file_row.append((file_link, file_label, clamped_fw))
                            current_file_w = projected
                    if current_file_row:
                        file_rows.append(current_file_row)
                files_rows_height = (
                    len(file_rows) * chip_height
                    + max(0, len(file_rows) - 1) * chip_gap
                    + (painter.scaled_pixels(8) if (has_text or image_rows) else 0)
                    if file_rows
                    else 0
                )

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
                has_image_preview = any(
                    disk_path is not None and pw > 0 and ph > 0
                    for _, _, disk_path, _, _, pw, ph in image_items
                )
                pad_top = pad_x if (has_image_preview and not has_text) else pad_y
                pad_bottom = (
                    pad_x if (has_image_preview and not file_rows and not chip_rows) else pad_y
                )
                item_height = (
                    pad_top
                    + pad_bottom
                    + body_height
                    + images_rows_height
                    + files_rows_height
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
                        image_rows,
                        file_rows,
                        chip_rows,
                        item_width,
                        inner_width,
                        item_height,
                        trailing_gap,
                        pad_top,
                        image_gap,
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

        ordered_selection_items: list[tuple[str, str]] = [
            (f'msg:{msg_index}', measured_item[1].plain_text)
            for msg_index, measured_item in enumerate(measured_messages)
            if measured_item[0].content.strip()
        ]
        item_order = {
            item_id: order_index
            for order_index, (item_id, _text) in enumerate(ordered_selection_items)
        }
        selectable_lines: list[SelectableLineHit] = []

        for msg_index, (
            message,
            measured_body,
            body_height,
            image_rows,
            file_rows,
            chip_rows,
            item_width,
            inner_width,
            item_height,
            trailing_gap,
            pad_top,
            image_gap,
        ) in enumerate(measured_messages):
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
                    body_top = item_rect.top + pad_top
                    inline_code_bg = user_inline_code_bg
                else:
                    pygame.draw.rect(
                        painter.surface, theme.surface, item_rect, border_radius=user_radius
                    )
                    body_left = item_rect.left + assistant_pad_x
                    body_top = item_rect.top + pad_top
                    inline_code_bg = assistant_inline_code_bg

                if message.content.strip():
                    item_id = f'msg:{msg_index}'
                    item_span = selection_span_for_item(
                        painter,
                        'discover',
                        selected_chat.id,
                        item_id,
                        len(measured_body.plain_text),
                        item_order,
                    )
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
                        selection_item_id=item_id,
                        selection_span=item_span,
                        selection_collector=selectable_lines,
                    )

                after_body_y = body_top + body_height
                if image_rows:
                    img_y = after_body_y + image_gap if message.content.strip() else body_top
                    for row_h, row_items in image_rows:
                        img_x = body_left
                        for img_link, img_label, disk_path, card_w, card_h, pw, ph in row_items:
                            img_rect = pygame.Rect(img_x, img_y, card_w, card_h)
                            preview_surf = (
                                painter.images.thumbnail_for(
                                    disk_path,
                                    max(16, pw),
                                    max(16, ph),
                                    corner_radius=0,
                                    target_surface=painter.surface,
                                )
                                if disk_path is not None and pw > 0 and ph > 0
                                else None
                            )
                            if preview_surf is not None:
                                painter.surface.blit(preview_surf, (img_rect.left, img_rect.top))
                            else:
                                img_hovered = (
                                    mouse_pos is not None
                                    and img_rect.collidepoint(mouse_pos)
                                    and messages_area.collidepoint(mouse_pos)
                                )
                                _draw_image_chip(
                                    painter,
                                    img_rect,
                                    img_label,
                                    hovered=img_hovered,
                                    fill=theme.surface if is_user else chip_idle_bg,
                                    text_color=theme.text if is_user else chip_idle_fg,
                                    accent=accent,
                                )
                            if img_rect.colliderect(messages_area):
                                link_buttons.append((img_link, img_rect.clip(messages_area)))
                            img_x = img_rect.right + chip_gap
                        img_y += row_h + image_gap
                    after_body_y = img_y - image_gap

                if file_rows:
                    file_y = (
                        after_body_y + painter.scaled_pixels(8)
                        if (message.content.strip() or image_rows)
                        else body_top
                    )
                    for row_files in file_rows:
                        file_x = body_left
                        for file_link, file_label, file_w in row_files:
                            file_rect = pygame.Rect(file_x, file_y, file_w, chip_height)
                            file_hovered = (
                                mouse_pos is not None
                                and file_rect.collidepoint(mouse_pos)
                                and messages_area.collidepoint(mouse_pos)
                            )
                            _draw_image_chip(
                                painter,
                                file_rect,
                                file_label,
                                hovered=file_hovered,
                                fill=theme.surface if is_user else chip_idle_bg,
                                text_color=theme.text if is_user else chip_idle_fg,
                                accent=accent,
                                icon_name='files/text',
                            )
                            if file_rect.colliderect(messages_area):
                                link_buttons.append((file_link, file_rect.clip(messages_area)))
                            file_x = file_rect.right + chip_gap
                        file_y += chip_height + chip_gap
                    after_body_y = file_y - chip_gap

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
                    chip_y = after_body_y + painter.scaled_pixels(10)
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
        if ordered_selection_items:
            painter.register_selectable_document(
                SelectableDocumentGeometry(
                    surface='discover',
                    scope_id=selected_chat.id,
                    clip_rect=messages_area.copy(),
                    ordered_items=tuple(ordered_selection_items),
                    lines=tuple(selectable_lines),
                )
            )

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

    remove_pending_buttons: list[tuple[int, pygame.Rect]] = []
    remove_pending_file_buttons: list[tuple[int, pygame.Rect]] = []
    widgets['remove_pending_image_buttons'] = remove_pending_buttons
    widgets['remove_pending_file_buttons'] = remove_pending_file_buttons
    pending_bar: pygame.Rect | None = widgets.get('pending_image_bar')
    pending_entries: list[tuple[str, int, str]] = [
        ('image', img_index, image_path)
        for img_index, image_path in enumerate(library.pending_images)
    ] + [
        ('file', file_index, file_path)
        for file_index, file_path in enumerate(library.pending_files)
    ]
    if pending_bar is not None and pending_entries:
        chip_gap = painter.scaled_pixels(6)
        chip_x = pending_bar.left
        total_pending = len(pending_entries)
        shown_count = 0
        for entry_idx, (entry_kind, item_index, item_path) in enumerate(pending_entries):
            label = _display_image_label(item_path)
            reserve_overflow = painter.scaled_pixels(34) if entry_idx < total_pending - 1 else 0
            available_w = pending_bar.right - reserve_overflow - chip_x
            if available_w < painter.scaled_pixels(54):
                break
            chip_w = min(
                available_w,
                painter.glyphs(painter.hint_font, label, theme.text).get_width()
                + painter.scaled_pixels(48),
            )
            chip_rect = pygame.Rect(chip_x, pending_bar.top, chip_w, pending_bar.height)
            rm_probe = pygame.Rect(
                chip_rect.right - painter.scaled_pixels(19),
                chip_rect.top,
                painter.scaled_pixels(19),
                chip_rect.height,
            )
            rm_hovered = mouse_pos is not None and rm_probe.collidepoint(mouse_pos)
            chip_hovered = (
                mouse_pos is not None and chip_rect.collidepoint(mouse_pos) and not rm_hovered
            )
            remove_rect = _draw_image_chip(
                painter,
                chip_rect,
                label,
                hovered=chip_hovered,
                fill=theme.surface,
                text_color=theme.text,
                accent=accent,
                removable=True,
                remove_hovered=rm_hovered,
                icon_name='ui/image' if entry_kind == 'image' else 'files/text',
            )
            if remove_rect is not None:
                if entry_kind == 'image':
                    remove_pending_buttons.append((item_index, remove_rect))
                else:
                    remove_pending_file_buttons.append((item_index, remove_rect))
            chip_x = chip_rect.right + chip_gap
            shown_count += 1
        overflow = total_pending - shown_count
        if overflow > 0 and chip_x < pending_bar.right - painter.scaled_pixels(16):
            painter.clipped(
                f'+{overflow}',
                pygame.Rect(
                    chip_x, pending_bar.top, pending_bar.right - chip_x, pending_bar.height
                ),
                theme.muted,
                small=True,
                pad=4,
                font=painter.hint_font,
            )

    attach_rect: pygame.Rect | None = widgets.get('attach_image')
    if attach_rect is not None:
        attach_hovered = mouse_pos is not None and attach_rect.collidepoint(mouse_pos)
        painter.box(
            attach_rect,
            border=accent if attach_hovered else theme.border_strong,
            fill=theme.selected_row if attach_hovered else theme.surface,
            radius=painter.scaled_pixels(4),
        )
        painter.icon(
            'ui/paperclip',
            attach_rect.center,
            painter.scaled_pixels(14),
            accent if attach_hovered else theme.icon,
        )

    input_active = active_field == 'discover_input'
    input_rect: pygame.Rect = widgets['input']
    input_line_count = int(widgets.get('input_line_count', 1))
    display_text = buffer if input_active else discover_draft
    use_multiline = bool(display_text) and (input_line_count > 1 or '\n' in display_text)
    if use_multiline:
        painter.wrapped_field(
            input_rect,
            display_text,
            active=input_active,
            placeholder='Ask about the project or attach/drop/paste files...',
            cursor=cursor if input_active else None,
        )
    else:
        painter.field(
            input_rect,
            display_text,
            active=input_active,
            placeholder='Ask about the project or attach/drop/paste files...',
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
