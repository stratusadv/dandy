import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import hint_group, hint_item, join_hints
from dandy_ide.domain.planning import Deviation, Plan, Task
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    DeviationInspectorWidgets,
    SelectableDocumentGeometry,
    SelectableLineHit,
    SelectableRunHit,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import selection_span_for_item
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
from dandy_ide.infrastructure.workspace_renderer.planning.rows import draw_theme_button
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

    plain_parts: list[str] = []
    line_spans: list[tuple[int, int]] = []
    plain_cursor = 0
    for line_index, line in enumerate(lines):
        if line_index > 0:
            separator = ' ' if (line and lines[line_index - 1]) else '\n'
            plain_parts.append(separator)
            plain_cursor += 1
        start = plain_cursor
        plain_parts.append(line)
        plain_cursor += len(line)
        line_spans.append((start, plain_cursor))
    plain_text = ''.join(plain_parts)
    item_order = {'inspector:body': 0}
    selection_span = (
        selection_span_for_item(
            painter,
            'deviation_inspector',
            deviation.id,
            'inspector:body',
            len(plain_text),
            item_order,
        )
        if offset_x == 0
        else None
    )
    selectable_lines: list[SelectableLineHit] = []
    previous_clip = painter.surface.get_clip()
    body_clip = shifted_body.inflate(-body_pad, -body_pad)
    effective_clip = body_clip.clip(previous_clip) if previous_clip is not None else body_clip
    painter.surface.set_clip(effective_clip)
    y = shifted_body.top + body_pad
    for line_offset, line in enumerate(lines[clamped_scroll : clamped_scroll + visible_lines]):
        global_index = clamped_scroll + line_offset
        span_start, span_end = line_spans[global_index]
        line_left = shifted_body.left + body_pad
        if line:
            if selection_span is not None:
                overlap_start = max(selection_span[0], span_start)
                overlap_end = min(selection_span[1], span_end)
                if overlap_end > overlap_start:
                    sel_x0 = line_left + painter._measure_text(
                        font, line[: overlap_start - span_start]
                    )
                    sel_x1 = line_left + painter._measure_text(
                        font, line[: overlap_end - span_start]
                    )
                    if sel_x1 > sel_x0:
                        pygame.draw.rect(
                            painter.surface,
                            theme.text_selection,
                            pygame.Rect(sel_x0, y, max(2, sel_x1 - sel_x0), line_height),
                            border_radius=2,
                        )
            surf = painter.glyphs(font, line, theme.text)
            painter.surface.blit(surf, (line_left, y))
            if offset_x == 0:
                run_rect = pygame.Rect(line_left, y, max(1, surf.get_width()), line_height)
                clipped_run = run_rect.clip(effective_clip)
                if clipped_run.width > 0 and clipped_run.height > 0:
                    selectable_lines.append(
                        SelectableLineHit(
                            item_id='inspector:body',
                            rect=clipped_run,
                            runs=(
                                SelectableRunHit(
                                    text=line,
                                    text_start=span_start,
                                    text_end=span_end,
                                    rect=run_rect,
                                    text_left=line_left,
                                    font_kind='regular',
                                ),
                            ),
                            line_start=span_start,
                            line_end=span_end,
                        )
                    )
        y += line_height
    painter.surface.set_clip(previous_clip)

    if offset_x == 0 and plain_text:
        painter.register_selectable_document(
            SelectableDocumentGeometry(
                surface='deviation_inspector',
                scope_id=deviation.id,
                clip_rect=body_clip.copy(),
                ordered_items=(('inspector:body', plain_text),),
                lines=tuple(selectable_lines),
            )
        )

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
    spec, plan, task, deviation, position, total = context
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
    unack_spec = spec.unacknowledged_deviation_count
    title_parts = [f'Deviation {position + 1} of {total}']
    title_parts.append(f'{unack_spec} unacknowledged' if unack_spec else 'all acknowledged')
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

    explain_rect = widgets['explain']
    plan_fix_rect = widgets['plan_fix']
    ack_rect = widgets['acknowledge']
    planning_fix = ide.planning.is_planning_deviation_fix(deviation.id)
    plan_fix_disabled = planning_fix or spec.archived
    explain_hovered = mouse_pos is not None and explain_rect.collidepoint(mouse_pos)
    plan_fix_hovered = (
        not plan_fix_disabled and mouse_pos is not None and plan_fix_rect.collidepoint(mouse_pos)
    )
    ack_hovered = mouse_pos is not None and ack_rect.collidepoint(mouse_pos)
    keymap = ide.keymap.keymap
    ack_part = (
        hint_item(keymap, 'deviation_unacknowledge', 'unack')
        if deviation.acknowledged
        else hint_item(keymap, 'deviation_acknowledge', 'ack')
    )
    dev_hint = join_hints(
        '↑↓ scroll',
        hint_group(keymap, ('deviation_prev', 'deviation_next'), 'step'),
        hint_item(keymap, 'deviation_explain', 'explain'),
        ack_part,
        hint_item(keymap, 'deviation_plan_fix', 'fix'),
        hint_item(keymap, 'escape', 'close'),
    )
    draw_modal_footer_nav(
        painter,
        widgets['prev_button'],
        widgets['next_button'],
        total=total,
        right_bound=explain_rect.left,
        hint_text=dev_hint,
        mouse_pos=mouse_pos,
    )

    draw_theme_button(painter, explain_rect, 'Explain', solid=False, hovered=explain_hovered)

    draw_theme_button(
        painter,
        plan_fix_rect,
        'Planning…' if planning_fix else 'Plan Fix',
        solid=False,
        disabled=plan_fix_disabled,
        hovered=plan_fix_hovered,
    )

    draw_theme_button(
        painter,
        ack_rect,
        'Unacknowledge' if deviation.acknowledged else 'Acknowledge',
        solid=not deviation.acknowledged,
        hovered=ack_hovered,
    )
