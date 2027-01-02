import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.diagnostics.report import format_debug_report_markdown
from dandy_ide.domain.keymap import hint_item, join_hints
from dandy_ide.infrastructure.workspace_renderer.geometry import DebugInspectorWidgets
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    draw_modal_body_box,
    draw_modal_shell,
    wrap_paragraphs,
)
from dandy_ide.infrastructure.workspace_renderer.settings import draw_toggle_switch
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _severity_color(painter: Painter, severity: str) -> tuple[int, int, int]:
    theme = painter.theme
    if severity == 'error':
        return theme.color('status_errored')
    if severity == 'warn':
        return theme.warning
    if severity == 'ok':
        return theme.color('status_complete')
    return theme.muted


def _draw_pill(
    painter: Painter,
    rect: pygame.Rect,
    label: str,
    *,
    active: bool = False,
    accent_color: tuple[int, int, int] | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    hovered = mouse_pos is not None and rect.collidepoint(mouse_pos)
    accent = accent_color if accent_color is not None else theme.accent
    fill = theme.selected_row if (active or hovered) else theme.surface
    border = accent if (active or hovered) else theme.border_strong
    text_color = accent if (active or hovered) else theme.text
    radius = painter.scaled_pixels(4)
    pygame.draw.rect(painter.surface, fill, rect, border_radius=radius)
    pygame.draw.rect(painter.surface, border, rect, width=1, border_radius=radius)
    painter.centered(label, rect, text_color, small=True)


def _draw_vertical_scrollbar(
    painter: Painter,
    container: pygame.Rect,
    *,
    target: str,
    content_height: int,
    scroll_y: float,
    max_scroll_y: float,
    mouse_pos: tuple[int, int] | None,
) -> None:
    if max_scroll_y <= 0.0 or container.height <= 20:
        return
    theme = painter.theme
    bar_w = max(4, painter.scaled_pixels(5))
    inset = painter.scaled_pixels(3)
    track = pygame.Rect(
        container.right - bar_w - inset,
        container.top + inset,
        bar_w,
        max(12, container.height - 2 * inset),
    )
    ratio = min(1.0, container.height / float(max(1, content_height)))
    thumb_h = max(painter.scaled_pixels(20), round(track.height * ratio))
    frac = scroll_y / max(1.0, max_scroll_y)
    thumb_y = track.top + round((track.height - thumb_h) * frac)
    thumb = pygame.Rect(track.left, thumb_y, track.width, thumb_h)
    hot = painter.active_scrollbar == target or (
        mouse_pos is not None
        and track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
    )
    pygame.draw.rect(
        painter.surface,
        theme.accent if hot else theme.border_strong,
        thumb,
        border_radius=max(2, bar_w // 2),
    )
    painter.register_scrollbar(
        target,
        track,
        thumb,
        max_scroll=max_scroll_y,
        current_scroll=scroll_y,
        orientation='vertical',
    )


def _draw_kpi_strip(painter: Painter, cards: list[pygame.Rect], ide: IdeService) -> None:
    state = ide.workspace.debug_inspector
    if not cards or state is None or state.snapshot is None:
        return
    snap = state.snapshot
    theme = painter.theme
    perf = snap.frame_perf
    items = (
        (
            'Errors',
            str(snap.error_count),
            f'{snap.flight_error_count} flight fail',
            'error' if (snap.error_count or snap.flight_error_count) else 'ok',
        ),
        (
            'Workers & Threads',
            f'{snap.active_worker_count} active',
            f'{snap.thread_count} threads',
            'ok' if snap.active_worker_count > 0 else 'normal',
        ),
        (
            'LLM Flight Buffer',
            f'{snap.flight_event_count} events',
            'live ring / 500',
            'warn' if snap.flight_error_count > 0 else 'normal',
        ),
        (
            'Frame Perf',
            f'{perf.avg_frame_ms:.1f}ms avg',
            f'p95 {perf.p95_frame_ms:.1f}ms · {perf.draw_ratio * 100:.0f}% draw',
            'warn' if perf.p95_frame_ms > 25.0 else 'ok',
        ),
    )
    radius = painter.scaled_pixels(6)
    pad = painter.scaled_pixels(8)
    for rect, (title, headline, sub, severity) in zip(cards, items, strict=False):
        painter.box(rect, border=theme.border, fill=theme.surface, radius=radius)
        accent = _severity_color(painter, severity)
        dot_r = painter.indicator_dot_radius
        painter.indicator_dot(
            (rect.left + pad + dot_r, rect.top + painter.scaled_pixels(12)), accent
        )
        title_rect = pygame.Rect(
            rect.left + pad + dot_r * 2 + painter.scaled_pixels(6),
            rect.top + painter.scaled_pixels(4),
            max(20, rect.width - 2 * pad - dot_r * 2 - painter.scaled_pixels(6)),
            painter.scaled_pixels(16),
        )
        painter.clipped(title, title_rect, theme.muted, pad=0, small=True)
        val_rect = pygame.Rect(
            rect.left + pad,
            rect.top + painter.scaled_pixels(20),
            max(20, rect.width - 2 * pad),
            painter.scaled_pixels(22),
        )
        painter.clipped(f'{headline}  ·  {sub}', val_rect, theme.text, pad=0, small=True)


def _draw_debug_logging_toggle(
    painter: Painter, rect: pygame.Rect, *, enabled: bool, mouse_pos: tuple[int, int] | None = None
) -> None:
    theme = painter.theme
    hovered = mouse_pos is not None and rect.collidepoint(mouse_pos)
    switch_w = painter.scaled_pixels(38)
    switch_h = painter.scaled_pixels(20)
    switch_gap = painter.scaled_pixels(8)
    switch_rect = pygame.Rect(
        rect.right - switch_w, rect.centery - switch_h // 2, switch_w, switch_h
    )
    label_rect = pygame.Rect(
        rect.left, rect.top, max(10, switch_rect.left - switch_gap - rect.left), rect.height
    )
    label_color = theme.text if (enabled or hovered) else theme.muted
    label_surface = painter.glyphs(painter.small_font, 'Debug Logging', label_color)
    label_x = max(label_rect.left, label_rect.right - label_surface.get_width())
    label_y = label_rect.centery - label_surface.get_height() // 2
    old_clip = painter.surface.get_clip()
    painter.surface.set_clip(label_rect.clip(old_clip) if old_clip is not None else label_rect)
    painter.surface.blit(label_surface, (label_x, label_y))
    painter.surface.set_clip(old_clip)
    draw_toggle_switch(painter, switch_rect, enabled=enabled, hovered=hovered)


def draw(
    painter: Painter,
    widgets: DebugInspectorWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int = 0,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    state = ide.workspace.debug_inspector
    if state is None:
        return

    theme = painter.theme
    rect = widgets['rect']
    close_btn = widgets['close']
    debug_logging_btn = widgets['debug_logging_button']
    pause_btn = widgets['pause_button']
    refresh_btn = widgets['refresh_button']
    copy_report_btn = widgets['copy_report_button']
    export_btn = widgets['export_button']

    snap = state.snapshot
    accent = theme.color('panel_plan')
    status_tag = 'PAUSED' if state.paused else 'LIVE'
    stamp = snap.captured_at if snap is not None else 'loading...'
    title = f'Debug Inspector  ·  {status_tag}  ·  {stamp}'
    controls_reserve = max(0, close_btn.left - pause_btn.left) + painter.scaled_pixels(10)

    draw_modal_shell(
        painter,
        rect,
        close_btn,
        title=title,
        icon_name='ui/terminal',
        icon_color=accent,
        border_color=accent,
        mouse_pos=mouse_pos,
        right_reserve=controls_reserve,
    )

    _draw_pill(
        painter,
        pause_btn,
        'Paused' if state.paused else 'Live',
        active=state.paused,
        accent_color=theme.warning if state.paused else theme.color('status_complete'),
        mouse_pos=mouse_pos,
    )
    _draw_pill(painter, refresh_btn, 'Refresh', mouse_pos=mouse_pos)

    report_text = format_debug_report_markdown(snap) if snap is not None else ''
    _draw_pill(painter, copy_report_btn, 'Copy Report', mouse_pos=mouse_pos)
    painter.register_copy_target(
        copy_report_btn, report_text, 'Copied diagnostics report', scope='debug_inspector'
    )
    _draw_pill(painter, export_btn, 'Export', mouse_pos=mouse_pos)

    for tab_id, tab_label, tab_rect in widgets['tabs']:
        _draw_pill(
            painter,
            tab_rect,
            tab_label,
            active=state.active_tab == tab_id,
            accent_color=accent,
            mouse_pos=mouse_pos,
        )

    _draw_debug_logging_toggle(
        painter, debug_logging_btn, enabled=state.live_debug_logging, mouse_pos=mouse_pos
    )

    _draw_kpi_strip(painter, widgets['kpi_cards'], ide)

    active_filter = state.active_filter()
    for filter_key, label, chip_rect in widgets['filter_chips']:
        _draw_pill(
            painter,
            chip_rect,
            label,
            active=active_filter == filter_key,
            accent_color=theme.accent,
            mouse_pos=mouse_pos,
        )

    for _action_id, label, action_rect in widgets['action_buttons']:
        _draw_pill(painter, action_rect, label, accent_color=theme.accent, mouse_pos=mouse_pos)

    search_rect = widgets['search']
    search_focused = active_field == 'debug_search'
    search_text = buffer if search_focused else state.search_query
    painter.field(
        search_rect,
        search_text,
        active=search_focused,
        placeholder='/ Filter rows...',
        cursor=cursor if search_focused else None,
    )

    list_rect = widgets['list_rect']
    draw_modal_body_box(painter, list_rect)
    rows = state.filtered_rows()
    list_pad = painter.scaled_pixels(6)
    inner_list = list_rect.inflate(-2 * list_pad, -2 * list_pad)
    row_h = painter.scaled_pixels(28)
    row_gap = painter.scaled_pixels(2)
    row_step = row_h + row_gap
    list_content_h = max(0, len(rows) * row_step - row_gap)
    max_list_scroll = max(0.0, float(list_content_h - max(1, inner_list.height)))

    old_clip = painter.surface.get_clip()
    painter.surface.set_clip(inner_list)
    if not rows:
        painter.centered(
            'No diagnostic items match the current filter.', inner_list, theme.muted, small=True
        )
    else:
        badge_w = painter.scaled_pixels(72)
        title_min_w = painter.scaled_pixels(160)
        pad_x = painter.scaled_pixels(6)
        for index, row_rect in widgets['list_rows']:
            if index >= len(rows):
                continue
            item = rows[index]
            selected = index == state.selected_index
            hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
            if selected or hovered:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row if selected else theme.box,
                    row_rect,
                    border_radius=painter.scaled_pixels(4),
                )
            if selected:
                pygame.draw.rect(
                    painter.surface,
                    accent,
                    pygame.Rect(row_rect.left, row_rect.top + 3, 3, max(4, row_rect.height - 6)),
                    border_radius=2,
                )

            sev_color = _severity_color(painter, item.severity)
            badge_rect = pygame.Rect(
                row_rect.left + pad_x,
                row_rect.top + painter.scaled_pixels(4),
                badge_w,
                max(14, row_rect.height - painter.scaled_pixels(8)),
            )
            pygame.draw.rect(
                painter.surface, theme.surface, badge_rect, border_radius=painter.scaled_pixels(3)
            )
            pygame.draw.rect(
                painter.surface,
                sev_color,
                badge_rect,
                width=1,
                border_radius=painter.scaled_pixels(3),
            )
            painter.centered(item.badge[:8], badge_rect, sev_color, small=True)

            rem_x = badge_rect.right + painter.scaled_pixels(8)
            rem_w = max(40, row_rect.right - rem_x - pad_x)
            title_w = min(max(title_min_w, rem_w // 3), max(40, rem_w - painter.scaled_pixels(80)))
            title_rect = pygame.Rect(rem_x, row_rect.top, title_w, row_rect.height)
            painter.clipped(item.title, title_rect, theme.text, pad=0, small=True)

            sub_x = title_rect.right + painter.scaled_pixels(8)
            sub_w = max(20, row_rect.right - sub_x - pad_x)
            if sub_w > 24:
                sub_rect = pygame.Rect(sub_x, row_rect.top, sub_w, row_rect.height)
                painter.clipped(item.subtitle, sub_rect, theme.muted, pad=0, small=True)
    painter.surface.set_clip(old_clip)

    _draw_vertical_scrollbar(
        painter,
        list_rect,
        target='debug_list_v',
        content_height=list_content_h,
        scroll_y=state.list_scroll,
        max_scroll_y=max_list_scroll,
        mouse_pos=mouse_pos,
    )

    detail_rect = widgets['detail_rect']
    draw_modal_body_box(painter, detail_rect)
    detail_header_h = widgets['detail_header_height']
    detail_header = pygame.Rect(
        detail_rect.left, detail_rect.top, detail_rect.width, detail_header_h
    )
    pygame.draw.line(
        painter.surface,
        theme.border,
        (detail_rect.left + 1, detail_header.bottom),
        (detail_rect.right - 1, detail_header.bottom),
        1,
    )

    selected = state.selected_row()
    detail_copy_btn = widgets['detail_copy_button']
    detail_title = f'{selected.badge}  ·  {selected.title}' if selected is not None else 'Details'
    detail_title_rect = pygame.Rect(
        detail_rect.left + painter.scaled_pixels(10),
        detail_header.top,
        max(40, detail_copy_btn.left - detail_rect.left - painter.scaled_pixels(16)),
        detail_header.height,
    )
    painter.clipped(detail_title, detail_title_rect, theme.muted, pad=0, small=True)

    detail_text = (
        selected.detail
        if selected is not None
        else 'Select any item above to inspect full details, tracebacks, or redacted payloads.'
    )
    _draw_pill(painter, detail_copy_btn, 'Copy', mouse_pos=mouse_pos)
    painter.register_copy_target(
        detail_copy_btn, detail_text, 'Copied detail text', scope='debug_inspector'
    )

    detail_body = pygame.Rect(
        detail_rect.left + painter.scaled_pixels(10),
        detail_header.bottom + painter.scaled_pixels(6),
        max(40, detail_rect.width - painter.scaled_pixels(26)),
        max(20, detail_rect.bottom - detail_header.bottom - painter.scaled_pixels(12)),
    )
    wrapped_lines = wrap_paragraphs(painter, painter.code_font, detail_text, detail_body.width)
    line_h = max(14, painter.code_font.get_linesize() + painter.scaled_pixels(2))
    detail_content_h = len(wrapped_lines) * line_h
    max_detail_scroll = max(0.0, float(detail_content_h - detail_body.height))
    state.clamp_scrolls(max_list_scroll, max_detail_scroll, row_step=float(row_step))

    painter.surface.set_clip(detail_body)
    first_line = max(0, int(state.detail_scroll // max(1, line_h)))
    y = detail_body.top - int(state.detail_scroll - first_line * line_h)
    for line in wrapped_lines[first_line:]:
        if y >= detail_body.bottom:
            break
        if line:
            painter.surface.blit(
                painter.glyphs(painter.code_font, line, theme.text), (detail_body.left, y)
            )
        y += line_h
    painter.surface.set_clip(old_clip)

    _draw_vertical_scrollbar(
        painter,
        pygame.Rect(
            detail_rect.left,
            detail_header.bottom,
            detail_rect.width,
            max(1, detail_rect.bottom - detail_header.bottom),
        ),
        target='debug_detail_v',
        content_height=detail_content_h,
        scroll_y=state.detail_scroll,
        max_scroll_y=max_detail_scroll,
        mouse_pos=mouse_pos,
    )

    footer_rect = widgets['footer_rect']
    if state.status_notice:
        painter.clipped(
            state.status_notice, footer_rect, theme.color('status_complete'), pad=0, small=True
        )
    else:
        count_prefix = f'{len(rows)} rows  ·  '
        keymap = ide.keymap.keymap
        footer_hint = join_hints(
            '1-7 tabs',
            '↑↓ select',
            hint_item(keymap, 'debug_filter', 'filter'),
            hint_item(keymap, 'debug_refresh', 'refresh'),
            hint_item(keymap, 'debug_pause', 'pause'),
            hint_item(keymap, 'debug_copy_report', 'copy'),
            hint_item(keymap, 'debug_export', 'export'),
            hint_item(keymap, 'debug_capture_stacks', 'stacks'),
            hint_item(keymap, 'escape', 'close'),
        )
        painter.clipped(count_prefix + footer_hint, footer_rect, theme.muted, pad=0, small=True)
