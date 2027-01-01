import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import hint_item, join_hints
from dandy_ide.domain.planning import Specification, SpecQuestion
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    QuestionInspectorWidgets,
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


def _wrap_choice_lines(painter: Painter, prefix: str, text: str, max_width: int) -> list[str]:
    indent_width = painter.text_width(prefix, small=True)
    body_width = max(40, max_width - indent_width)
    wrapped = wrap_paragraphs(painter, painter.small_font, text, body_width)
    continuation = ' ' * len(prefix)
    result: list[str] = []
    for idx, line in enumerate(wrapped):
        result.append(f'{prefix if idx == 0 else continuation}{line}')
    return result


def _draw_question_content(
    painter: Painter,
    rect: pygame.Rect,
    body_rect: pygame.Rect,
    header_bottom: int,
    spec: Specification,
    question: SpecQuestion,
    *,
    scroll: int,
    answered: bool,
    highlighted_options: tuple[int, ...] = (),
    offset_x: int = 0,
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    theme = painter.theme
    status_color = theme.color('status_complete') if answered else theme.warning
    shifted_body = body_rect.move(offset_x, 0)

    body_pad = painter.scaled_pixels(12)
    scrollbar_reserve = painter.scaled_pixels(14)
    text_width = max(40, shifted_body.width - 2 * body_pad - scrollbar_reserve)

    lines: list[tuple[str, pygame.font.Font, tuple[int, int, int]]] = [
        (line, painter.small_font, theme.text)
        for line in wrap_paragraphs(painter, painter.small_font, question.question, text_width)
    ]
    if question.context:
        lines.append(('', painter.small_font, theme.muted))
        lines.append(('WHY IT MATTERS', painter.hint_font, theme.muted))
        lines.extend(
            (line, painter.small_font, theme.muted)
            for line in wrap_paragraphs(painter, painter.small_font, question.context, text_width)
        )
    if question.options:
        lines.append(('', painter.small_font, theme.muted))
        lines.append(('CHOICES', painter.hint_font, theme.muted))
        for idx, opt_text in enumerate(question.options):
            is_chosen = answered and question.answer == opt_text
            is_matched = idx in highlighted_options
            suffix = ' (Recommended)' if idx == 0 and not answered else ''
            if is_matched:
                opt_color = theme.accent
            elif is_chosen:
                opt_color = theme.color('status_complete')
            else:
                opt_color = theme.text
            lines.extend(
                (line, painter.small_font, opt_color)
                for line in _wrap_choice_lines(
                    painter, f'{idx + 1}. ', f'{opt_text}{suffix}', text_width
                )
            )
    if answered and question.answer:
        lines.append(('', painter.small_font, theme.muted))
        lines.append(('RECORDED DECISION', painter.hint_font, theme.color('status_complete')))
        lines.extend(
            (line, painter.small_font, theme.color('status_complete'))
            for line in wrap_paragraphs(painter, painter.small_font, question.answer, text_width)
        )

    line_h = painter.small_font.get_height() + painter.scaled_pixels(5)
    visible_lines = max(1, (shifted_body.height - 2 * body_pad) // max(1, line_h))
    total_lines = len(lines)
    max_scroll = max(0, total_lines - visible_lines)
    clamped_scroll = max(0, min(scroll, max_scroll))

    range_label = ''
    if total_lines > visible_lines:
        end_line = min(total_lines, clamped_scroll + visible_lines)
        range_label = f'Lines {clamped_scroll + 1}-{end_line} / {total_lines}'

    ts_raw = question.answered_at if answered and question.answered_at else question.created_at
    draw_modal_metadata_strip(
        painter,
        rect,
        header_bottom,
        pill_label='✓ Answered' if answered else 'Unanswered',
        pill_color=status_color,
        pill_width_px=112,
        timestamp=ts_raw,
        context_text=f'Spec: {spec.title}',
        range_label=range_label,
        offset_x=offset_x,
    )

    draw_modal_body_box(painter, shifted_body)

    plain_parts: list[str] = []
    line_spans: list[tuple[int, int]] = []
    plain_cursor = 0
    for line_index, (text_line, line_font, _line_color) in enumerate(lines):
        if line_index > 0:
            prev_text, prev_font, _prev_color = lines[line_index - 1]
            is_soft_continuation = (
                bool(text_line)
                and bool(prev_text)
                and line_font is prev_font
                and line_font is not painter.hint_font
                and not (text_line[0].isdigit() and '. ' in text_line[:4])
            )
            plain_parts.append(' ' if is_soft_continuation else '\n')
            plain_cursor += 1
        start = plain_cursor
        plain_parts.append(text_line)
        plain_cursor += len(text_line)
        line_spans.append((start, plain_cursor))
    plain_text = ''.join(plain_parts)
    item_order = {'inspector:body': 0}
    selection_span = (
        selection_span_for_item(
            painter,
            'question_inspector',
            question.id,
            'inspector:body',
            len(plain_text),
            item_order,
        )
        if offset_x == 0
        else None
    )
    selectable_lines: list[SelectableLineHit] = []

    previous_clip = painter.surface.get_clip()
    text_clip = shifted_body.inflate(-body_pad, -body_pad)
    painter.surface.set_clip(
        text_clip.clip(previous_clip) if previous_clip is not None else text_clip
    )
    cursor_y = shifted_body.top + body_pad
    for line_offset, (text_line, font, color) in enumerate(
        lines[clamped_scroll : clamped_scroll + visible_lines + 1]
    ):
        global_index = clamped_scroll + line_offset
        span_start, span_end = line_spans[global_index]
        line_left = shifted_body.left + body_pad
        if text_line:
            if selection_span is not None:
                overlap_start = max(selection_span[0], span_start)
                overlap_end = min(selection_span[1], span_end)
                if overlap_end > overlap_start:
                    sel_x0 = line_left + painter._measure_text(
                        font, text_line[: overlap_start - span_start]
                    )
                    sel_x1 = line_left + painter._measure_text(
                        font, text_line[: overlap_end - span_start]
                    )
                    if sel_x1 > sel_x0:
                        pygame.draw.rect(
                            painter.surface,
                            theme.text_selection,
                            pygame.Rect(sel_x0, cursor_y, max(2, sel_x1 - sel_x0), line_h),
                            border_radius=2,
                        )
            glyphs = painter.glyphs(font, text_line, color)
            painter.surface.blit(glyphs, (line_left, cursor_y))
            if offset_x == 0:
                run_rect = pygame.Rect(line_left, cursor_y, max(1, glyphs.get_width()), line_h)
                clipped_run = run_rect.clip(text_clip)
                if clipped_run.width > 0 and clipped_run.height > 0:
                    font_kind = 'hint' if font is painter.hint_font else 'regular'
                    selectable_lines.append(
                        SelectableLineHit(
                            item_id='inspector:body',
                            rect=clipped_run,
                            runs=(
                                SelectableRunHit(
                                    text=text_line,
                                    text_start=span_start,
                                    text_end=span_end,
                                    rect=run_rect,
                                    text_left=line_left,
                                    font_kind=font_kind,
                                ),
                            ),
                            line_start=span_start,
                            line_end=span_end,
                        )
                    )
        cursor_y += line_h
    painter.surface.set_clip(previous_clip)

    if offset_x == 0 and plain_text:
        painter.register_selectable_document(
            SelectableDocumentGeometry(
                surface='question_inspector',
                scope_id=question.id,
                clip_rect=text_clip.copy(),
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
        scroll_target='question_inspector',
        mouse_pos=mouse_pos,
    )
    return clamped_scroll


def draw(
    painter: Painter,
    widgets: QuestionInspectorWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    context = ide.inspected_question_context()
    if context is None:
        return
    spec, question, position, total = context
    theme = painter.theme
    status_color = theme.color('status_complete') if question.answered else theme.warning

    slide = ide.workspace.question_slide
    outgoing_context = (
        ide.question_context_for(slide.outgoing_id)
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
    unanswered_count = spec.unanswered_question_count
    title_parts = [f'Spec Question {position + 1} of {total}']
    title_parts.append(f'{unanswered_count} open' if unanswered_count > 0 else 'all answered')
    close_btn = widgets['close']
    copy_reserve = close_btn.width + painter.scaled_pixels(6)
    header_rect = draw_modal_shell(
        painter,
        rect,
        close_btn,
        title=' · '.join(title_parts),
        icon_name='ui/check' if question.answered else 'ui/question',
        icon_color=status_color,
        border_color=border_color,
        position=position,
        total=total,
        outgoing_position=outgoing_context[2] if outgoing_context is not None else None,
        slide=slide,
        mouse_pos=mouse_pos,
        right_reserve=copy_reserve,
    )
    q_parts = [question.question]
    if question.context:
        q_parts.append(question.context)
    if question.options:
        q_parts.append('\n'.join(f'{idx + 1}. {opt}' for idx, opt in enumerate(question.options)))
    if question.answered and question.answer:
        q_parts.append(f'Decision: {question.answer}')
    copy_btn = pygame.Rect(
        close_btn.left - close_btn.width - painter.scaled_pixels(6),
        close_btn.top,
        close_btn.width,
        close_btn.height,
    )
    painter.copy_button(
        copy_btn,
        '\n\n'.join(q_parts),
        'Copied question',
        scope='question_inspector',
        mouse_pos=mouse_pos,
        accent=status_color,
        icon_px=13,
    )

    body_rect = widgets['body']
    answer_typing = active_field == 'question_answer'
    highlighted_options = (
        question.referenced_option_indices(buffer) if answer_typing and buffer.strip() else ()
    )

    def _render_outgoing(dx: int) -> None:
        assert outgoing_context is not None
        out_spec, out_q, _out_pos, _out_total = outgoing_context
        _draw_question_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            out_spec,
            out_q,
            scroll=slide.outgoing_scroll,
            answered=slide.outgoing_acknowledged,
            offset_x=dx,
        )

    def _render_incoming(dx: int) -> int:
        return _draw_question_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            spec,
            question,
            scroll=ide.workspace.question_inspector_scroll,
            answered=question.answered,
            highlighted_options=highlighted_options,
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
    if clamped_scroll != ide.workspace.question_inspector_scroll:
        ide.workspace.question_inspector_scroll = clamped_scroll

    keymap = ide.keymap.keymap
    newline_key = keymap.primary_hint('field_newline')
    newline_suffix = f' · {newline_key} for newline' if newline_key else ''
    if question.answered:
        placeholder = f'Type a new answer to update{newline_suffix}'
    elif question.options:
        placeholder = f'Type a choice (e.g. 1, 1 & 2) or your own answer{newline_suffix}'
    else:
        placeholder = f'Type your answer{newline_suffix}'

    painter.wrapped_field(
        widgets['answer_field'],
        buffer if answer_typing else '',
        active=answer_typing,
        placeholder=placeholder,
        cursor=cursor if answer_typing else None,
    )

    rec_rect = widgets['recommended_button']
    hint_text = join_hints(
        hint_item(keymap, 'field_commit', 'submit'),
        hint_item(keymap, 'field_newline', 'newline'),
        hint_item(keymap, 'field_next_field', 'step'),
        hint_item(keymap, 'field_cancel', 'close'),
    )
    draw_modal_footer_nav(
        painter,
        widgets['prev_button'],
        widgets['next_button'],
        total=total,
        right_bound=rec_rect.left,
        hint_text=hint_text,
        mouse_pos=mouse_pos,
    )

    if not question.answered:
        draw_theme_button(
            painter,
            rec_rect,
            'Use Rec',
            solid=False,
            hovered=mouse_pos is not None and rec_rect.collidepoint(mouse_pos),
        )
    else:
        painter.pill(rec_rect, '✓ Answered', theme.color('status_complete'))

    can_submit = answer_typing and bool(buffer.strip())
    draw_theme_button(
        painter,
        widgets['submit_button'],
        'Submit',
        solid=can_submit,
        disabled=not can_submit,
        hovered=can_submit
        and mouse_pos is not None
        and widgets['submit_button'].collidepoint(mouse_pos),
    )
