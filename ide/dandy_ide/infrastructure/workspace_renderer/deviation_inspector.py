import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.planning import Deviation, Plan, Task
from dandy_ide.infrastructure.workspace_renderer.geometry import DeviationInspectorWidgets
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    draw_modal_body_box,
    draw_modal_footer_nav,
    draw_modal_metadata_strip,
    draw_modal_scrollbar,
    draw_modal_shell,
    draw_modal_slide,
    resolve_animated_border_color,
    wrap_paragraphs,
)
from dandy_ide.infrastructure.workspace_renderer.planning_rows import draw_theme_button
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _draw_deviation_content(
    painter: Painter,
    rect: pygame.Rect,
    body_rect: pygame.Rect,
    header_bottom: int,
    plan: Plan,
    task: Task,
    deviation: Deviation,
    *,
    scroll: int,
    acknowledged: bool,
    offset_x: int = 0,
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    theme = painter.theme
    status_color = theme.color('status_complete') if acknowledged else theme.warning
    shifted_body = body_rect.move(offset_x, 0)

    body_pad = painter.scaled_pixels(12)
    scrollbar_reserve = painter.scaled_pixels(14)
    text_width = max(40, shifted_body.width - 2 * body_pad - scrollbar_reserve)
    font = painter.small_font
    lines = wrap_paragraphs(painter, font, deviation.summary, text_width)
    line_height = font.get_height() + painter.scaled_pixels(5)
    visible_lines = max(1, (shifted_body.height - 2 * body_pad) // max(1, line_height))
    total_lines = len(lines)
    max_scroll = max(0, total_lines - visible_lines)
    clamped_scroll = max(0, min(max_scroll, scroll))

    range_label = ''
    if total_lines > visible_lines:
        end_line = min(total_lines, clamped_scroll + visible_lines)
        range_label = f'Lines {clamped_scroll + 1}-{end_line} / {total_lines}'

    draw_modal_metadata_strip(
        painter,
        rect,
        header_bottom,
        pill_label='✓ Acknowledged' if acknowledged else 'Unacknowledged',
        pill_color=status_color,
        pill_width_px=126,
        timestamp=deviation.created_at,
        context_text=f'Plan: {plan.name}   ·   Task: {task.instructions}',
        range_label=range_label,
        offset_x=offset_x,
    )

    draw_modal_body_box(painter, shifted_body)

    y = shifted_body.top + body_pad
    for line in lines[clamped_scroll : clamped_scroll + visible_lines]:
        if line:
            surf = painter.glyphs(font, line, theme.text)
            painter.surface.blit(surf, (shifted_body.left + body_pad, y))
        y += line_height

    draw_modal_scrollbar(
        painter,
        shifted_body,
        total_lines=total_lines,
        visible_lines=visible_lines,
        scroll=clamped_scroll,
        scroll_target='deviation_inspector',
        mouse_pos=mouse_pos,
    )
    return clamped_scroll


def draw(
    painter: Painter,
    widgets: DeviationInspectorWidgets,
    ide: IdeService,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    context = ide.inspected_deviation_context()
    if context is None:
        return
    _spec, plan, task, deviation, position, total = context
    theme = painter.theme
    status_color = theme.color('status_complete') if deviation.acknowledged else theme.warning

    slide = ide.workspace.deviation_slide
    outgoing_context = (
        ide.deviation_context_for(slide.outgoing_id)
        if slide.active and slide.outgoing_id is not None
        else None
    )
    outgoing_color = (
        (theme.color('status_complete') if slide.outgoing_acknowledged else theme.warning)
        if outgoing_context is not None
        else None
    )
    border_color = resolve_animated_border_color(status_color, outgoing_color, slide)

    rect = widgets['rect']
    unack_plan = len(plan.unacknowledged_deviations)
    title_parts = [f'Deviation {position + 1} of {total}']
    title_parts.append(f'{unack_plan} unacknowledged' if unack_plan else 'all acknowledged')
    close_btn = widgets['close']
    copy_reserve = close_btn.width + painter.scaled_pixels(6) if deviation.summary else 0
    header_rect = draw_modal_shell(
        painter,
        rect,
        close_btn,
        title=' · '.join(title_parts),
        icon_name='ui/check' if deviation.acknowledged else 'ui/warning',
        icon_color=status_color,
        border_color=border_color,
        position=position,
        total=total,
        outgoing_position=outgoing_context[4] if outgoing_context is not None else None,
        slide=slide,
        mouse_pos=mouse_pos,
        right_reserve=copy_reserve,
    )
    if deviation.summary:
        copy_btn = pygame.Rect(
            close_btn.left - close_btn.width - painter.scaled_pixels(6),
            close_btn.top,
            close_btn.width,
            close_btn.height,
        )
        painter.copy_button(
            copy_btn,
            deviation.summary,
            'Copied deviation',
            scope='deviation_inspector',
            mouse_pos=mouse_pos,
            accent=status_color,
            icon_px=13,
        )

    body_rect = widgets['body']

    def _render_outgoing(dx: int) -> None:
        assert outgoing_context is not None
        _out_spec, out_plan, out_task, out_dev, _out_pos, _out_total = outgoing_context
        _draw_deviation_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            out_plan,
            out_task,
            out_dev,
            scroll=slide.outgoing_scroll,
            acknowledged=slide.outgoing_acknowledged,
            offset_x=dx,
        )

    def _render_incoming(dx: int) -> int:
        return _draw_deviation_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            plan,
            task,
            deviation,
            scroll=ide.workspace.deviation_inspector_scroll,
            acknowledged=deviation.acknowledged,
            offset_x=dx,
            mouse_pos=mouse_pos,
        )

    clamped_scroll = draw_modal_slide(
        painter,
        rect,
        header_rect.bottom,
        body_rect.bottom + painter.scaled_pixels(4),
        slide,
        has_outgoing=outgoing_context is not None,
        draw_outgoing=_render_outgoing,
        draw_incoming=_render_incoming,
    )
    if clamped_scroll != ide.workspace.deviation_inspector_scroll:
        ide.workspace.deviation_inspector_scroll = clamped_scroll

    ack_rect = widgets['acknowledge']
    ack_hovered = mouse_pos is not None and ack_rect.collidepoint(mouse_pos)
    draw_modal_footer_nav(
        painter,
        widgets['prev_button'],
        widgets['next_button'],
        total=total,
        right_bound=ack_rect.left,
        hint_text=(
            '↑↓ scroll · ←→ step · u unack · Esc close'
            if deviation.acknowledged
            else '↑↓ scroll · ←→ step · a ack · Esc close'
        ),
        mouse_pos=mouse_pos,
    )

    draw_theme_button(
        painter,
        ack_rect,
        'Unacknowledge' if deviation.acknowledged else 'Acknowledge',
        solid=not deviation.acknowledged,
        hovered=ack_hovered,
    )
