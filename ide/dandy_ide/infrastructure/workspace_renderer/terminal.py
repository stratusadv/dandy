from collections import OrderedDict

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.terminal.cells import ColorKind, TerminalColor, TerminalRow, xterm_256_to_rgb
from dandy_ide.domain.terminal.screen import CursorStyle
from dandy_ide.domain.terminal.session import TerminalPane, TerminalStatus
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_HEADER_PX, ICON_INLINE_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    TerminalPaneGeometry,
    TerminalWidgets,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_ANSI_16_ROLES: tuple[str, ...] = (
    'ansi_black',
    'ansi_red',
    'ansi_green',
    'ansi_yellow',
    'ansi_blue',
    'ansi_magenta',
    'ansi_cyan',
    'ansi_white',
    'ansi_bright_black',
    'ansi_bright_red',
    'ansi_bright_green',
    'ansi_bright_yellow',
    'ansi_bright_blue',
    'ansi_bright_magenta',
    'ansi_bright_cyan',
    'ansi_bright_white',
)

_ROW_CACHE_LIMIT = 512
_ROW_SURFACE_CACHE: OrderedDict[tuple[object, ...], pygame.Surface] = OrderedDict()


def clear_terminal_row_cache() -> None:
    _ROW_SURFACE_CACHE.clear()


def _terminal_status_color(painter: Painter, status: TerminalStatus) -> tuple[int, int, int]:
    theme = painter.theme
    if status == TerminalStatus.BUSY:
        return theme.color('status_in_progress')
    if status == TerminalStatus.ERROR:
        return theme.color('status_errored')
    return theme.color('status_complete')


def _blend_color(
    first: tuple[int, int, int], second: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * factor),
        round(first[1] + (second[1] - first[1]) * factor),
        round(first[2] + (second[2] - first[2]) * factor),
    )


def _resolve_color(
    painter: Painter,
    color: TerminalColor,
    *,
    default_rgb: tuple[int, int, int],
    bright_boost: bool = False,
) -> tuple[int, int, int]:
    if color.kind == ColorKind.DEFAULT:
        return default_rgb
    if color.kind == ColorKind.ANSI_16:
        idx = color.index
        if bright_boost and idx < 8:
            idx += 8
        return painter.theme.color(_ANSI_16_ROLES[idx])
    if color.kind == ColorKind.ANSI_256:
        return xterm_256_to_rgb(color.index)
    return (color.red, color.green, color.blue)


def draw(
    painter: Painter,
    widgets: TerminalWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int = 0,
    mouse_pos: tuple[int, int] | None = None,
    dragging_splitter: bool = False,
) -> None:
    theme = painter.theme
    terminal_svc = ide.terminal
    rect = widgets['rect']
    header = widgets['header']
    expanded = widgets['expanded']
    active_workers = ide.planning.active_worker_count + ide.discover.active_worker_count

    header_bg = theme.panel_header_focused_bg if terminal_svc.is_focused else theme.surface
    pygame.draw.rect(painter.surface, header_bg, header)

    if expanded:
        _draw_expanded_header(painter, widgets, ide, mouse_pos=mouse_pos)
    else:
        _draw_collapsed_header(
            painter,
            widgets,
            ide,
            header.left + painter.scaled_pixels(12),
            active_workers,
            mouse_pos=mouse_pos,
        )

    splitter = widgets['splitter']
    splitter_hovered = (
        expanded
        and splitter is not None
        and (dragging_splitter or (mouse_pos is not None and splitter.collidepoint(mouse_pos)))
    )
    border_color = theme.accent if (splitter_hovered or terminal_svc.is_focused) else theme.border
    border_width = 2 if splitter_hovered else 1
    pygame.draw.line(
        painter.surface, border_color, (rect.left, rect.top), (rect.right, rect.top), border_width
    )

    if widgets['halt'] is not None:
        painter.button(widgets['halt'], 'Halt', theme.color('status_halted'), primary=True)
    elif widgets['resume'] is not None:
        painter.button(widgets['resume'], 'Resume', theme.color('status_complete'), primary=True)

    if expanded and widgets['search_bar'] is not None:
        _draw_search_bar(
            painter,
            widgets,
            ide,
            active_field=active_field,
            buffer=buffer,
            cursor=cursor,
            mouse_pos=mouse_pos,
        )

    body = widgets['body']
    if expanded and body is not None and body.height > 0:
        _draw_body(painter, widgets, ide, body, mouse_pos=mouse_pos)

    if expanded and widgets['profile_menu'] is not None:
        _draw_profile_menu(painter, widgets, mouse_pos=mouse_pos)


