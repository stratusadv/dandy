import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.planning import Specification, SpecQuestion
from dandy_ide.infrastructure.workspace_renderer.geometry import QuestionInspectorWidgets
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

    previous_clip = painter.surface.get_clip()
    text_clip = shifted_body.inflate(-body_pad, -body_pad)
    painter.surface.set_clip(
        text_clip.clip(previous_clip) if previous_clip is not None else text_clip
    )
    cursor_y = shifted_body.top + body_pad
    for text_line, font, color in lines[clamped_scroll : clamped_scroll + visible_lines + 1]:
        if text_line:
            glyphs = painter.glyphs(font, text_line, color)
            painter.surface.blit(glyphs, (shifted_body.left + body_pad, cursor_y))
        cursor_y += line_h
    painter.surface.set_clip(previous_clip)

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

    if question.answered:
        placeholder = 'Type a new answer to update · Shift+Enter for newline'
    elif question.options:
        placeholder = 'Type a choice (e.g. 1, 1 & 2) or your own answer · Shift+Enter for newline'
    else:
        placeholder = 'Type your answer · Shift+Enter for newline'

    painter.wrapped_field(
        widgets['answer_field'],
        buffer if answer_typing else '',
        active=answer_typing,
        placeholder=placeholder,
        cursor=cursor if answer_typing else None,
    )

    rec_rect = widgets['recommended_button']
    hint_text = 'Enter submit · Shift+Enter newline · Tab step · Esc close'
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
