import math

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.console import (
    CONSOLE_FILTER_LABELS,
    ConsoleEntry,
    ConsoleEntryKind,
    format_console_entry,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    AgentConsoleWidgets,
    TextViewportMetrics,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _blend_color(
    first: tuple[int, int, int], second: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * factor),
        round(first[1] + (second[1] - first[1]) * factor),
        round(first[2] + (second[2] - first[2]) * factor),
    )


def _kind_color(painter: Painter, entry: ConsoleEntry) -> tuple[int, int, int]:
    theme = painter.theme
    if entry.kind == ConsoleEntryKind.ERROR:
        return theme.color('status_errored')
    if entry.kind == ConsoleEntryKind.DEVIATION:
        return theme.warning
    if entry.kind == ConsoleEntryKind.SHELL:
        return theme.color('status_errored') if entry.is_dangerous else theme.warning
    if entry.kind == ConsoleEntryKind.WRITE:
        return theme.panel('spec')
    if entry.kind == ConsoleEntryKind.TOOL:
        return theme.panel('explore')
    if entry.kind == ConsoleEntryKind.NARRATION:
        return theme.panel('plan')
    if entry.kind == ConsoleEntryKind.BOT:
        return theme.accent
    if entry.kind == ConsoleEntryKind.TASK:
        return theme.panel('task')
    return theme.muted


