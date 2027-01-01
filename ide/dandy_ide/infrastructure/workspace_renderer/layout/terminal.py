from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.terminal.session import MAX_SPLIT_PANES

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.infrastructure.workspace_renderer.geometry import (
        TerminalPaneGeometry,
        TerminalWidgets,
    )
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_SPLIT_DIVIDER_HIT_WIDTH = 8


def _cell_dimensions(ide: IdeService, metrics: Metrics, painter: Painter | None) -> tuple[int, int]:
    if painter is not None:
        cell_width = max(5, painter.code_font.size('M')[0])
        cell_height = max(12, painter.code_font.get_height() + painter.scaled_pixels(2))
        return cell_width, cell_height
    font_px = max(8, metrics.scaled_pixels(ide.settings.code_font_size))
    cell_width = max(6, round(font_px * 0.56))
    cell_height = max(14, font_px + metrics.scaled_pixels(4))
    return cell_width, cell_height


def widgets(
    terminal_rect: pygame.Rect, ide: IdeService, metrics: Metrics, *, painter: Painter | None = None
) -> TerminalWidgets:
    terminal_svc = ide.terminal
    drawer = terminal_svc.drawer
    expanded = drawer.is_visible_expanded()
    header_height = min(
        terminal_rect.height,
        metrics.console_header_height if expanded else metrics.console_collapsed_height,
    )
    header_rect = pygame.Rect(
        terminal_rect.left, terminal_rect.top, terminal_rect.width, max(0, header_height)
    )

    button_height = min(metrics.scaled_pixels(22), max(14, header_rect.height - 6))
    button_y = header_rect.centery - button_height // 2
    button_gap = metrics.scaled_pixels(6)
    cell_size = max(16, header_rect.height)
    right_cursor = header_rect.right

    splitter_rect: pygame.Rect | None = None
    body_rect: pygame.Rect | None = None
    tabs: list[tuple[str, str, pygame.Rect, pygame.Rect]] = []
    collapsed_tabs: list[tuple[str, str, pygame.Rect]] = []
    new_tab_rect: pygame.Rect | None = None
    profile_button: pygame.Rect | None = None
    profile_menu: pygame.Rect | None = None
    profile_rows: list[tuple[str, str, pygame.Rect]] = []
    split_button: pygame.Rect | None = None
    search_button: pygame.Rect | None = None
    halt_rect: pygame.Rect | None = None
    resume_rect: pygame.Rect | None = None
    search_bar: pygame.Rect | None = None
    search_input: pygame.Rect | None = None
    search_case: pygame.Rect | None = None
    search_prev: pygame.Rect | None = None
    search_next: pygame.Rect | None = None
    search_close: pygame.Rect | None = None
    panes_geometry: list[TerminalPaneGeometry] = []
    dividers: list[tuple[int, pygame.Rect]] = []

    if expanded:
        search_button = pygame.Rect(
            right_cursor - cell_size, header_rect.top, cell_size, header_rect.height
        )
        right_cursor = search_button.left

        active_tab = terminal_svc.active_tab
        can_split = active_tab is None or len(active_tab.panes) < MAX_SPLIT_PANES
        if can_split:
            split_button = pygame.Rect(
                right_cursor - cell_size, header_rect.top, cell_size, header_rect.height
            )
            right_cursor = split_button.left

    action_right = (
        right_cursor - metrics.padding if expanded else header_rect.right - metrics.padding
    )
    if ide.planning.is_agent_running:
        halt_w = metrics.scaled_pixels(54)
        halt_rect = pygame.Rect(action_right - halt_w, button_y, halt_w, button_height)
        right_cursor = halt_rect.left - button_gap
    elif ide.planning.resumable_plan_id is not None:
        resume_w = metrics.scaled_pixels(66)
        resume_rect = pygame.Rect(action_right - resume_w, button_y, resume_w, button_height)
        right_cursor = resume_rect.left - button_gap

    if expanded:
        splitter_height = metrics.console_splitter_hit_height
        splitter_rect = pygame.Rect(
            terminal_rect.left,
            max(0, terminal_rect.top - splitter_height // 2),
            terminal_rect.width,
            splitter_height,
        )

        tab_x = header_rect.left
        controls_reserve = cell_size * 2 + metrics.scaled_pixels(8)
        tabs_right_limit = max(tab_x, right_cursor - controls_reserve)
        close_btn_size = metrics.scaled_pixels(16)

        for tab in terminal_svc.tabs:
            label = tab.title[:22]
            desired_w = metrics.scaled_pixels(max(92, min(192, len(label) * 7 + 52)))
            if tab_x + desired_w > tabs_right_limit:
                remaining = tabs_right_limit - tab_x
                if remaining < metrics.scaled_pixels(58):
                    break
                desired_w = remaining
            tab_rect = pygame.Rect(tab_x, header_rect.top, desired_w, header_rect.height)
            close_rect = pygame.Rect(
                tab_rect.right - close_btn_size - metrics.scaled_pixels(6),
                tab_rect.centery - close_btn_size // 2,
                close_btn_size,
                close_btn_size,
            )
            tabs.append((tab.tab_id, tab.title, tab_rect, close_rect))
            tab_x = tab_rect.right

        if tab_x + cell_size <= right_cursor:
            new_tab_rect = pygame.Rect(tab_x, header_rect.top, cell_size, header_rect.height)
            tab_x = new_tab_rect.right

        if tab_x + cell_size <= right_cursor:
            profile_button = pygame.Rect(tab_x, header_rect.top, cell_size, header_rect.height)

        if drawer.profile_menu_open and profile_button is not None:
            profiles = terminal_svc.available_profiles()
            if profiles:
                menu_w = metrics.scaled_pixels(168)
                row_h = metrics.scaled_pixels(24)
                menu_pad = metrics.scaled_pixels(4)
                menu_h = len(profiles) * row_h + 2 * menu_pad
                menu_left = min(
                    max(metrics.padding, profile_button.left),
                    max(metrics.padding, terminal_rect.right - menu_w - metrics.padding),
                )
                menu_top = max(metrics.top_bar_height + 4, header_rect.top - menu_h - 4)
                profile_menu = pygame.Rect(menu_left, menu_top, menu_w, menu_h)
                for idx, profile in enumerate(profiles):
                    row_rect = pygame.Rect(
                        profile_menu.left + menu_pad,
                        profile_menu.top + menu_pad + idx * row_h,
                        menu_w - 2 * menu_pad,
                        row_h,
                    )
                    profile_rows.append((profile.identifier, profile.title, row_rect))

        body_top = header_rect.bottom + 1
        search_state = terminal_svc.workspace.search
        if search_state.open and terminal_rect.bottom - body_top > metrics.scaled_pixels(44):
            bar_h = metrics.scaled_pixels(28)
            search_bar = pygame.Rect(terminal_rect.left, body_top, terminal_rect.width, bar_h)
            s_pad = metrics.scaled_pixels(8)
            s_btn_h = metrics.scaled_pixels(20)
            s_btn_y = search_bar.centery - s_btn_h // 2
            s_right = search_bar.right - s_pad
            s_close_w = metrics.scaled_pixels(22)
            search_close = pygame.Rect(s_right - s_close_w, s_btn_y, s_close_w, s_btn_h)
            s_right = search_close.left - metrics.scaled_pixels(4)
            s_nav_w = metrics.scaled_pixels(24)
            search_next = pygame.Rect(s_right - s_nav_w, s_btn_y, s_nav_w, s_btn_h)
            s_right = search_next.left - metrics.scaled_pixels(3)
            search_prev = pygame.Rect(s_right - s_nav_w, s_btn_y, s_nav_w, s_btn_h)
            s_right = search_prev.left - metrics.scaled_pixels(4)
            s_case_w = metrics.scaled_pixels(30)
            search_case = pygame.Rect(s_right - s_case_w, s_btn_y, s_case_w, s_btn_h)
            s_right = search_case.left - metrics.scaled_pixels(8)
            input_w = min(
                metrics.scaled_pixels(320),
                max(metrics.scaled_pixels(120), s_right - search_bar.left - s_pad),
            )
            search_input = pygame.Rect(search_bar.left + s_pad, s_btn_y, input_w, s_btn_h)
            body_top = search_bar.bottom + 1

        body_height = max(0, terminal_rect.bottom - body_top)
        body_rect = pygame.Rect(terminal_rect.left, body_top, terminal_rect.width, body_height)

        active_tab = terminal_svc.active_tab
        if active_tab is not None and active_tab.panes and body_rect.height > 8:
            active_tab.normalize_split_ratios()
            cell_width, cell_height = _cell_dimensions(ide, metrics, painter)
            pad_x = metrics.scaled_pixels(8)
            pad_y = metrics.scaled_pixels(6)
            scrollbar_lane = metrics.scaled_pixels(10)
            pane_count = len(active_tab.panes)
            cursor_x = body_rect.left

            for index, pane in enumerate(active_tab.panes):
                if index == pane_count - 1:
                    pane_width = max(1, body_rect.right - cursor_x)
                else:
                    pane_width = max(24, round(body_rect.width * active_tab.split_ratios[index]))
                pane_rect = pygame.Rect(cursor_x, body_rect.top, pane_width, body_rect.height)
                text_w = max(cell_width * 2, pane_rect.width - 2 * pad_x - scrollbar_lane)
                text_h = max(cell_height * 2, pane_rect.height - 2 * pad_y)
                text_rect = pygame.Rect(
                    pane_rect.left + pad_x, pane_rect.top + pad_y, text_w, text_h
                )
                cols = max(2, text_rect.width // cell_width)
                rows = max(2, text_rect.height // cell_height)

                sb_rect: pygame.Rect | None = None
                if pane.screen.scrollback_count > 0 and pane_rect.height > 2 * pad_y + 16:
                    sb_w = max(4, metrics.scaled_pixels(5))
                    sb_rect = pygame.Rect(
                        pane_rect.right - sb_w - metrics.scaled_pixels(3),
                        pane_rect.top + pad_y,
                        sb_w,
                        max(12, pane_rect.height - 2 * pad_y),
                    )

                pane_close: pygame.Rect | None = None
                if pane_count > 1:
                    pc_size = metrics.scaled_pixels(16)
                    pane_close = pygame.Rect(
                        pane_rect.right - pc_size - metrics.scaled_pixels(12),
                        pane_rect.top + metrics.scaled_pixels(4),
                        pc_size,
                        pc_size,
                    )

                restart_btn: pygame.Rect | None = None
                if pane.exited:
                    rb_w = metrics.scaled_pixels(72)
                    rb_h = metrics.scaled_pixels(22)
                    restart_btn = pygame.Rect(
                        pane_rect.right - rb_w - metrics.scaled_pixels(14),
                        pane_rect.bottom - rb_h - metrics.scaled_pixels(8),
                        rb_w,
                        rb_h,
                    )

                panes_geometry.append(
                    {
                        'pane_id': pane.pane_id,
                        'rect': pane_rect,
                        'text_rect': text_rect,
                        'scrollbar': sb_rect,
                        'close_button': pane_close,
                        'restart_button': restart_btn,
                        'columns': cols,
                        'rows': rows,
                        'cell_width': cell_width,
                        'cell_height': cell_height,
                    }
                )

                if index < pane_count - 1:
                    div_x = pane_rect.right
                    hit_w = metrics.scaled_pixels(_SPLIT_DIVIDER_HIT_WIDTH)
                    dividers.append(
                        (
                            index,
                            pygame.Rect(div_x - hit_w // 2, body_rect.top, hit_w, body_rect.height),
                        )
                    )
                cursor_x += pane_width
    elif terminal_svc.tabs:
        title_text_w = (
            painter._measure_text(painter.small_font, 'Terminal')
            if painter is not None
            else metrics.scaled_pixels(56)
        )
        chip_x = (
            header_rect.left + metrics.scaled_pixels(12) + title_text_w + metrics.scaled_pixels(10)
        )
        chip_right_limit = right_cursor - metrics.scaled_pixels(8)
        active_workers = ide.planning.active_worker_count + ide.discover.active_worker_count
        if active_workers > 0:
            badge_text = f'{active_workers} agent active'
            badge_text_w = (
                painter._measure_text(painter.small_font, badge_text)
                if painter is not None
                else metrics.scaled_pixels(len(badge_text) * 7)
            )
            chip_right_limit -= badge_text_w + metrics.scaled_pixels(22)
        chip_h = min(metrics.scaled_pixels(20), max(14, header_rect.height - 6))
        chip_y = header_rect.centery - chip_h // 2
        chip_gap = metrics.scaled_pixels(6)
        dot_only_w = metrics.scaled_pixels(20)
        for index, tab in enumerate(terminal_svc.tabs):
            remaining_tabs = len(terminal_svc.tabs) - index - 1
            reserve_tail = remaining_tabs * (dot_only_w + chip_gap)
            max_for_chip = chip_right_limit - chip_x - reserve_tail
            if max_for_chip < dot_only_w:
                break
            short_title = tab.title[:18]
            text_w = (
                painter._measure_text(painter.small_font, short_title)
                if painter is not None
                else metrics.scaled_pixels(len(short_title) * 7)
            )
            full_w = text_w + metrics.scaled_pixels(34)
            if full_w <= max_for_chip:
                chip_w = full_w
            elif max_for_chip >= metrics.scaled_pixels(54):
                chip_w = max_for_chip
            else:
                chip_w = dot_only_w
            collapsed_tabs.append(
                (tab.tab_id, tab.title, pygame.Rect(chip_x, chip_y, chip_w, chip_h))
            )
            chip_x += chip_w + chip_gap

    return {
        'rect': terminal_rect,
        'expanded': expanded,
        'header': header_rect,
        'splitter': splitter_rect,
        'body': body_rect,
        'tabs': tabs,
        'collapsed_tabs': collapsed_tabs,
        'new_tab': new_tab_rect,
        'profile_button': profile_button,
        'profile_menu': profile_menu,
        'profile_rows': profile_rows,
        'split_button': split_button,
        'search_button': search_button,
        'halt': halt_rect,
        'resume': resume_rect,
        'search_bar': search_bar,
        'search_input': search_input,
        'search_case': search_case,
        'search_prev': search_prev,
        'search_next': search_next,
        'search_close': search_close,
        'panes': panes_geometry,
        'dividers': dividers,
    }
