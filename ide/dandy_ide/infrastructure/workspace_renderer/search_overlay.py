import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import hint_item, join_hints
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_ROW_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    RepoSearchWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def draw_repo_search(
    painter: Painter,
    widgets: RepoSearchWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    painter.dim_backdrop(150)
    theme = painter.theme
    state = ide.explorer.explorer.repo_search
    rect = widgets['rect']
    input_rect = widgets['input']
    case_btn = widgets['case_button']
    status_rect = widgets['status_bar']
    list_area = widgets['list_area']
    footer_rect = widgets['footer']

    painter.box(rect, border=theme.border_strong, fill=theme.overlay)

    icon_size = painter.scaled_pixels(ICON_ROW_PX)
    icon_center = (input_rect.left + painter.scaled_pixels(18), input_rect.centery)
    painter.icon('ui/search', icon_center, icon_size, theme.accent)

    field_left = input_rect.left + painter.scaled_pixels(34)
    field_right = case_btn.left - painter.scaled_pixels(8)
    field_rect = pygame.Rect(
        field_left,
        input_rect.top + painter.scaled_pixels(6),
        max(40, field_right - field_left),
        max(20, input_rect.height - painter.scaled_pixels(12)),
    )
    is_active = active_field == 'repo_search_query'
    query_value = buffer if is_active else state.query
    painter.field(
        field_rect,
        query_value,
        active=is_active,
        placeholder='Search text across project files...',
        cursor=cursor if is_active else None,
    )

    painter.button(
        case_btn,
        'Aa',
        theme.accent if state.case_sensitive else theme.muted,
        primary=state.case_sensitive,
        hovered=mouse_pos is not None and case_btn.collidepoint(mouse_pos),
    )

    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + 1, input_rect.bottom),
        (rect.right - 1, input_rect.bottom),
        1,
    )

    if not state.query:
        status_text = 'Type to search across project files'
    elif not state.matches:
        status_text = f'No matches for "{state.query}"'
    else:
        suffix = '+' if state.truncated else ''
        file_count = len({match.relative_path for match in state.matches})
        status_text = (
            f'{len(state.matches)}{suffix} match{"es" if len(state.matches) != 1 else ""}'
            f' across {file_count} file{"s" if file_count != 1 else ""}'
        )
    painter.clipped(status_text, status_rect, theme.muted, small=True, pad=12)

    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + 1, status_rect.bottom),
        (rect.right - 1, status_rect.bottom),
        1,
    )

    if not state.matches:
        empty_msg = (
            'Enter a search phrase (e.g. def render, TODO, theme)'
            if not state.query
            else 'Try a different term or toggle case sensitivity (Aa)'
        )
        painter.centered(empty_msg, list_area, theme.muted, small=True)
    else:
        search_rows = widgets['rows']
        hovered_row_idx = hovered_vertical_row_index(mouse_pos, [r for _idx, r in search_rows])
        for local_idx, (match_idx, row_rect) in enumerate(search_rows):
            if match_idx >= len(state.matches):
                continue
            match = state.matches[match_idx]
            is_selected = match_idx == state.selected_index
            is_hovered = local_idx == hovered_row_idx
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

            pad_x = painter.scaled_pixels(10)
            top_h = row_rect.height // 2
            loc_text = f'{match.relative_path}:{match.line_number}'
            loc_rect = pygame.Rect(
                row_rect.left + pad_x,
                row_rect.top + painter.scaled_pixels(2),
                max(20, row_rect.width - 2 * pad_x),
                top_h,
            )
            painter.clipped(
                loc_text,
                loc_rect,
                theme.accent if is_selected else theme.text,
                small=True,
                pad=0,
                font=painter.small_bold_font if is_selected else painter.small_font,
            )

            snippet_rect = pygame.Rect(
                row_rect.left + pad_x,
                row_rect.top + top_h,
                max(20, row_rect.width - 2 * pad_x),
                max(10, row_rect.height - top_h - painter.scaled_pixels(2)),
            )
            snippet_raw = match.line_text.strip()
            painter.clipped(
                snippet_raw,
                snippet_rect,
                theme.text if is_selected else theme.muted,
                small=True,
                pad=0,
                font=painter.hint_font,
            )

        total = widgets['total_count']
        capacity = widgets['visible_capacity']
        if total > capacity > 0:
            list_hot = mouse_pos is not None and list_area.collidepoint(mouse_pos)
            painter._draw_vertical_scrollbar(
                list_area,
                total,
                capacity,
                widgets['scroll_offset'],
                thumb_color=theme.accent if list_hot else None,
                scroll_target='repo_search',
            )

    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + 1, footer_rect.top),
        (rect.right - 1, footer_rect.top),
        1,
    )
    search_hint = join_hints(
        '↑↓ navigate',
        hint_item(ide.keymap.keymap, 'field_commit', 'open file'),
        hint_item(ide.keymap.keymap, 'field_toggle_case', 'case'),
        hint_item(ide.keymap.keymap, 'field_cancel', 'close'),
        separator='  ·  ',
    )
    painter.clipped(
        search_hint, footer_rect, painter.hint_color(), small=True, pad=12, font=painter.hint_font
    )
