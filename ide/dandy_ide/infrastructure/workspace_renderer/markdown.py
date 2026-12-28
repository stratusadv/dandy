import pygame

from dandy_ide.domain.discover.links import IdeLink
from dandy_ide.infrastructure.workspace_renderer.code_view import draw_code_block
from dandy_ide.infrastructure.workspace_renderer.diagram_renderer import draw_diagram_block
from dandy_ide.infrastructure.workspace_renderer.markdown_measure import (
    MeasuredBlock,
    MeasuredCode,
    MeasuredDiagram,
    MeasuredHeading,
    MeasuredLine,
    MeasuredList,
    MeasuredListItem,
    MeasuredMarkdown,
    MeasuredParagraph,
    MeasuredQuote,
    MeasuredRule,
    MeasuredRun,
    MeasuredTable,
    MeasuredTableCell,
    MeasuredTableRow,
    WrapCache,
    _blend_rgb,
    _font_for_kind,
    measure_markdown,
    measured_markdown_content_width,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

__all__ = [
    'MeasuredBlock',
    'MeasuredCode',
    'MeasuredDiagram',
    'MeasuredHeading',
    'MeasuredLine',
    'MeasuredList',
    'MeasuredListItem',
    'MeasuredMarkdown',
    'MeasuredParagraph',
    'MeasuredQuote',
    'MeasuredRule',
    'MeasuredRun',
    'MeasuredTable',
    'MeasuredTableCell',
    'MeasuredTableRow',
    'WrapCache',
    'draw_markdown',
    'measure_markdown',
    'measured_markdown_content_width',
]


def _is_light_rgb(color: tuple[int, int, int]) -> bool:
    return (0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]) > 140.0


def _code_pill_bg(
    theme_bg: tuple[int, int, int], theme_border: tuple[int, int, int]
) -> tuple[int, int, int]:
    return _blend_rgb(theme_bg, theme_border, 0.30)