def _draw_collapsed_header(
    painter: Painter,
    widgets: TerminalWidgets,
    ide: IdeService,
    left_x: int,
    active_workers: int,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    header = widgets['header']
    terminal_svc = ide.terminal
    right_bound = header.right - painter.scaled_pixels(12)
    for key in ('halt', 'resume'):
        btn = widgets[key]
        if btn is not None:
            right_bound = min(right_bound, btn.left - painter.scaled_pixels(8))

    title_surf = painter.glyphs(painter.small_font, 'Terminal', theme.text)
    painter.surface.blit(title_surf, (left_x, header.centery - title_surf.get_height() // 2))
    cursor_x = left_x + title_surf.get_width() + painter.scaled_pixels(10)

    if active_workers > 0:
        badge_text = f'{active_workers} agent active'
        badge_surf = painter.glyphs(painter.small_font, badge_text, theme.panel('task'))
        badge_w = badge_surf.get_width() + painter.scaled_pixels(14)
        badge_h = painter.scaled_pixels(18)
        if right_bound - badge_w > cursor_x + painter.scaled_pixels(40):
            badge_rect = pygame.Rect(
                right_bound - badge_w, header.centery - badge_h // 2, badge_w, badge_h
            )
            painter.pill(badge_rect, badge_text, theme.panel('task'))
            right_bound = badge_rect.left - painter.scaled_pixels(8)

    collapsed_tabs = widgets['collapsed_tabs']
    if collapsed_tabs:
        status_by_id = {tab.tab_id: tab.status for tab in terminal_svc.tabs}
        active_tab_id = terminal_svc.workspace.active_tab_id
        chip_radius = painter.scaled_pixels(4)
        dot_radius = painter.indicator_dot_radius
        last_chip_right = cursor_x
        for tab_id, title, chip_rect in collapsed_tabs:
            status = status_by_id.get(tab_id, TerminalStatus.IDLE)
            status_color = _terminal_status_color(painter, status)
            is_active = tab_id == active_tab_id
            hovered = mouse_pos is not None and chip_rect.collidepoint(mouse_pos)
            fill = theme.selected_row if is_active else (theme.box if hovered else theme.background)
            border = theme.border_strong if (is_active or hovered) else theme.border
            painter.box(chip_rect, border=border, fill=fill, radius=chip_radius)
            is_dot_only = chip_rect.width < painter.scaled_pixels(40)
            if is_dot_only:
                painter.indicator_dot(chip_rect.center, status_color)
            else:
                dot_cx = chip_rect.left + painter.scaled_pixels(8) + dot_radius
                painter.indicator_dot((dot_cx, chip_rect.centery), status_color)
                label_left = dot_cx + dot_radius + painter.scaled_pixels(6)
                label_rect = pygame.Rect(
                    label_left,
                    chip_rect.top,
                    max(6, chip_rect.right - label_left - painter.scaled_pixels(6)),
                    chip_rect.height,
                )
                painter.clipped(
                    title,
                    label_rect,
                    theme.text if (is_active or hovered) else theme.muted,
                    small=True,
                    pad=0,
                )
            last_chip_right = chip_rect.right

        hidden_count = len(terminal_svc.tabs) - len(collapsed_tabs)
        if hidden_count > 0:
            overflow_x = last_chip_right + painter.scaled_pixels(6)
            overflow_w = right_bound - overflow_x
            if overflow_w > painter.scaled_pixels(20):
                painter.clipped(
                    f'+{hidden_count}',
                    pygame.Rect(overflow_x, header.top, overflow_w, header.height),
                    theme.muted,
                    small=True,
                    pad=0,
                )
        return

    summary_w = right_bound - cursor_x
    if summary_w <= painter.scaled_pixels(24):
        return

    toggle_key = ide.chord_hint('terminal')
    collapsed_hint = (
        f'{toggle_key} to open interactive terminal'
        if toggle_key
        else 'Click to open interactive terminal'
    )
    painter.clipped(
        collapsed_hint,
        pygame.Rect(cursor_x, header.top, summary_w, header.height),
        theme.muted,
        small=True,
        pad=0,
    )


def _draw_header_icon_cell(
    painter: Painter,
    button_rect: pygame.Rect,
    icon_name: str,
    *,
    icon_color: tuple[int, int, int],
    fill: tuple[int, int, int] | None = None,
    border_side: str = 'left',
    active_accent: tuple[int, int, int] | None = None,
    icon_px: int = ICON_HEADER_PX,
) -> None:
    theme = painter.theme
    if fill is not None:
        interior = pygame.Rect(
            button_rect.left + (1 if border_side == 'left' else 0),
            button_rect.top,
            max(0, button_rect.width - 1),
            max(0, button_rect.height),
        )
        pygame.draw.rect(painter.surface, fill, interior)
    border_x = button_rect.left if border_side == 'left' else button_rect.right - 1
    pygame.draw.line(
        painter.surface,
        theme.border,
        (border_x, button_rect.top),
        (border_x, button_rect.bottom - 1),
        1,
    )
    if active_accent is not None:
        rail_height = max(2, painter.scaled_pixels(2))
        pygame.draw.rect(
            painter.surface,
            active_accent,
            pygame.Rect(
                button_rect.left + (1 if border_side == 'left' else 0),
                button_rect.bottom - rail_height,
                max(0, button_rect.width - 1),
                rail_height,
            ),
        )
    painter.icon(icon_name, button_rect.center, painter.scaled_pixels(icon_px), icon_color)


def _draw_expanded_header(
    painter: Painter,
    widgets: TerminalWidgets,
    ide: IdeService,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    terminal_svc = ide.terminal
    active_tab_id = terminal_svc.workspace.active_tab_id

    active_tab_fill = theme.selected_row if theme.is_light else theme.field
    status_by_id = {tab.tab_id: tab.status for tab in terminal_svc.tabs}
    dot_radius = painter.indicator_dot_radius
    for tab_id, title, tab_rect, close_rect in widgets['tabs']:
        is_active = tab_id == active_tab_id
        hovered = mouse_pos is not None and tab_rect.collidepoint(mouse_pos)
        fill = active_tab_fill if is_active else (theme.background if hovered else None)
        if fill is not None:
            pygame.draw.rect(
                painter.surface,
                fill,
                pygame.Rect(
                    tab_rect.left, tab_rect.top, max(0, tab_rect.width - 1), tab_rect.height
                ),
            )
        pygame.draw.line(
            painter.surface,
            theme.border,
            (tab_rect.right - 1, tab_rect.top),
            (tab_rect.right - 1, tab_rect.bottom - 1),
            1,
        )
        if is_active:
            rail_height = max(2, painter.scaled_pixels(2))
            pygame.draw.rect(
                painter.surface,
                theme.accent if terminal_svc.is_focused else theme.border_strong,
                pygame.Rect(
                    tab_rect.left,
                    tab_rect.bottom - rail_height,
                    max(0, tab_rect.width - 1),
                    rail_height,
                ),
            )

        status_color = _terminal_status_color(
            painter, status_by_id.get(tab_id, TerminalStatus.IDLE)
        )
        dot_cx = tab_rect.left + painter.scaled_pixels(10) + dot_radius
        painter.indicator_dot((dot_cx, tab_rect.centery), status_color)

        label_left = dot_cx + dot_radius + painter.scaled_pixels(6)
        label_rect = pygame.Rect(
            label_left,
            tab_rect.top,
            max(8, close_rect.left - label_left - painter.scaled_pixels(4)),
            tab_rect.height,
        )
        painter.clipped(
            title,
            label_rect,
            theme.text if (is_active or hovered) else theme.panel_header,
            small=True,
            pad=0,
        )
        close_hot = mouse_pos is not None and close_rect.collidepoint(mouse_pos)
        painter.icon(
            'ui/close',
            close_rect.center,
            size=painter.scaled_pixels(11),
            color=theme.icon_active if close_hot else theme.icon_muted,
        )

    if widgets['new_tab'] is not None:
        btn = widgets['new_tab']
        hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
        _draw_header_icon_cell(
            painter,
            btn,
            'ui/plus',
            icon_color=theme.icon_active if hot else theme.icon,
            fill=theme.background if hot else None,
            border_side='right',
            icon_px=ICON_INLINE_PX,
        )

    if widgets['profile_button'] is not None:
        btn = widgets['profile_button']
        menu_open = terminal_svc.drawer.profile_menu_open
        hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
        _draw_header_icon_cell(
            painter,
            btn,
            'ui/chevron_down',
            icon_color=theme.accent if menu_open else (theme.icon_active if hot else theme.icon),
            fill=theme.field if menu_open else (theme.background if hot else None),
            border_side='right',
            active_accent=theme.accent if menu_open else None,
            icon_px=ICON_INLINE_PX,
        )

    if widgets['split_button'] is not None:
        btn = widgets['split_button']
        hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
        _draw_header_icon_cell(
            painter,
            btn,
            'ui/split',
            icon_color=theme.icon_active if hot else theme.icon,
            fill=theme.background if hot else None,
            border_side='left',
        )

    if widgets['search_button'] is not None:
        btn = widgets['search_button']
        active = terminal_svc.workspace.search.open
        hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
        _draw_header_icon_cell(
            painter,
            btn,
            'ui/search',
            icon_color=theme.accent if active else (theme.icon_active if hot else theme.icon),
            fill=theme.field if active else (theme.background if hot else None),
            border_side='left',
            active_accent=theme.accent if active else None,
        )


def _draw_search_bar(
    painter: Painter,
    widgets: TerminalWidgets,
    ide: IdeService,
    *,
    active_field: str | None,
    buffer: str,
    cursor: int,
    mouse_pos: tuple[int, int] | None,
) -> None:
    bar = widgets['search_bar']
    if bar is None:
        return
    theme = painter.theme
    search = ide.terminal.workspace.search
    pygame.draw.rect(painter.surface, theme.surface, bar)
    pygame.draw.line(painter.surface, theme.border, (bar.left, bar.top), (bar.right, bar.top), 1)

    input_rect = widgets['search_input']
    if input_rect is not None:
        focused = active_field == 'terminal_search'
        text = buffer if focused else search.query
        painter.field(
            input_rect,
            text,
            active=focused,
            placeholder='Find in terminal...',
            cursor=cursor if focused else None,
        )

        count_left = input_rect.right + painter.scaled_pixels(8)
        count_right = (
            widgets['search_case'].left - painter.scaled_pixels(6)
            if widgets['search_case'] is not None
            else bar.right - painter.scaled_pixels(8)
        )
        if count_right > count_left + painter.scaled_pixels(30):
            if search.matches:
                count_text = f'{search.current_index + 1}/{len(search.matches)}'
                count_color = theme.text
            elif search.query:
                count_text = 'No matches'
                count_color = theme.warning
            else:
                count_text = ''
                count_color = theme.muted
            if count_text:
                painter.clipped(
                    count_text,
                    pygame.Rect(count_left, bar.top, count_right - count_left, bar.height),
                    count_color,
                    small=True,
                    pad=0,
                )

    if widgets['search_case'] is not None:
        rect = widgets['search_case']
        painter.box(
            rect,
            border=theme.accent if search.case_sensitive else theme.border,
            fill=theme.selected_row if search.case_sensitive else theme.box,
            radius=painter.scaled_pixels(4),
        )
        painter.centered(
            'Aa', rect, theme.accent if search.case_sensitive else theme.muted, small=True
        )

    for key, icon_name in (
        ('search_prev', 'ui/chevron_up'),
        ('search_next', 'ui/chevron_down'),
        ('search_close', 'ui/close'),
    ):
        btn = widgets[key]
        if btn is None:
            continue
        hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
        painter.box(
            btn,
            border=theme.accent if hot else theme.border,
            fill=theme.selected_row if hot else theme.box,
            radius=0,
        )
        painter.icon(
            icon_name,
            btn.center,
            size=painter.scaled_pixels(12),
            color=theme.icon_active if hot else theme.icon_muted,
        )


def _draw_profile_menu(
    painter: Painter, widgets: TerminalWidgets, *, mouse_pos: tuple[int, int] | None
) -> None:
    menu = widgets['profile_menu']
    if menu is None:
        return
    theme = painter.theme
    painter.box(menu, border=theme.accent, fill=theme.overlay, radius=painter.scaled_pixels(6))
    for _profile_id, title, row_rect in widgets['profile_rows']:
        hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
        if hovered:
            pygame.draw.rect(
                painter.surface,
                theme.selected_row,
                row_rect,
                border_radius=painter.scaled_pixels(4),
            )
        painter.clipped(title, row_rect, theme.text, small=True, pad=painter.scaled_pixels(8))


def _draw_body(
    painter: Painter,
    widgets: TerminalWidgets,
    ide: IdeService,
    body: pygame.Rect,
    *,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    terminal_svc = ide.terminal
    bg_color = theme.background
    pygame.draw.rect(painter.surface, bg_color, body)
    pygame.draw.line(
        painter.surface, theme.border, (body.left, body.top - 1), (body.right, body.top - 1), 1
    )

    active_tab = terminal_svc.active_tab
    if active_tab is None or not widgets['panes']:
        toggle_key = ide.chord_hint('terminal')
        empty_hint = (
            f'Press + or {toggle_key} to launch a terminal session.'
            if toggle_key
            else 'Press + to launch a terminal session.'
        )
        painter.centered(empty_hint, body, theme.muted, small=True)
        return

    pane_by_id = {pane.pane_id: pane for pane in active_tab.panes}
    pane_count = len(active_tab.panes)
    for pane_geom in widgets['panes']:
        pane = pane_by_id.get(pane_geom['pane_id'])
        if pane is None:
            continue
        is_active_pane = pane.pane_id == active_tab.active_pane_id
        _draw_pane(
            painter,
            pane,
            pane_geom,
            ide,
            is_active_pane=is_active_pane,
            show_pane_border=(pane_count > 1),
            mouse_pos=mouse_pos,
        )

    for _div_index, div_rect in widgets['dividers']:
        hot = mouse_pos is not None and div_rect.collidepoint(mouse_pos)
        line_x = div_rect.centerx
        pygame.draw.line(
            painter.surface,
            theme.accent if hot else theme.border_strong,
            (line_x, div_rect.top),
            (line_x, div_rect.bottom),
            2 if hot else 1,
        )

    bell_intensity = max(
        (pane.bell_pulse.intensity for pane in active_tab.panes if pane.bell_pulse.active),
        default=0.0,
    )
    if bell_intensity > 0.0 and body.width > 0 and body.height > 0:
        accent_rgb = theme.accent
        flash_surface = painter.acquire_scratch_surface(
            'terminal_bell_flash', body.width, body.height
        )
        wash_alpha = max(1, min(255, round(52 * bell_intensity)))
        flash_surface.fill((accent_rgb[0], accent_rgb[1], accent_rgb[2], wash_alpha))
        border_alpha = max(1, min(255, round(150 * bell_intensity)))
        pygame.draw.rect(
            flash_surface,
            (accent_rgb[0], accent_rgb[1], accent_rgb[2], border_alpha),
            pygame.Rect(0, 0, body.width, body.height),
            width=max(1, painter.scaled_pixels(2)),
        )
        painter.surface.blit(flash_surface, body.topleft)


def _render_row_surface(
    painter: Painter,
    row: TerminalRow,
    *,
    width: int,
    cell_width: int,
    cell_height: int,
    bg_color: tuple[int, int, int],
    fg_color: tuple[int, int, int],
) -> pygame.Surface:
    cache_key = (
        row.row_id,
        row.revision,
        width,
        cell_width,
        cell_height,
        painter.theme.mode,
        id(painter.code_font),
    )
    cached = _ROW_SURFACE_CACHE.get(cache_key)
    if cached is not None:
        _ROW_SURFACE_CACHE.move_to_end(cache_key)
        return cached

    row_surface = pygame.Surface((max(1, width), max(1, cell_height)))
    row_surface.fill(bg_color)

    cells = row.cells
    total_cols = len(cells)
    col = 0
    font_y = max(0, (cell_height - painter.code_font.get_height()) // 2)

    while col < total_cols:
        cell = cells[col]
        if cell.width == 0:
            col += 1
            continue
        style = cell.style
        run_start = col
        chars: list[str] = []
        run_cells = 0
        while col < total_cols:
            current = cells[col]
            if current.width == 0:
                col += 1
                continue
            if current.style != style:
                break
            chars.append(current.character)
            run_cells += current.width
            col += 1

        text = ''.join(chars)
        raw_fg = _resolve_color(
            painter, style.foreground, default_rgb=fg_color, bright_boost=style.bold
        )
        raw_bg = _resolve_color(painter, style.background, default_rgb=bg_color)
        if style.inverse:
            raw_fg, raw_bg = raw_bg, raw_fg
        if style.dim:
            raw_fg = _blend_color(raw_fg, raw_bg, 0.42)

        run_x = run_start * cell_width
        run_w = run_cells * cell_width

        if raw_bg != bg_color:
            pygame.draw.rect(row_surface, raw_bg, pygame.Rect(run_x, 0, run_w, cell_height))

        if not style.hidden and text.strip():
            glyph = painter.glyphs(painter.code_font, text, raw_fg)
            row_surface.blit(glyph, (run_x, font_y))

        if style.underline or style.hyperlink:
            underline_y = max(1, cell_height - 2)
            pygame.draw.line(
                row_surface, raw_fg, (run_x, underline_y), (run_x + run_w - 1, underline_y), 1
            )
        if style.strikethrough:
            strike_y = cell_height // 2
            pygame.draw.line(
                row_surface, raw_fg, (run_x, strike_y), (run_x + run_w - 1, strike_y), 1
            )

    if len(_ROW_SURFACE_CACHE) >= _ROW_CACHE_LIMIT:
        _ROW_SURFACE_CACHE.popitem(last=False)
    _ROW_SURFACE_CACHE[cache_key] = row_surface
    return row_surface


def _draw_pane(
    painter: Painter,
    pane: TerminalPane,
    geom: TerminalPaneGeometry,
    ide: IdeService,
    *,
    is_active_pane: bool,
    show_pane_border: bool,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    pane_rect = geom['rect']
    text_rect = geom['text_rect']
    cell_width = geom['cell_width']
    cell_height = geom['cell_height']
    bg_color = theme.background
    fg_color = theme.text

    first_absolute, visible_rows = pane.screen.visible_rows(pane.scroll_offset)
    old_clip = painter.surface.get_clip()
    painter.surface.set_clip(pane_rect)

    search = ide.terminal.workspace.search
    matches_by_line: dict[int, list[tuple[int, int, bool]]] = {}
    if is_active_pane and search.open and search.matches:
        current = search.current_match
        for match in search.matches:
            if first_absolute <= match.absolute_line < first_absolute + len(visible_rows):
                matches_by_line.setdefault(match.absolute_line, []).append(
                    (match.start_column, match.end_column, match == current)
                )

    selection = pane.selection
    hovered_link = ide.terminal.drawer.hovered_link

    for row_slot, row in enumerate(visible_rows):
        abs_line = first_absolute + row_slot
        row_y = text_rect.top + row_slot * cell_height
        if row_y >= pane_rect.bottom:
            break
        if not row.is_blank_default:
            row_surface = _render_row_surface(
                painter,
                row,
                width=text_rect.width,
                cell_width=cell_width,
                cell_height=cell_height,
                bg_color=bg_color,
                fg_color=fg_color,
            )
            painter.surface.blit(row_surface, (text_rect.left, row_y))

        line_matches = matches_by_line.get(abs_line)
        if line_matches:
            for start_col, end_col, is_current in line_matches:
                hl_rect = pygame.Rect(
                    text_rect.left + start_col * cell_width,
                    row_y,
                    max(cell_width, (end_col - start_col) * cell_width),
                    cell_height,
                )
                hl_surface = painter.acquire_scratch_surface(
                    'terminal_overlay', hl_rect.width, hl_rect.height
                )
                tint = theme.warning if is_current else theme.accent
                hl_surface.fill((tint[0], tint[1], tint[2], 120 if is_current else 68))
                painter.surface.blit(hl_surface, hl_rect.topleft)

        if selection is not None and not selection.is_empty:
            span = selection.line_column_span(abs_line, pane.screen.columns)
            if span is not None:
                sel_start, sel_end = span
                sel_w = max(cell_width, (sel_end - sel_start) * cell_width)
                sel_rect = pygame.Rect(
                    text_rect.left + sel_start * cell_width, row_y, sel_w, cell_height
                )
                sel_surf = painter.acquire_scratch_surface(
                    'terminal_overlay', sel_rect.width, sel_rect.height
                )
                sel_rgb = theme.text_selection
                sel_surf.fill((sel_rgb[0], sel_rgb[1], sel_rgb[2], 130))
                painter.surface.blit(sel_surf, sel_rect.topleft)

        if (
            hovered_link is not None
            and hovered_link.pane_id == pane.pane_id
            and hovered_link.absolute_line == abs_line
        ):
            link = hovered_link.link
            lx0 = text_rect.left + link.start_column * cell_width
            lx1 = text_rect.left + link.end_column * cell_width
            pygame.draw.line(
                painter.surface,
                theme.accent,
                (lx0, row_y + cell_height - 2),
                (lx1, row_y + cell_height - 2),
                2,
            )

    if pane.scroll_offset == 0 and pane.screen.modes.cursor_visible and not pane.exited:
        cursor_x = text_rect.left + pane.screen.cursor_column * cell_width
        cursor_y = text_rect.top + pane.screen.cursor_row * cell_height
        cursor_rect = pygame.Rect(cursor_x, cursor_y, cell_width, cell_height)
        is_focused_cursor = (
            is_active_pane
            and ide.terminal.is_focused
            and painter.active_field_name is None
            and not ide.palette.palette.open
        )
        cursor_style = pane.screen.modes.cursor_style
        if not is_focused_cursor:
            pygame.draw.rect(painter.surface, theme.cursor, cursor_rect, width=1)
        else:
            caret_w = (
                max(2, painter.scaled_pixels(2)) if cursor_style == CursorStyle.BAR else cell_width
            )
            painter.draw_tracked_laser_caret(
                context_key=f'terminal:{pane.pane_id}',
                target_x=float(cursor_x),
                target_y=float(cursor_y),
                caret_w=caret_w,
                caret_h=cell_height,
                clip_bounds=pane_rect,
                style=cursor_style.value,
                visible_override=pane.cursor_blink_visible,
            )

    if show_pane_border and is_active_pane:
        accent = theme.accent if ide.terminal.is_focused else theme.border_strong
        pygame.draw.rect(
            painter.surface, accent, pygame.Rect(pane_rect.left, pane_rect.top, pane_rect.width, 2)
        )

    close_btn = geom['close_button']
    if close_btn is not None:
        hot = mouse_pos is not None and close_btn.collidepoint(mouse_pos)
        if hot or is_active_pane:
            painter.box(
                close_btn,
                border=theme.accent if hot else theme.border,
                fill=theme.surface,
                radius=painter.scaled_pixels(3),
            )
            painter.icon(
                'ui/close',
                close_btn.center,
                size=max(8, close_btn.width - 6),
                color=theme.text if hot else theme.muted,
            )

    restart_btn = geom['restart_button']
    if restart_btn is not None:
        painter.button(restart_btn, 'Restart', theme.warning, primary=True)

    scrollbar = geom['scrollbar']
    scrollback_len = pane.screen.scrollback_count
    if scrollbar is not None and scrollback_len > 0:
        pygame.draw.rect(
            painter.surface, theme.surface, scrollbar, border_radius=scrollbar.width // 2
        )
        total = scrollback_len + pane.screen.rows
        thumb_h = max(
            painter.scaled_pixels(16), round(scrollbar.height * (pane.screen.rows / float(total)))
        )
        ratio = 1.0 - (pane.scroll_offset / float(max(1, scrollback_len)))
        thumb_y = scrollbar.top + round((scrollbar.height - thumb_h) * ratio)
        thumb_rect = pygame.Rect(scrollbar.left, thumb_y, scrollbar.width, thumb_h)
        target_name = f'terminal:{pane.pane_id}'
        bar_hot = painter.active_scrollbar == target_name or (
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
            target_name,
            scrollbar,
            thumb_rect,
            max_scroll=float(scrollback_len),
            current_scroll=float(scrollback_len - pane.scroll_offset),
            orientation='vertical',
        )

    painter.surface.set_clip(old_clip)