def draw(
    painter: Painter,
    widgets: AgentConsoleWidgets,
    ide: IdeService,
    *,
    mouse_pos: tuple[int, int] | None = None,
    dragging_splitter: bool = False,
) -> None:
    theme = painter.theme
    console = ide.console.console
    rect = widgets['rect']
    header = widgets['header']
    expanded = widgets['expanded']
    active_workers = ide.planning.active_worker_count + ide.discover.active_worker_count
    breath = 0.5 + 0.5 * math.sin(ide.workspace.pulse_clock * 2.4)

    pygame.draw.rect(painter.surface, theme.surface, header)

    if not expanded and console.pulse.active:
        wash_color = _blend_color(
            theme.surface, theme.panel_header_focused_bg, console.pulse.intensity
        )
        pygame.draw.rect(painter.surface, wash_color, header)

    splitter = widgets['splitter']
    splitter_hovered = (
        expanded
        and splitter is not None
        and (dragging_splitter or (mouse_pos is not None and splitter.collidepoint(mouse_pos)))
    )
    border_color = theme.accent if splitter_hovered else theme.border
    border_width = 2 if splitter_hovered else 1
    pygame.draw.line(
        painter.surface, border_color, (rect.left, rect.top), (rect.right, rect.top), border_width
    )

    beacon_x = header.left + painter.scaled_pixels(16)
    beacon_radius = painter.scaled_pixels(4)
    latest = console.latest_entry()
    if active_workers > 0:
        beacon_color = _blend_color(theme.panel('task'), theme.accent, 0.45 + 0.55 * breath)
    elif console.unread_errors > 0 or (
        latest is not None and latest.kind == ConsoleEntryKind.ERROR
    ):
        beacon_color = theme.color('status_errored')
    elif console.unread_deviations > 0 or (
        latest is not None and latest.kind == ConsoleEntryKind.DEVIATION
    ):
        beacon_color = theme.warning
    else:
        beacon_color = theme.muted
    pygame.draw.circle(painter.surface, beacon_color, (beacon_x, header.centery), beacon_radius)

    cursor_x = beacon_x + painter.scaled_pixels(11)
    title_surf = painter.glyphs(painter.small_font, 'Agent Console', theme.text)
    painter.surface.blit(title_surf, (cursor_x, header.centery - title_surf.get_height() // 2))
    cursor_x += title_surf.get_width() + painter.scaled_pixels(12)

    right_bound = header.right - painter.scaled_pixels(12)
    for button_key in ('halt', 'resume', 'follow', 'copy', 'clear'):
        btn_rect = widgets[button_key]
        if btn_rect is not None:
            right_bound = min(right_bound, btn_rect.left - painter.scaled_pixels(8))
    if widgets['filter_buttons']:
        right_bound = min(
            right_bound, widgets['filter_buttons'][0][1].left - painter.scaled_pixels(10)
        )

    if expanded:
        _draw_expanded_context(painter, ide, header, cursor_x, right_bound, active_workers)
    else:
        _draw_collapsed_telemetry(painter, ide, header, cursor_x, right_bound, active_workers)

    for filter_name, pill_rect in widgets['filter_buttons']:
        is_active = console.active_filter == filter_name
        label = CONSOLE_FILTER_LABELS.get(filter_name, filter_name.title())
        pill_color = (
            theme.warning
            if filter_name == 'deviations' and is_active
            else theme.accent
            if is_active
            else theme.muted
        )
        if is_active:
            painter.box(
                pill_rect, border=pill_color, fill=theme.selected_row, radius=pill_rect.height // 2
            )
            painter.centered(label, pill_rect, pill_color, small=True)
        else:
            painter.box(
                pill_rect, border=theme.border, fill=theme.box, radius=pill_rect.height // 2
            )
            painter.centered(label, pill_rect, theme.muted, small=True)

    if widgets['halt'] is not None:
        painter.button(widgets['halt'], 'Halt', theme.color('status_halted'), primary=True)
    elif widgets['resume'] is not None:
        painter.button(widgets['resume'], 'Resume', theme.color('status_complete'), primary=True)
    if widgets['follow'] is not None:
        follow_color = theme.panel('task') if console.follow_tail else theme.muted
        painter.box(
            widgets['follow'],
            border=follow_color if console.follow_tail else theme.border,
            fill=theme.selected_row if console.follow_tail else theme.box,
            radius=widgets['follow'].height // 2,
        )
        painter.centered('Follow', widgets['follow'], follow_color, small=True)
    if widgets['copy'] is not None:
        filtered = console.filtered_entries()
        if filtered:
            if console.has_selection:
                selected_payload = console.selected_copy_text()
                copy_text, copy_notice = (
                    selected_payload
                    if selected_payload is not None
                    else (console.all_filtered_text(), 'Copied console log')
                )
            else:
                copy_text = console.all_filtered_text()
                copy_notice = (
                    f'Copied {len(filtered)} console {"entry" if len(filtered) == 1 else "entries"}'
                )
            painter.copy_button(
                widgets['copy'], copy_text, copy_notice, scope='console', mouse_pos=mouse_pos
            )
    if widgets['clear'] is not None:
        painter.button(widgets['clear'], 'Clear', theme.muted)

    body = widgets['body']
    if expanded and body is not None and body.height > 0:
        _draw_body(painter, widgets, ide, body, mouse_pos=mouse_pos)


def _draw_collapsed_telemetry(
    painter: Painter,
    ide: IdeService,
    header: pygame.Rect,
    left_x: int,
    right_bound: int,
    active_workers: int,
) -> None:
    theme = painter.theme
    console = ide.console.console

    badge_right = right_bound
    if console.unread_count > 0:
        if console.unread_errors > 0:
            badge_text = f'{console.unread_errors} err · {console.unread_count} new'
            badge_color = theme.color('status_errored')
        elif console.unread_deviations > 0:
            badge_text = f'{console.unread_deviations} deviations · {console.unread_count} new'
            badge_color = theme.warning
        else:
            badge_text = f'{console.unread_count} new'
            badge_color = theme.accent
        badge_surf = painter.glyphs(painter.small_font, badge_text, badge_color)
        badge_width = badge_surf.get_width() + painter.scaled_pixels(14)
        badge_height = painter.scaled_pixels(18)
        if badge_right - badge_width > left_x + painter.scaled_pixels(40):
            badge_rect = pygame.Rect(
                badge_right - badge_width,
                header.centery - badge_height // 2,
                badge_width,
                badge_height,
            )
            painter.pill(badge_rect, badge_text, badge_color)
            badge_right = badge_rect.left - painter.scaled_pixels(8)

    if active_workers > 0:
        worker_text = f'{active_workers} active'
        worker_surf = painter.glyphs(painter.small_font, worker_text, theme.panel('task'))
        worker_width = worker_surf.get_width() + painter.scaled_pixels(14)
        worker_height = painter.scaled_pixels(18)
        if badge_right - worker_width > left_x + painter.scaled_pixels(40):
            worker_rect = pygame.Rect(
                badge_right - worker_width,
                header.centery - worker_height // 2,
                worker_width,
                worker_height,
            )
            painter.pill(worker_rect, worker_text, theme.panel('task'))
            badge_right = worker_rect.left - painter.scaled_pixels(8)

    summary_width = badge_right - left_x
    if summary_width <= painter.scaled_pixels(24):
        return

    latest = console.latest_entry()
    if latest is not None:
        summary = f'[{latest.kind.badge}] {latest.source}: {latest.message}'
        summary_color = (
            theme.color('status_errored')
            if latest.kind == ConsoleEntryKind.ERROR
            else theme.warning
            if latest.kind == ConsoleEntryKind.DEVIATION
            else theme.text
            if active_workers > 0
            else theme.muted
        )
    elif active_workers > 0:
        summary = 'Workers running...'
        summary_color = theme.text
    else:
        summary = 'Idle — run a task or plan to stream live agent activity'
        summary_color = theme.muted

    painter.clipped(
        summary,
        pygame.Rect(left_x, header.top, summary_width, header.height),
        summary_color,
        small=True,
        pad=0,
        font=painter.code_font if latest is not None else None,
    )


def _draw_expanded_context(
    painter: Painter,
    ide: IdeService,
    header: pygame.Rect,
    left_x: int,
    right_bound: int,
    active_workers: int,
) -> None:
    theme = painter.theme
    available_width = right_bound - left_x
    if available_width <= painter.scaled_pixels(30):
        return

    active_context = ide.planning.active_task_context()
    queued = ide.planning.queued_task_count
    if active_context is not None:
        plan_name, _instructions, session_key = active_context
        queue_suffix = f' · +{queued} queued' if queued else ''
        context_text = f'{plan_name} ({session_key}){queue_suffix}'
        context_color = theme.panel('task')
    elif active_workers > 0:
        context_text = f'{active_workers} bot job(s) running'
        context_color = theme.accent
    else:
        total = len(ide.console.console.entries)
        context_text = f'{total} event(s)' if total else 'Idle'
        context_color = theme.muted

    painter.clipped(
        context_text,
        pygame.Rect(left_x, header.top, available_width, header.height),
        context_color,
        small=True,
        pad=0,
    )


def _draw_body(
    painter: Painter,
    widgets: AgentConsoleWidgets,
    ide: IdeService,
    body: pygame.Rect,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    console = ide.console.console
    console_bg = theme.color('console_surface')

    pygame.draw.rect(painter.surface, console_bg, body)
    pygame.draw.line(
        painter.surface, theme.border, (body.left, body.top - 1), (body.right, body.top - 1), 1
    )

    filtered = console.filtered_entries()
    if not filtered:
        empty_message = (
            'No agent activity yet — run a Task (r) or Plan (R) to stream live execution here.'
            if console.active_filter == 'all'
            else f"No entries match the '{CONSOLE_FILTER_LABELS.get(console.active_filter, console.active_filter)}' filter."
        )
        painter.centered(empty_message, body, theme.muted, small=True)
        return

    time_sample = painter.glyphs(painter.code_font, '00:00:00', theme.muted)
    time_width = max(painter.scaled_pixels(62), time_sample.get_width() + painter.scaled_pixels(4))
    badge_width = painter.scaled_pixels(50)
    badge_height = painter.scaled_pixels(16)
    source_width = painter.scaled_pixels(126)
    col_gap = painter.scaled_pixels(8)
    left_pad = painter.scaled_pixels(12)
    row_copy_size = painter.scaled_pixels(18)
    message_col_offset = (
        left_pad + time_width + col_gap + badge_width + col_gap + source_width + col_gap
    )
    space_width = painter.space_width(painter.code_font)
    selection = console.text_selection

    for entry_index, row_rect in widgets['entry_rows']:
        if entry_index < 0 or entry_index >= len(filtered):
            continue
        entry = filtered[entry_index]
        kind_color = _kind_color(painter, entry)
        row_hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
        is_row_selected = False
        if selection is not None and not selection.is_empty and selection.line_mode:
            lo, hi = selection.line_range
            is_row_selected = lo <= entry_index <= hi
        elif selection is None and console.selected_entry_index == entry_index:
            is_row_selected = True

        if is_row_selected:
            pygame.draw.rect(painter.surface, theme.selected_row, row_rect)
        elif entry.kind in (ConsoleEntryKind.ERROR, ConsoleEntryKind.DEVIATION):
            tint_color = _blend_color(console_bg, kind_color, 18.0 / 255.0)
            pygame.draw.rect(painter.surface, tint_color, row_rect)
            rail = pygame.Rect(
                row_rect.left,
                row_rect.top + 2,
                painter.scaled_pixels(3),
                max(4, row_rect.height - 4),
            )
            pygame.draw.rect(painter.surface, kind_color, rail, border_radius=1)
        elif row_hovered:
            pygame.draw.rect(painter.surface, theme.surface, row_rect)

        cursor_x = row_rect.left + left_pad
        time_rect = pygame.Rect(cursor_x, row_rect.top, time_width, row_rect.height)
        painter.clipped(entry.timestamp, time_rect, theme.muted, pad=0, font=painter.code_font)
        cursor_x += time_width + col_gap

        badge_rect = pygame.Rect(
            cursor_x, row_rect.centery - badge_height // 2, badge_width, badge_height
        )
        painter.box(
            badge_rect, border=kind_color, fill=theme.surface, radius=painter.scaled_pixels(4)
        )
        painter.centered(entry.kind.badge, badge_rect, kind_color, small=True)
        cursor_x += badge_width + col_gap

        source_rect = pygame.Rect(cursor_x, row_rect.top, source_width, row_rect.height)
        painter.clipped(entry.source, source_rect, kind_color, pad=0, font=painter.code_font)
        cursor_x += source_width + col_gap

        row_copy_rect = pygame.Rect(
            row_rect.right - row_copy_size - painter.scaled_pixels(4),
            row_rect.centery - row_copy_size // 2,
            row_copy_size,
            row_copy_size,
        )
        message_right = (
            row_copy_rect.left - painter.scaled_pixels(4)
            if row_hovered
            else row_rect.right - painter.scaled_pixels(8)
        )
        message_width = max(10, message_right - cursor_x)
        message_rect = pygame.Rect(cursor_x, row_rect.top, message_width, row_rect.height)
        if selection is not None and not selection.is_empty and not selection.line_mode:
            col_span = selection.line_column_span(entry_index, len(entry.message))
            if col_span is not None:
                start_col, end_col = col_span
                sx0 = cursor_x + painter._measure_text(painter.code_font, entry.message[:start_col])
                sx1 = cursor_x + painter._measure_text(painter.code_font, entry.message[:end_col])
                _sel_start, sel_end = selection.ordered
                if entry_index < sel_end.line:
                    sx1 += space_width
                vis_left = max(message_rect.left, sx0)
                vis_right = min(message_rect.right, sx1)
                if vis_right > vis_left:
                    pygame.draw.rect(
                        painter.surface,
                        theme.text_selection,
                        pygame.Rect(
                            vis_left,
                            row_rect.top + 1,
                            max(2, vis_right - vis_left),
                            max(4, row_rect.height - 2),
                        ),
                        border_radius=2,
                    )
        message_color = (
            theme.color('status_errored')
            if entry.kind == ConsoleEntryKind.ERROR
            else theme.warning
            if entry.kind == ConsoleEntryKind.DEVIATION
            else theme.text
        )
        painter.clipped(entry.message, message_rect, message_color, pad=0, font=painter.code_font)
        painter.copy_button(
            row_copy_rect,
            format_console_entry(entry),
            'Copied console entry',
            scope='console',
            mouse_pos=mouse_pos,
            idle_visible=row_hovered,
            clip_rect=body,
            icon_px=11,
        )

    if widgets['entry_rows']:
        first_idx, first_row = widgets['entry_rows'][0]
        last_row = widgets['entry_rows'][-1][1]
        msg_left = first_row.left + message_col_offset
        msg_right = max(msg_left + 10, first_row.right - row_copy_size - painter.scaled_pixels(6))
        rows_height = max(first_row.height, last_row.bottom - first_row.top)
        painter.register_text_viewport(
            TextViewportMetrics(
                surface='console',
                body_rect=body.copy(),
                text_rect=pygame.Rect(msg_left, first_row.top, msg_right - msg_left, rows_height),
                gutter_rect=pygame.Rect(
                    first_row.left, first_row.top, max(1, msg_left - first_row.left), rows_height
                ),
                origin_x=msg_left,
                origin_y=first_row.top,
                line_height=first_row.height,
                char_width=space_width,
                scroll_y=float(first_idx),
                scroll_x_pixels=0,
                total_lines=len(filtered),
                visible_first_index=first_idx,
            )
        )

    scrollbar = widgets['scrollbar']
    visible_rows = widgets['visible_rows']
    if scrollbar is not None and visible_rows > 0 and len(filtered) > visible_rows:
        pygame.draw.rect(
            painter.surface, theme.surface, scrollbar, border_radius=scrollbar.width // 2
        )
        total = len(filtered)
        max_scroll = max(1, total - visible_rows)
        scroll_ratio = console.effective_scroll(visible_rows) / float(max_scroll)
        thumb_height = max(
            painter.scaled_pixels(18), round(scrollbar.height * (visible_rows / float(total)))
        )
        thumb_y = scrollbar.top + round((scrollbar.height - thumb_height) * scroll_ratio)
        thumb_rect = pygame.Rect(scrollbar.left, thumb_y, scrollbar.width, thumb_height)
        bar_hot = painter.active_scrollbar == 'console' or (
            mouse_pos is not None
            and scrollbar.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
        )
        pygame.draw.rect(
            painter.surface,
            theme.accent if bar_hot else theme.border_strong,
            thumb_rect,
            border_radius=scrollbar.width // 2,
        )
        painter.register_scrollbar(
            'console',
            scrollbar,
            thumb_rect,
            max_scroll=float(max_scroll),
            current_scroll=float(console.effective_scroll(visible_rows)),
            orientation='vertical',
            extra=visible_rows,
        )
