import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.console import CONSOLE_FILTERS
from dandy_ide.infrastructure.workspace_renderer.geometry import AgentConsoleWidgets
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics

FILTER_BUTTON_WIDTHS: dict[str, int] = {
    'all': 38,
    'tools': 52,
    'narration': 78,
    'deviations': 84,
    'system': 62,
}


def widgets(console_rect: pygame.Rect, ide: IdeService, metrics: Metrics) -> AgentConsoleWidgets:
    console = ide.console.console
    expanded = console.is_visible_expanded()
    header_height = min(
        console_rect.height,
        metrics.console_header_height if expanded else metrics.console_collapsed_height,
    )
    header_rect = pygame.Rect(
        console_rect.left, console_rect.top, console_rect.width, max(0, header_height)
    )

    button_height = min(metrics.scaled_pixels(22), max(14, header_rect.height - 6))
    button_y = header_rect.centery - button_height // 2
    button_gap = metrics.scaled_pixels(6)
    right_cursor = header_rect.right - metrics.padding

    clear_rect: pygame.Rect | None = None
    copy_rect: pygame.Rect | None = None
    follow_rect: pygame.Rect | None = None
    halt_rect: pygame.Rect | None = None
    resume_rect: pygame.Rect | None = None
    filter_buttons: list[tuple[str, pygame.Rect]] = []
    splitter_rect: pygame.Rect | None = None
    body_rect: pygame.Rect | None = None
    entry_rows: list[tuple[int, pygame.Rect]] = []
    scrollbar_rect: pygame.Rect | None = None
    visible_rows = 0

    if expanded:
        clear_width = metrics.scaled_pixels(54)
        clear_rect = pygame.Rect(right_cursor - clear_width, button_y, clear_width, button_height)
        right_cursor = clear_rect.left - button_gap

        copy_width = button_height
        copy_rect = pygame.Rect(right_cursor - copy_width, button_y, copy_width, button_height)
        right_cursor = copy_rect.left - button_gap

        follow_width = metrics.scaled_pixels(66)
        follow_rect = pygame.Rect(
            right_cursor - follow_width, button_y, follow_width, button_height
        )
        right_cursor = follow_rect.left - button_gap

    if ide.planning.is_agent_running:
        halt_width = metrics.scaled_pixels(56)
        halt_rect = pygame.Rect(right_cursor - halt_width, button_y, halt_width, button_height)
        right_cursor = halt_rect.left - button_gap
    elif ide.planning.resumable_plan_id is not None:
        resume_width = metrics.scaled_pixels(68)
        resume_rect = pygame.Rect(
            right_cursor - resume_width, button_y, resume_width, button_height
        )
        right_cursor = resume_rect.left - button_gap

    if expanded:
        splitter_height = metrics.console_splitter_hit_height
        splitter_rect = pygame.Rect(
            console_rect.left,
            max(0, console_rect.top - splitter_height // 2),
            console_rect.width,
            splitter_height,
        )

        min_filters_left = header_rect.left + metrics.scaled_pixels(160)
        pill_gap = metrics.scaled_pixels(4)
        total_filters_width = sum(
            metrics.scaled_pixels(FILTER_BUTTON_WIDTHS[name]) for name in CONSOLE_FILTERS
        ) + pill_gap * (len(CONSOLE_FILTERS) - 1)
        filters_left = right_cursor - metrics.scaled_pixels(8) - total_filters_width
        if filters_left >= min_filters_left:
            cursor_x = filters_left
            for filter_name in CONSOLE_FILTERS:
                pill_width = metrics.scaled_pixels(FILTER_BUTTON_WIDTHS[filter_name])
                filter_buttons.append(
                    (filter_name, pygame.Rect(cursor_x, button_y, pill_width, button_height))
                )
                cursor_x += pill_width + pill_gap

        body_top = header_rect.bottom + 1
        body_height = max(0, console_rect.bottom - body_top)
        body_rect = pygame.Rect(console_rect.left, body_top, console_rect.width, body_height)

        pad_y = metrics.scaled_pixels(6)
        inner_height = max(0, body_rect.height - 2 * pad_y)
        row_height = max(
            16, metrics.console_row_height, metrics.scaled_pixels(ide.settings.code_font_size + 9)
        )
        visible_rows = max(1, inner_height // row_height) if inner_height > 0 else 0

        filtered = console.filtered_entries()
        if visible_rows > 0 and filtered:
            scroll_offset = console.effective_scroll(visible_rows)
            first_index = int(scroll_offset)
            scrollbar_lane = metrics.scaled_pixels(12)
            row_width = max(0, body_rect.width - scrollbar_lane)
            for slot in range(visible_rows):
                entry_index = first_index + slot
                if entry_index >= len(filtered):
                    break
                row_y = body_rect.top + pad_y + slot * row_height
                if row_y + row_height > body_rect.bottom:
                    break
                entry_rows.append(
                    (entry_index, pygame.Rect(body_rect.left, row_y, row_width, row_height))
                )

            if len(filtered) > visible_rows and body_rect.height > 2 * pad_y:
                scrollbar_width = metrics.scaled_pixels(5)
                scrollbar_rect = pygame.Rect(
                    body_rect.right - metrics.scaled_pixels(8),
                    body_rect.top + pad_y,
                    scrollbar_width,
                    max(12, body_rect.height - 2 * pad_y),
                )

    return {
        'rect': console_rect,
        'expanded': expanded,
        'header': header_rect,
        'splitter': splitter_rect,
        'body': body_rect,
        'halt': halt_rect,
        'resume': resume_rect,
        'copy': copy_rect,
        'clear': clear_rect,
        'follow': follow_rect,
        'filter_buttons': filter_buttons,
        'entry_rows': entry_rows,
        'scrollbar': scrollbar_rect,
        'visible_rows': visible_rows,
    }
