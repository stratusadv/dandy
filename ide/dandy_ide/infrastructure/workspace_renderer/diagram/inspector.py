from typing import TYPE_CHECKING

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import hint_group, hint_item, join_hints
from dandy_ide.domain.diagram import DiagramRect, LaidOutFlowchart, layout_diagram, parse_mermaid
from dandy_ide.domain.highlight import tokenize
from dandy_ide.infrastructure.workspace_renderer.code_view import (
    code_gutter_width,
    code_line_height,
    draw_code_viewport,
)
from dandy_ide.infrastructure.workspace_renderer.diagram.renderer import (
    diagram_badge_label,
    render_diagram_surface,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import DiagramInspectorWidgets
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    draw_modal_body_box,
    draw_modal_shell,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

if TYPE_CHECKING:
    from dandy_ide.domain.discover.links import IdeLink


def _draw_header_pill(
    painter: Painter,
    rect: pygame.Rect,
    label: str,
    *,
    active: bool = False,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    hovered = mouse_pos is not None and rect.collidepoint(mouse_pos)
    fill = theme.selected_row if (hovered or active) else theme.surface
    border = theme.accent if (hovered or active) else theme.border_strong
    text_color = theme.accent if (hovered or active) else theme.text
    radius = painter.scaled_pixels(4)
    pygame.draw.rect(painter.surface, fill, rect, border_radius=radius)
    pygame.draw.rect(painter.surface, border, rect, width=1, border_radius=radius)
    painter.centered(label, rect, text_color, small=True)


def _draw_scrollbars(
    painter: Painter,
    body_rect: pygame.Rect,
    *,
    content_width: int,
    content_height: int,
    scroll_x: float,
    scroll_y: float,
    max_scroll_x: float,
    max_scroll_y: float,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    bar_thickness = max(4, painter.scaled_pixels(5))
    inset = painter.scaled_pixels(3)
    corner_reserve = bar_thickness + 2 * inset if (max_scroll_x > 0 and max_scroll_y > 0) else inset

    if max_scroll_y > 0.0 and body_rect.height > 24:
        track = pygame.Rect(
            body_rect.right - bar_thickness - inset,
            body_rect.top + inset,
            bar_thickness,
            max(12, body_rect.height - inset - corner_reserve),
        )
        ratio = min(1.0, body_rect.height / float(max(1, content_height)))
        thumb_h = max(painter.scaled_pixels(24), round(track.height * ratio))
        frac = scroll_y / max(1.0, max_scroll_y)
        thumb_y = track.top + round((track.height - thumb_h) * frac)
        thumb = pygame.Rect(track.left, thumb_y, track.width, thumb_h)
        hot = painter.active_scrollbar == 'diagram_inspector_v' or (
            mouse_pos is not None
            and track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
        )
        pygame.draw.rect(
            painter.surface,
            theme.accent if hot else theme.border_strong,
            thumb,
            border_radius=max(2, bar_thickness // 2),
        )
        painter.register_scrollbar(
            'diagram_inspector_v',
            track,
            thumb,
            max_scroll=max_scroll_y,
            current_scroll=scroll_y,
            orientation='vertical',
        )

    if max_scroll_x > 0.0 and body_rect.width > 24:
        track = pygame.Rect(
            body_rect.left + inset,
            body_rect.bottom - bar_thickness - inset,
            max(12, body_rect.width - inset - corner_reserve),
            bar_thickness,
        )
        ratio = min(1.0, body_rect.width / float(max(1, content_width)))
        thumb_w = max(painter.scaled_pixels(24), round(track.width * ratio))
        frac = scroll_x / max(1.0, max_scroll_x)
        thumb_x = track.left + round((track.width - thumb_w) * frac)
        thumb = pygame.Rect(thumb_x, track.top, thumb_w, track.height)
        hot = painter.active_scrollbar == 'diagram_inspector_h' or (
            mouse_pos is not None
            and track.inflate(0, painter.scaled_pixels(10)).collidepoint(mouse_pos)
        )
        pygame.draw.rect(
            painter.surface,
            theme.accent if hot else theme.border_strong,
            thumb,
            border_radius=max(2, bar_thickness // 2),
        )
        painter.register_scrollbar(
            'diagram_inspector_h',
            track,
            thumb,
            max_scroll=max_scroll_x,
            current_scroll=scroll_x,
            orientation='horizontal',
        )


def draw(
    painter: Painter,
    widgets: DiagramInspectorWidgets,
    ide: IdeService,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    state = ide.workspace.inspected_diagram
    if state is None:
        return

    theme = painter.theme
    rect = widgets['rect']
    body_rect = widgets['body']
    close_btn = widgets['close']
    source_btn = widgets['source_toggle']
    zoom_out_btn = widgets['zoom_out']
    zoom_reset_btn = widgets['zoom_reset']
    zoom_in_btn = widgets['zoom_in']
    copy_btn = widgets['copy_button']

    parsed = parse_mermaid(state.source) if state.is_diagram else None
    base_title = diagram_badge_label(parsed) if parsed is not None else state.title
    total_blocks = len(state.blocks)
    title_text = (
        f'{base_title}  ·  {state.block_index + 1} / {total_blocks}'
        if total_blocks > 1
        else base_title
    )
    has_diagram_controls = parsed is not None
    controls_reserve = max(
        0, close_btn.left - (source_btn.left if has_diagram_controls else copy_btn.left)
    ) + painter.scaled_pixels(10)

    discover_accent = theme.color('panel_discover')
    draw_modal_shell(
        painter,
        rect,
        close_btn,
        title=title_text,
        icon_name='panels/discover',
        icon_color=discover_accent,
        border_color=discover_accent,
        position=state.block_index,
        total=total_blocks if total_blocks > 1 else 0,
        mouse_pos=mouse_pos,
        right_reserve=controls_reserve,
    )

    if has_diagram_controls:
        _draw_header_pill(
            painter,
            source_btn,
            'Diagram' if state.show_source else 'Source',
            active=state.show_source,
            mouse_pos=mouse_pos,
        )
        _draw_header_pill(painter, zoom_out_btn, '-', mouse_pos=mouse_pos)
        _draw_header_pill(
            painter,
            zoom_reset_btn,
            f'{round(state.zoom * 100)}%',
            active=abs(state.zoom - 1.0) > 0.01,
            mouse_pos=mouse_pos,
        )
        _draw_header_pill(painter, zoom_in_btn, '+', mouse_pos=mouse_pos)

    painter.copy_button(
        copy_btn,
        state.source,
        'Copied diagram' if has_diagram_controls else 'Copied code block',
        scope='diagram_inspector',
        mouse_pos=mouse_pos,
        accent=discover_accent,
        icon_px=13,
    )

    draw_modal_body_box(painter, body_rect)
    link_buttons: list[tuple[IdeLink, pygame.Rect]] = []
    widgets['link_buttons'] = link_buttons

    inner_body = body_rect.inflate(-2, -2)
    if inner_body.width <= 0 or inner_body.height <= 0:
        return

    if state.show_source or parsed is None:
        code_language = state.language if not state.is_diagram else 'plain'
        source_lines = tuple(state.source.splitlines()) or ('',)
        line_tokens = tuple(tokenize(line, code_language) for line in source_lines)
        line_h = code_line_height(painter)
        pad_y = painter.scaled_pixels(8)
        content_h = len(source_lines) * line_h + 2 * pad_y
        max_scroll_y = max(0.0, float(content_h - inner_body.height))
        state.clamp_scroll(0.0, max_scroll_y)

        first_line = int(state.scroll_y // max(1, line_h))
        fractional = round(state.scroll_y - first_line * line_h)
        visible_lines = inner_body.height // max(1, line_h) + 2

        gutter_w = min(
            max(painter.scaled_pixels(30), code_gutter_width(painter, len(source_lines))),
            max(painter.scaled_pixels(30), inner_body.width // 4),
        )
        gutter = pygame.Rect(inner_body.left, inner_body.top, gutter_w, inner_body.height)
        code_area = pygame.Rect(
            gutter.right + 1,
            inner_body.top,
            max(0, inner_body.right - gutter.right - 1),
            inner_body.height,
        )
        pygame.draw.rect(painter.surface, theme.surface, gutter)
        pygame.draw.line(
            painter.surface,
            theme.border,
            (gutter.right, gutter.top),
            (gutter.right, gutter.bottom - 1),
            1,
        )
        draw_code_viewport(
            painter,
            inner_body,
            gutter,
            code_area,
            source_lines,
            code_language,
            first_line=first_line,
            visible_lines=visible_lines,
            fractional_offset=fractional,
            top_padding=pad_y,
            code_left_pad=painter.scaled_pixels(10),
            code_right_pad=painter.scaled_pixels(14),
            include_git_indicator=False,
            line_tokens=line_tokens,
        )
        _draw_scrollbars(
            painter,
            inner_body,
            content_width=inner_body.width,
            content_height=content_h,
            scroll_x=0.0,
            scroll_y=state.scroll_y,
            max_scroll_x=0.0,
            max_scroll_y=max_scroll_y,
            mouse_pos=mouse_pos,
        )
    else:
        diagram_font = painter.small_font

        def _measure_text(text: str) -> tuple[int, int]:
            return painter._measure_text(diagram_font, text), diagram_font.get_height()

        laid_out = layout_diagram(parsed, _measure_text)
        surface = render_diagram_surface(painter, state.source, laid_out, state.zoom)
        pad = painter.scaled_pixels(16)
        content_w = surface.get_width() + 2 * pad
        content_h = surface.get_height() + 2 * pad
        max_scroll_x = max(0.0, float(content_w - inner_body.width))
        max_scroll_y = max(0.0, float(content_h - inner_body.height))
        state.clamp_scroll(max_scroll_x, max_scroll_y)

        if max_scroll_x <= 0.0:
            draw_x = inner_body.left + (inner_body.width - surface.get_width()) // 2
        else:
            draw_x = inner_body.left + pad - round(state.scroll_x)

        if max_scroll_y <= 0.0:
            draw_y = inner_body.top + (inner_body.height - surface.get_height()) // 2
        else:
            draw_y = inner_body.top + pad - round(state.scroll_y)

        previous_clip = painter.surface.get_clip()
        effective_clip = inner_body.clip(previous_clip)
        if effective_clip.width > 0 and effective_clip.height > 0:
            painter.surface.set_clip(effective_clip)
            pygame.draw.rect(
                painter.surface,
                theme.background,
                inner_body,
                border_radius=painter.scaled_pixels(4),
            )
            painter.surface.blit(surface, (draw_x, draw_y))

            clickable_targets: list[tuple[IdeLink, DiagramRect]] = []
            if isinstance(laid_out, LaidOutFlowchart):
                clickable_targets.extend(
                    (item.node.ide_link, item.rect)
                    for item in laid_out.nodes
                    if item.node.ide_link is not None
                )
            else:
                for lifeline in laid_out.lifelines:
                    if lifeline.participant.ide_link is not None:
                        clickable_targets.append(
                            (lifeline.participant.ide_link, lifeline.header_rect)
                        )
                        if lifeline.footer_rect is not None:
                            clickable_targets.append(
                                (lifeline.participant.ide_link, lifeline.footer_rect)
                            )

            for target_link, target_rect in clickable_targets:
                hit_rect = pygame.Rect(
                    draw_x + round(target_rect.x * state.zoom),
                    draw_y + round(target_rect.y * state.zoom),
                    max(8, round(target_rect.width * state.zoom)),
                    max(8, round(target_rect.height * state.zoom)),
                )
                clipped = hit_rect.clip(effective_clip)
                if clipped.width > 0 and clipped.height > 0:
                    link_buttons.append((target_link, clipped))
                    if mouse_pos is not None and clipped.collidepoint(mouse_pos):
                        pygame.draw.rect(
                            painter.surface,
                            theme.accent,
                            hit_rect,
                            width=2,
                            border_radius=painter.scaled_pixels(5),
                        )

            _draw_scrollbars(
                painter,
                inner_body,
                content_width=content_w,
                content_height=content_h,
                scroll_x=state.scroll_x,
                scroll_y=state.scroll_y,
                max_scroll_x=max_scroll_x,
                max_scroll_y=max_scroll_y,
                mouse_pos=mouse_pos,
            )
            painter.surface.set_clip(previous_clip)

    footer_rect = pygame.Rect(
        body_rect.left,
        body_rect.bottom + painter.scaled_pixels(4),
        body_rect.width,
        max(14, rect.bottom - body_rect.bottom - painter.scaled_pixels(8)),
    )
    keymap = ide.keymap.keymap
    nav_hint = (
        hint_group(keymap, ('diagram_prev', 'diagram_next'), 'prev/next')
        if total_blocks > 1
        else ''
    )
    if has_diagram_controls:
        zoom_part = hint_group(keymap, ('diagram_zoom_in', 'diagram_zoom_out'), 'zoom')
        zoom_hint = f'Ctrl+Wheel / {zoom_part}' if zoom_part else 'Ctrl+Wheel zoom'
        hint_text = join_hints(
            nav_hint,
            'Arrows / Drag / Wheel pan',
            zoom_hint,
            hint_item(keymap, 'diagram_zoom_reset', 'reset'),
            hint_item(keymap, 'diagram_toggle_source', 'source'),
            hint_item(keymap, 'escape', 'close'),
            separator='  ·  ',
        )
    else:
        hint_text = join_hints(
            nav_hint, '↑↓ / Wheel scroll', hint_item(keymap, 'escape', 'close'), separator='  ·  '
        )
    painter.clipped(hint_text, footer_rect, painter.hint_color(), small=True, pad=0)