def _draw_measured_line(
    painter: Painter,
    line: MeasuredLine,
    origin_x: int,
    origin_y: int,
    clip_rect: pygame.Rect,
    *,
    base_color: tuple[int, int, int],
    inline_code_bg: tuple[int, int, int] | None = None,
    link_buttons: list[tuple[IdeLink, pygame.Rect]] | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if origin_y + line.height < clip_rect.top or origin_y > clip_rect.bottom:
        return
    theme = painter.theme
    code_pad_x = painter.scaled_pixels(4)
    code_pad_y = painter.scaled_pixels(1)
    code_radius = painter.scaled_pixels(3)
    code_pill_fill = (
        inline_code_bg
        if inline_code_bg is not None
        else _code_pill_bg(theme.background, theme.border)
    )
    calm_code_fg = _blend_rgb(theme.text, theme.color('code_definition'), 0.28)
    cursor_x = origin_x

    for run in line.runs:
        font = _font_for_kind(painter, run.font_kind)
        is_link = run.ide_link is not None or run.link_url is not None
        hit_rect = pygame.Rect(cursor_x, origin_y, run.width, line.height)
        is_hovered = (
            run.ide_link is not None
            and mouse_pos is not None
            and hit_rect.collidepoint(mouse_pos)
            and clip_rect.collidepoint(mouse_pos)
        )

        if (
            run.ide_link is not None
            and link_buttons is not None
            and hit_rect.colliderect(clip_rect)
        ):
            link_buttons.append((run.ide_link, hit_rect.clip(clip_rect)))

        if run.code:
            text_color = theme.accent if is_link else calm_code_fg
            glyph_surface = painter.glyphs(font, run.text, text_color)
            text_y = origin_y + (line.height - glyph_surface.get_height()) // 2
            pill_rect = pygame.Rect(
                cursor_x,
                max(origin_y, text_y - code_pad_y),
                run.width,
                min(line.height, glyph_surface.get_height() + 2 * code_pad_y),
            )
            pygame.draw.rect(
                painter.surface,
                theme.selected_row if is_hovered else code_pill_fill,
                pill_rect,
                border_radius=code_radius,
            )
            painter.surface.blit(glyph_surface, (cursor_x + code_pad_x, text_y))
            if is_link:
                underline_y = min(pill_rect.bottom - 1, text_y + glyph_surface.get_height() - 1)
                pygame.draw.line(
                    painter.surface,
                    theme.accent,
                    (cursor_x + code_pad_x, underline_y),
                    (cursor_x + run.width - code_pad_x, underline_y),
                    1,
                )
        else:
            if is_link:
                text_color = theme.accent
            elif run.strikethrough:
                text_color = theme.muted
            else:
                text_color = base_color

            if is_hovered:
                pygame.draw.rect(painter.surface, theme.box, hit_rect, border_radius=code_radius)

            glyph_surface = painter.glyphs(font, run.text, text_color)
            text_y = origin_y + (line.height - glyph_surface.get_height()) // 2
            painter.surface.blit(glyph_surface, (cursor_x, text_y))

            if is_link:
                underline_y = min(
                    origin_y + line.height - 1, text_y + glyph_surface.get_height() - 1
                )
                pygame.draw.line(
                    painter.surface,
                    theme.accent,
                    (cursor_x, underline_y),
                    (cursor_x + run.width, underline_y),
                    1,
                )
            if run.strikethrough:
                strike_y = text_y + glyph_surface.get_height() // 2
                pygame.draw.line(
                    painter.surface,
                    theme.muted,
                    (cursor_x, strike_y),
                    (cursor_x + run.width, strike_y),
                    1,
                )

        cursor_x += run.width


def _draw_checkbox(
    painter: Painter, box_rect: pygame.Rect, *, checked: bool, hovered: bool = False
) -> None:
    theme = painter.theme
    radius = max(1, painter.scaled_pixels(2))
    if checked:
        complete_color = theme.color('status_complete')
        pygame.draw.rect(painter.surface, complete_color, box_rect, border_radius=radius)
        left_pt = (box_rect.left + max(2, box_rect.width // 4), box_rect.centery)
        mid_pt = (
            box_rect.left + max(3, int(box_rect.width * 0.45)),
            box_rect.bottom - max(2, box_rect.height // 4),
        )
        right_pt = (
            box_rect.right - max(2, box_rect.width // 5),
            box_rect.top + max(2, box_rect.height // 4),
        )
        pygame.draw.lines(
            painter.surface,
            theme.background,
            False,
            [left_pt, mid_pt, right_pt],
            max(1, painter.scaled_pixels(1.5)),
        )
        if hovered:
            pygame.draw.rect(
                painter.surface, theme.accent, box_rect.inflate(2, 2), width=1, border_radius=radius
            )
    else:
        pygame.draw.rect(
            painter.surface, theme.box if hovered else theme.field, box_rect, border_radius=radius
        )
        pygame.draw.rect(
            painter.surface,
            theme.accent if hovered else theme.border_strong,
            box_rect,
            width=1,
            border_radius=radius,
        )


def _draw_table(
    painter: Painter,
    table: MeasuredTable,
    origin_x: int,
    origin_y: int,
    width: int,
    clip_rect: pygame.Rect,
    *,
    base_color: tuple[int, int, int],
    inline_code_bg: tuple[int, int, int] | None = None,
    link_buttons: list[tuple[IdeLink, pygame.Rect]] | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    table_rect = pygame.Rect(origin_x, origin_y, width, table.height)
    if table_rect.bottom < clip_rect.top or table_rect.top > clip_rect.bottom:
        return

    theme = painter.theme
    radius = painter.scaled_pixels(4)
    cell_pad_x = painter.scaled_pixels(8)
    cell_pad_y = painter.scaled_pixels(5)

    table_header_bg = _blend_rgb(theme.surface, theme.border, 0.24)
    pygame.draw.rect(painter.surface, theme.background, table_rect, border_radius=radius)

    header_rect = pygame.Rect(
        table_rect.left + 1, table_rect.top + 1, max(0, table_rect.width - 2), table.header.height
    )
    pygame.draw.rect(
        painter.surface,
        table_header_bg,
        header_rect,
        border_top_left_radius=max(0, radius - 1),
        border_top_right_radius=max(0, radius - 1),
    )

    def _draw_row_cells(row: MeasuredTableRow, row_y: int) -> None:
        col_x = table_rect.left + 1
        for col_index, cell in enumerate(row.cells):
            col_width = table.column_widths[col_index]
            if col_index > 0:
                pygame.draw.line(
                    painter.surface,
                    theme.border,
                    (col_x - 1, row_y),
                    (col_x - 1, row_y + row.height),
                    1,
                )
            line_y = row_y + cell_pad_y
            inner_width = max(1, col_width - 2 * cell_pad_x)
            for line in cell.lines:
                if cell.alignment == 'center':
                    line_x = col_x + cell_pad_x + max(0, (inner_width - line.width) // 2)
                elif cell.alignment == 'right':
                    line_x = col_x + cell_pad_x + max(0, inner_width - line.width)
                else:
                    line_x = col_x + cell_pad_x
                _draw_measured_line(
                    painter,
                    line,
                    line_x,
                    line_y,
                    clip_rect,
                    base_color=base_color,
                    inline_code_bg=inline_code_bg,
                    link_buttons=link_buttons,
                    mouse_pos=mouse_pos,
                )
                line_y += line.height
            col_x += col_width + 1

    _draw_row_cells(table.header, header_rect.top)
    cursor_y = header_rect.bottom
    for row in table.rows:
        pygame.draw.line(
            painter.surface,
            theme.border,
            (table_rect.left + 1, cursor_y),
            (table_rect.right - 2, cursor_y),
            1,
        )
        cursor_y += 1
        _draw_row_cells(row, cursor_y)
        cursor_y += row.height

    pygame.draw.rect(painter.surface, theme.border, table_rect, width=1, border_radius=radius)


def draw_markdown(
    painter: Painter,
    measured: MeasuredMarkdown,
    origin_x: int,
    origin_y: int,
    width: int,
    clip_rect: pygame.Rect,
    *,
    base_color: tuple[int, int, int] | None = None,
    inline_code_bg: tuple[int, int, int] | None = None,
    link_buttons: list[tuple[IdeLink, pygame.Rect]] | None = None,
    checkbox_buttons: list[tuple[int, pygame.Rect]] | None = None,
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]] | None = None,
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]] | None = None,
    mouse_pos: tuple[int, int] | None = None,
    copy_scope: str | None = None,
) -> None:
    theme = painter.theme
    text_color = base_color if base_color is not None else theme.text
    block_gap = painter.scaled_pixels(8)
    list_item_gap = painter.scaled_pixels(3)
    indent_step = painter.scaled_pixels(16)
    quote_bar_width = painter.scaled_pixels(2)
    quote_pad_left = painter.scaled_pixels(10)
    quote_pad_right = painter.scaled_pixels(8)
    quote_pad_y = painter.scaled_pixels(6)

    cursor_y = origin_y
    for block_index, block in enumerate(measured.blocks):
        if block_index > 0:
            cursor_y += block_gap

        block_bottom = cursor_y + block.height
        if block_bottom < clip_rect.top:
            cursor_y = block_bottom
            continue
        if cursor_y > clip_rect.bottom:
            break

        if isinstance(block, MeasuredHeading):
            heading_color = theme.muted if block.level >= 4 else text_color
            line_y = cursor_y
            for line in block.lines:
                _draw_measured_line(
                    painter,
                    line,
                    origin_x,
                    line_y,
                    clip_rect,
                    base_color=heading_color,
                    inline_code_bg=inline_code_bg,
                    link_buttons=link_buttons,
                    mouse_pos=mouse_pos,
                )
                line_y += line.height
            if block.level == 1:
                rule_y = line_y + painter.scaled_pixels(2)
                pygame.draw.line(
                    painter.surface, theme.border, (origin_x, rule_y), (origin_x + width, rule_y), 1
                )

        elif isinstance(block, MeasuredParagraph):
            line_y = cursor_y
            for line in block.lines:
                _draw_measured_line(
                    painter,
                    line,
                    origin_x,
                    line_y,
                    clip_rect,
                    base_color=text_color,
                    inline_code_bg=inline_code_bg,
                    link_buttons=link_buttons,
                    mouse_pos=mouse_pos,
                )
                line_y += line.height

        elif isinstance(block, MeasuredCode):
            code_rect = pygame.Rect(origin_x, cursor_y, width, block.height)
            draw_code_block(
                painter,
                code_rect,
                block.lines,
                block.language,
                display_language=block.display_language,
                line_tokens=block.tokens,
                copy_scope=copy_scope,
                mouse_pos=mouse_pos,
                clip_rect=clip_rect,
            )

        elif isinstance(block, MeasuredDiagram):
            diagram_rect = pygame.Rect(origin_x, cursor_y, width, block.height)
            draw_diagram_block(
                painter,
                diagram_rect,
                diagram=block.diagram,
                laid_out=block.laid_out,
                fit_scale=block.fit_scale,
                source_lines=block.lines,
                tokens=block.tokens,
                diagram_key=block.diagram_key,
                show_source=block.show_source,
                copy_scope=copy_scope,
                mouse_pos=mouse_pos,
                clip_rect=clip_rect,
                link_buttons=link_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
            )

        elif isinstance(block, MeasuredList):
            item_y = cursor_y
            for item_index, item in enumerate(block.items):
                if item_index > 0:
                    item_y += list_item_gap
                item_bottom = item_y + item.height
                if item_bottom < clip_rect.top:
                    item_y = item_bottom
                    continue
                if item_y > clip_rect.bottom:
                    break
                indent_px = item.indent * indent_step
                marker_x = origin_x + indent_px
                text_x = marker_x + item.marker_width
                first_line_height = (
                    item.lines[0].height
                    if item.lines
                    else painter.small_font.get_height() + painter.scaled_pixels(4)
                )
                if item.checked is not None:
                    box_size = painter.scaled_pixels(12)
                    box_rect = pygame.Rect(
                        marker_x + painter.scaled_pixels(1),
                        item_y + (first_line_height - box_size) // 2,
                        box_size,
                        box_size,
                    )
                    hit_rect = box_rect.inflate(painter.scaled_pixels(4), painter.scaled_pixels(4))
                    is_box_hovered = (
                        checkbox_buttons is not None
                        and mouse_pos is not None
                        and hit_rect.collidepoint(mouse_pos)
                        and clip_rect.collidepoint(mouse_pos)
                    )
                    if checkbox_buttons is not None and hit_rect.colliderect(clip_rect):
                        checkbox_buttons.append((item.source_line, hit_rect.clip(clip_rect)))
                    _draw_checkbox(painter, box_rect, checked=item.checked, hovered=is_box_hovered)
                elif item.marker:
                    marker_surface = painter.glyphs(painter.small_font, item.marker, theme.muted)
                    marker_draw_y = item_y + (first_line_height - marker_surface.get_height()) // 2
                    painter.surface.blit(marker_surface, (marker_x, marker_draw_y))

                line_y = item_y
                item_color = theme.muted if item.checked else text_color
                for line in item.lines:
                    _draw_measured_line(
                        painter,
                        line,
                        text_x,
                        line_y,
                        clip_rect,
                        base_color=item_color,
                        inline_code_bg=inline_code_bg,
                        link_buttons=link_buttons,
                        mouse_pos=mouse_pos,
                    )
                    line_y += line.height
                item_y = item_bottom

        elif isinstance(block, MeasuredQuote):
            quote_rect = pygame.Rect(origin_x, cursor_y, width, block.height)
            quote_bg = _blend_rgb(theme.surface, theme.background, 0.65)
            pygame.draw.rect(
                painter.surface, quote_bg, quote_rect, border_radius=painter.scaled_pixels(4)
            )
            bar_rect = pygame.Rect(
                quote_rect.left,
                quote_rect.top + painter.scaled_pixels(2),
                quote_bar_width,
                max(4, quote_rect.height - painter.scaled_pixels(4)),
            )
            pygame.draw.rect(painter.surface, theme.border_strong, bar_rect, border_radius=1)
            inner_x = quote_rect.left + quote_bar_width + quote_pad_left
            inner_width = max(24, width - quote_bar_width - quote_pad_left - quote_pad_right)
            draw_markdown(
                painter,
                block.inner,
                inner_x,
                quote_rect.top + quote_pad_y,
                inner_width,
                clip_rect,
                base_color=theme.muted,
                inline_code_bg=_code_pill_bg(theme.background, theme.border),
                link_buttons=link_buttons,
                checkbox_buttons=checkbox_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
                mouse_pos=mouse_pos,
                copy_scope=copy_scope,
            )

        elif isinstance(block, MeasuredRule):
            rule_y = cursor_y + block.height // 2
            pygame.draw.line(
                painter.surface, theme.border, (origin_x, rule_y), (origin_x + width, rule_y), 1
            )

        elif isinstance(block, MeasuredTable):
            _draw_table(
                painter,
                block,
                origin_x,
                cursor_y,
                width,
                clip_rect,
                base_color=text_color,
                inline_code_bg=_code_pill_bg(theme.background, theme.border),
                link_buttons=link_buttons,
                mouse_pos=mouse_pos,
            )

        cursor_y = block_bottom
