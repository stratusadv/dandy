import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.diagnostics.models import (
    DEBUG_TAB_CONSOLE,
    DEBUG_TAB_FLIGHT,
    DEBUG_TAB_LOGS,
    DEBUG_TAB_OVERVIEW,
    DEBUG_TAB_PROCESSES,
    DEBUG_TAB_STATE,
    DEBUG_TABS,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    DebugInspectorWidgets,
    clamp_to_window,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    MODAL_CLOSE_SIZE_PX,
    MODAL_HEADER_HEIGHT_PX,
    MODAL_PADDING_PX,
)


def _context_actions_for_tab(tab_id: str) -> list[tuple[str, str]]:
    if tab_id == DEBUG_TAB_LOGS:
        return [('clear_logs', 'Clear')]
    if tab_id == DEBUG_TAB_CONSOLE:
        return [('clear_console', 'Clear')]
    if tab_id == DEBUG_TAB_PROCESSES:
        return [('capture_stacks', 'Capture Stacks')]
    if tab_id == DEBUG_TAB_FLIGHT:
        return [('save_flight', 'Save Flight')]
    if tab_id == DEBUG_TAB_STATE:
        return [('clear_caches', 'Clear Caches'), ('git_refresh', 'Git Refresh')]
    return []


def debug_inspector_widgets(
    size: tuple[int, int], ide: IdeService, metrics: Metrics
) -> DebugInspectorWidgets:
    state = ide.workspace.debug_inspector
    width, height = size
    outer_margin = metrics.top_bar_height + metrics.padding
    modal_w = max(480, width - 2 * outer_margin)
    modal_h = max(340, height - 2 * outer_margin)
    rect = pygame.Rect(0, 0, modal_w, modal_h)
    rect.center = (width // 2, height // 2)
    rect = clamp_to_window(rect, size, metrics.padding)

    pad = metrics.scaled_pixels(MODAL_PADDING_PX)
    header_h = metrics.scaled_pixels(MODAL_HEADER_HEIGHT_PX)
    close_size = metrics.scaled_pixels(MODAL_CLOSE_SIZE_PX)
    close_button = pygame.Rect(
        rect.right - pad - close_size,
        rect.top + (header_h - close_size) // 2,
        close_size,
        close_size,
    )
    btn_h = max(20, close_button.height)
    btn_y = close_button.top
    gap = metrics.scaled_pixels(6)

    export_w = metrics.scaled_pixels(64)
    export_button = pygame.Rect(close_button.left - gap - export_w, btn_y, export_w, btn_h)
    copy_report_w = metrics.scaled_pixels(86)
    copy_report_button = pygame.Rect(
        export_button.left - gap - copy_report_w, btn_y, copy_report_w, btn_h
    )
    refresh_w = metrics.scaled_pixels(64)
    refresh_button = pygame.Rect(copy_report_button.left - gap - refresh_w, btn_y, refresh_w, btn_h)
    pause_w = metrics.scaled_pixels(62)
    pause_button = pygame.Rect(refresh_button.left - gap - pause_w, btn_y, pause_w, btn_h)

    inner_x = rect.left + pad
    inner_w = max(160, rect.width - 2 * pad)
    cursor_y = rect.top + header_h + metrics.scaled_pixels(8)

    tab_h = metrics.scaled_pixels(26)
    tab_gap = metrics.scaled_pixels(5)
    toggle_label_w = metrics.scaled_pixels(96)
    toggle_gap = metrics.scaled_pixels(8)
    toggle_switch_w = metrics.scaled_pixels(38)
    debug_logging_w = toggle_label_w + toggle_gap + toggle_switch_w
    debug_logging_button = pygame.Rect(
        rect.right - pad - debug_logging_w, cursor_y, debug_logging_w, tab_h
    )

    tab_x = inner_x
    tab_limit = debug_logging_button.left - metrics.scaled_pixels(10)
    tabs: list[tuple[str, str, pygame.Rect]] = []
    for index, (tab_id, label) in enumerate(DEBUG_TABS, start=1):
        tab_label = f'{index} {label}'
        tab_w = metrics.scaled_pixels(max(66, len(tab_label) * 7 + 14))
        if tab_x + tab_w > tab_limit and tabs:
            break
        tabs.append((tab_id, tab_label, pygame.Rect(tab_x, cursor_y, tab_w, tab_h)))
        tab_x += tab_w + tab_gap
    cursor_y += tab_h + metrics.scaled_pixels(8)

    kpi_cards: list[pygame.Rect] = []
    active_tab = state.active_tab if state is not None else DEBUG_TAB_OVERVIEW
    if active_tab == DEBUG_TAB_OVERVIEW and rect.height >= metrics.scaled_pixels(420):
        kpi_h = metrics.scaled_pixels(48)
        kpi_gap = metrics.scaled_pixels(8)
        card_w = max(60, (inner_w - 3 * kpi_gap) // 4)
        for card_index in range(4):
            cx = inner_x + card_index * (card_w + kpi_gap)
            cw = (rect.right - pad - cx) if card_index == 3 else card_w
            kpi_cards.append(pygame.Rect(cx, cursor_y, cw, kpi_h))
        cursor_y += kpi_h + metrics.scaled_pixels(8)

    toolbar_h = metrics.scaled_pixels(26)
    search_w = min(metrics.scaled_pixels(220), max(metrics.scaled_pixels(110), inner_w // 4))
    search_rect = pygame.Rect(rect.right - pad - search_w, cursor_y, search_w, toolbar_h)

    action_specs = _context_actions_for_tab(active_tab)
    action_buttons: list[tuple[str, str, pygame.Rect]] = []
    action_right = search_rect.left - gap
    for action_id, label in reversed(action_specs):
        act_w = metrics.scaled_pixels(max(54, len(label) * 7 + 16))
        if action_right - act_w < inner_x + metrics.scaled_pixels(60):
            break
        act_rect = pygame.Rect(action_right - act_w, cursor_y, act_w, toolbar_h)
        action_buttons.append((action_id, label, act_rect))
        action_right = act_rect.left - gap
    action_buttons.reverse()

    filter_chips: list[tuple[str, str, pygame.Rect]] = []
    if state is not None:
        chip_x = inner_x
        chip_h = metrics.scaled_pixels(22)
        chip_y = cursor_y + (toolbar_h - chip_h) // 2
        chip_gap = metrics.scaled_pixels(4)
        for filter_key, label in state.filter_choices():
            chip_w = metrics.scaled_pixels(max(38, len(label) * 7 + 14))
            if chip_x + chip_w > action_right:
                break
            filter_chips.append((filter_key, label, pygame.Rect(chip_x, chip_y, chip_w, chip_h)))
            chip_x += chip_w + chip_gap
    cursor_y += toolbar_h + metrics.scaled_pixels(8)

    footer_h = metrics.scaled_pixels(24)
    footer_rect = pygame.Rect(
        inner_x, rect.bottom - footer_h - metrics.scaled_pixels(4), inner_w, footer_h
    )
    body_top = cursor_y
    body_bottom = footer_rect.top - metrics.scaled_pixels(6)
    total_body_h = max(120, body_bottom - body_top)

    split_gap = metrics.scaled_pixels(8)
    list_h = max(68, int((total_body_h - split_gap) * 0.54))
    detail_h = max(60, total_body_h - split_gap - list_h)
    list_rect = pygame.Rect(inner_x, body_top, inner_w, list_h)
    detail_rect = pygame.Rect(inner_x, list_rect.bottom + split_gap, inner_w, detail_h)

    detail_header_h = metrics.scaled_pixels(24)
    detail_copy_w = metrics.scaled_pixels(62)
    detail_copy_h = metrics.scaled_pixels(18)
    detail_copy_button = pygame.Rect(
        detail_rect.right - metrics.scaled_pixels(8) - detail_copy_w,
        detail_rect.top + (detail_header_h - detail_copy_h) // 2,
        detail_copy_w,
        detail_copy_h,
    )

    row_h = metrics.scaled_pixels(28)
    row_gap = metrics.scaled_pixels(2)
    row_step = row_h + row_gap
    list_pad = metrics.scaled_pixels(6)
    inner_list = list_rect.inflate(-2 * list_pad, -2 * list_pad)
    rows_data = state.filtered_rows() if state is not None else []
    total_rows = len(rows_data)
    content_h = max(0, total_rows * row_step - row_gap)
    max_list_scroll = max(0.0, float(content_h - max(1, inner_list.height)))
    scroll_y = max(0.0, min(state.list_scroll, max_list_scroll)) if state is not None else 0.0
    needs_bar = max_list_scroll > 0.0
    row_w = max(40, inner_list.width - (metrics.scaled_pixels(10) if needs_bar else 0))

    visible_rows: list[tuple[int, pygame.Rect]] = []
    if total_rows > 0 and inner_list.height > 0:
        first_index = max(0, int(scroll_y // max(1, row_step)))
        y_offset = inner_list.top - int(scroll_y - first_index * row_step)
        for index in range(first_index, total_rows):
            row_rect = pygame.Rect(inner_list.left, y_offset, row_w, row_h)
            if row_rect.top >= inner_list.bottom:
                break
            if row_rect.bottom > inner_list.top:
                visible_rows.append((index, row_rect))
            y_offset += row_step

    return {
        'rect': rect,
        'close': close_button,
        'debug_logging_button': debug_logging_button,
        'pause_button': pause_button,
        'refresh_button': refresh_button,
        'copy_report_button': copy_report_button,
        'export_button': export_button,
        'tabs': tabs,
        'kpi_cards': kpi_cards,
        'filter_chips': filter_chips,
        'action_buttons': action_buttons,
        'search': search_rect,
        'list_rect': list_rect,
        'list_rows': visible_rows,
        'detail_rect': detail_rect,
        'detail_header_height': detail_header_h,
        'detail_copy_button': detail_copy_button,
        'footer_rect': footer_rect,
    }
