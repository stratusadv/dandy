from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning import (
    TENSION_KIND_ALIEN_ANGLE,
    TENSION_KIND_BLIND_SPOT,
    TENSION_KIND_CONTRADICTION,
    TENSION_KIND_DEEPER_ROOT,
    TENSION_RESOLUTION_ADOPTED,
    TENSION_RESOLUTION_COUNTERED,
    Specification,
    SpecTension,
)
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_INLINE_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SelectableDocumentGeometry,
    SelectableLineHit,
    SelectableRunHit,
    TensionInspectorWidgets,
)
from dandy_ide.infrastructure.workspace_renderer.markdown import selection_span_for_item
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    draw_modal_body_box,
    draw_modal_footer_nav,
    draw_modal_metadata_strip,
    draw_modal_scrollbar,
    draw_modal_shell,
    draw_modal_slide,
    modal_shell_geometry,
    resolve_animated_border_color,
    wrap_paragraphs,
)
from dandy_ide.infrastructure.workspace_renderer.planning_rows import draw_theme_button

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _tension_kind_color(painter: Painter, kind: str) -> tuple[int, int, int]:
    theme = painter.theme
    if kind == TENSION_KIND_CONTRADICTION:
        return theme.warning
    if kind == TENSION_KIND_DEEPER_ROOT:
        return theme.accent
    if kind == TENSION_KIND_ALIEN_ANGLE:
        return theme.panel('discover')
    if kind == TENSION_KIND_BLIND_SPOT:
        return theme.panel('spec')
    return theme.accent


def _tension_status_color(painter: Painter, tension: SpecTension) -> tuple[int, int, int]:
    theme = painter.theme
    if tension.resolution == TENSION_RESOLUTION_ADOPTED:
        return theme.color('status_complete')
    if tension.resolution == TENSION_RESOLUTION_COUNTERED:
        return theme.muted
    return _tension_kind_color(painter, tension.kind)


def draw_tension_banner(
    painter: Painter,
    banner_rect: pygame.Rect,
    action_rect: pygame.Rect,
    specification: Specification,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if not specification.checking_tensions and not specification.tensions:
        return
    theme = painter.theme
    open_items = specification.open_tensions
    open_count = len(open_items)
    total = len(specification.tensions)
    banner_hovered = mouse_pos is not None and banner_rect.collidepoint(mouse_pos)
    action_hovered = mouse_pos is not None and action_rect.collidepoint(mouse_pos)

    if specification.checking_tensions and total == 0:
        accent_color = theme.accent
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=accent_color, fill=fill)
        icon_name = 'ui/sparkles'
        label = 'Crucible checking for design tensions…'
        btn_label = 'Checking'
        text_color = accent_color
        solid_button = False
        disabled_button = True
    elif open_count > 0:
        accent_color = theme.panel('discover')
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=accent_color, fill=fill)
        icon_name = 'ui/sparkles'
        unique_kinds = list(dict.fromkeys(item.kind_label for item in open_items))
        kind_summary = ', '.join(unique_kinds[:2])
        if len(unique_kinds) > 2:
            kind_summary += f' +{len(unique_kinds) - 2}'
        label = f'{open_count} design tension{"s" if open_count != 1 else ""} · {kind_summary}'
        btn_label = 'Inspect'
        text_color = theme.text
        solid_button = True
        disabled_button = False
    else:
        accent_color = theme.color('status_complete')
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=theme.border_strong, fill=fill)
        icon_name = 'ui/check'
        label = f'{total} design tension{"s" if total != 1 else ""} reviewed'
        btn_label = 'Review'
        text_color = theme.muted
        solid_button = False
        disabled_button = False

    icon_size = painter.scaled_pixels(ICON_INLINE_PX)
    icon_center = (banner_rect.left + painter.scaled_pixels(14), banner_rect.centery)
    painter.icon(icon_name, icon_center, icon_size, accent_color)

    text_left = icon_center[0] + icon_size // 2 + painter.scaled_pixels(8)
    painter.clipped(
        label,
        pygame.Rect(
            text_left,
            banner_rect.top,
            max(20, action_rect.left - text_left - painter.scaled_pixels(8)),
            banner_rect.height,
        ),
        text_color,
        small=True,
        pad=0,
    )
    draw_theme_button(
        painter,
        action_rect,
        btn_label,
        solid=solid_button,
        disabled=disabled_button,
        hovered=action_hovered and not disabled_button,
    )


def tension_inspector_widgets(size: tuple[int, int], metrics: Metrics) -> TensionInspectorWidgets:
    shell = modal_shell_geometry(size, metrics, preferred_width=760, preferred_height=600)
    btn_h = metrics.button_height
    gap = metrics.gap

    adopt_w = metrics.scaled_pixels(88)
    spar_w = metrics.scaled_pixels(126)
    hold_w = metrics.scaled_pixels(104)
    axiom_w = metrics.scaled_pixels(116)
    desired_total = adopt_w + spar_w + hold_w + axiom_w
    available_actions_w = max(180, shell.rect.right - shell.pad - shell.next_button.right - 4 * gap)
    if desired_total > available_actions_w:
        ratio = available_actions_w / max(1, desired_total)
        adopt_w = max(56, int(adopt_w * ratio))
        spar_w = max(72, int(spar_w * ratio))
        hold_w = max(64, int(hold_w * ratio))
        axiom_w = max(68, available_actions_w - adopt_w - spar_w - hold_w)

    adopt_btn = pygame.Rect(shell.rect.right - shell.pad - adopt_w, shell.footer_y, adopt_w, btn_h)
    spar_btn = pygame.Rect(adopt_btn.left - gap - spar_w, shell.footer_y, spar_w, btn_h)
    axiom_btn = pygame.Rect(spar_btn.left - gap - axiom_w, shell.footer_y, axiom_w, btn_h)
    hold_btn = pygame.Rect(
        max(shell.next_button.right + gap, axiom_btn.left - gap - hold_w),
        shell.footer_y,
        hold_w,
        btn_h,
    )

    inner_w = shell.rect.width - 2 * shell.pad
    counter_h = metrics.input_height
    counter_y = shell.footer_y - gap - counter_h
    counter_field = pygame.Rect(shell.rect.left + shell.pad, counter_y, inner_w, counter_h)

    body_bottom = counter_y - gap
    body_h = max(64, body_bottom - shell.content_top)
    body_rect = pygame.Rect(shell.rect.left + shell.pad, shell.content_top, inner_w, body_h)
    return {
        'rect': shell.rect,
        'body': body_rect,
        'close': shell.close_button,
        'prev_button': shell.prev_button,
        'next_button': shell.next_button,
        'counter_field': counter_field,
        'hold_button': hold_btn,
        'save_axiom_button': axiom_btn,
        'spar_button': spar_btn,
        'adopt_button': adopt_btn,
    }


def _draw_tension_content(
    painter: Painter,
    rect: pygame.Rect,
    body_rect: pygame.Rect,
    header_bottom: int,
    spec: Specification,
    tension: SpecTension,
    *,
    scroll: int,
    offset_x: int = 0,
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    theme = painter.theme
    kind_color = _tension_kind_color(painter, tension.kind)
    shifted_body = body_rect.move(offset_x, 0)

    body_pad = painter.scaled_pixels(12)
    scrollbar_reserve = painter.scaled_pixels(14)
    text_width = max(40, shifted_body.width - 2 * body_pad - scrollbar_reserve)

    lines: list[tuple[str, pygame.font.Font, tuple[int, int, int]]] = [
        ('CHALLENGE', painter.hint_font, kind_color),
        *(
            (line, painter.small_font, theme.text)
            for line in wrap_paragraphs(painter, painter.small_font, tension.claim, text_width)
        ),
    ]
    if tension.evidence:
        lines.append(('', painter.small_font, theme.muted))
        lines.append(('EVIDENCE', painter.hint_font, theme.muted))
        for item in tension.evidence:
            wrapped = wrap_paragraphs(painter, painter.small_font, item, max(40, text_width - 14))
            for idx, line in enumerate(wrapped):
                prefix = '• ' if idx == 0 else '  '
                lines.append((f'{prefix}{line}', painter.small_font, theme.text))
    if tension.has_proposal:
        lines.append(('', painter.small_font, theme.muted))
        lines.append(('PROPOSED REVISION', painter.hint_font, theme.accent))
        if tension.proposed_end_state:
            lines.append(('End State:', painter.hint_font, theme.muted))
            lines.extend(
                (line, painter.small_font, theme.text)
                for line in wrap_paragraphs(
                    painter, painter.small_font, tension.proposed_end_state, text_width
                )
            )
        if tension.proposed_criteria:
            lines.append(('Criteria:', painter.hint_font, theme.muted))
            for criterion in tension.proposed_criteria:
                wrapped = wrap_paragraphs(
                    painter, painter.small_font, criterion, max(40, text_width - 14)
                )
                for idx, line in enumerate(wrapped):
                    prefix = '+ ' if idx == 0 else '  '
                    lines.append((f'{prefix}{line}', painter.small_font, theme.text))
    if not tension.is_open:
        lines.append(('', painter.small_font, theme.muted))
        status_heading = (
            'ADOPTED INTO SPEC'
            if tension.resolution == TENSION_RESOLUTION_ADOPTED
            else 'HELD GROUND'
        )
        status_tone = (
            theme.color('status_complete')
            if tension.resolution == TENSION_RESOLUTION_ADOPTED
            else theme.muted
        )
        lines.append((status_heading, painter.hint_font, status_tone))
        if tension.counter_reason:
            lines.extend(
                (line, painter.small_font, theme.text)
                for line in wrap_paragraphs(
                    painter, painter.small_font, tension.counter_reason, text_width
                )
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

    pill_label = (
        tension.kind_label
        if tension.is_open
        else f'{tension.kind_label} · {tension.resolution_label}'
    )
    draw_modal_metadata_strip(
        painter,
        rect,
        header_bottom,
        pill_label=pill_label,
        pill_color=_tension_status_color(painter, tension),
        pill_width_px=156 if not tension.is_open else 118,
        timestamp=tension.created_at,
        context_text=f'Spec: {spec.title}',
        range_label=range_label,
        offset_x=offset_x,
    )

    draw_modal_body_box(painter, shifted_body)

    plain_parts: list[str] = []
    line_spans: list[tuple[int, int]] = []
    plain_cursor = 0
    for line_index, (text_line, line_font, _color) in enumerate(lines):
        if line_index > 0:
            prev_text, prev_font, _prev_color = lines[line_index - 1]
            is_soft = (
                bool(text_line)
                and bool(prev_text)
                and line_font is prev_font
                and line_font is not painter.hint_font
                and not text_line.startswith(('• ', '+ '))
            )
            plain_parts.append(' ' if is_soft else '\n')
            plain_cursor += 1
        start = plain_cursor
        plain_parts.append(text_line)
        plain_cursor += len(text_line)
        line_spans.append((start, plain_cursor))
    plain_text = ''.join(plain_parts)
    item_order = {'inspector:body': 0}
    selection_span = (
        selection_span_for_item(
            painter, 'tension_inspector', tension.id, 'inspector:body', len(plain_text), item_order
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
                surface='tension_inspector',
                scope_id=tension.id,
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
        scroll_target='tension_inspector',
        mouse_pos=mouse_pos,
    )
    return clamped_scroll


def draw_tension_inspector(
    painter: Painter,
    widgets: TensionInspectorWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    context = ide.inspected_tension_context()
    if context is None:
        return
    spec, tension, position, total = context
    status_color = _tension_status_color(painter, tension)

    slide = ide.workspace.tension_slide
    outgoing_context = (
        ide.tension_context_for(slide.outgoing_id)
        if slide.active and slide.outgoing_id is not None
        else None
    )
    outgoing_color = (
        _tension_status_color(painter, outgoing_context[1])
        if outgoing_context is not None
        else None
    )
    border_color = resolve_animated_border_color(status_color, outgoing_color, slide)

    rect = widgets['rect']
    open_count = spec.open_tension_count
    title_parts = [f'Design Tension {position + 1} of {total}']
    title_parts.append(f'{open_count} open' if open_count > 0 else 'all reviewed')
    close_btn = widgets['close']
    copy_reserve = close_btn.width + painter.scaled_pixels(6)
    header_rect = draw_modal_shell(
        painter,
        rect,
        close_btn,
        title=' · '.join(title_parts),
        icon_name='ui/sparkles' if tension.is_open else 'ui/check',
        icon_color=status_color,
        border_color=border_color,
        position=position,
        total=total,
        outgoing_position=outgoing_context[2] if outgoing_context is not None else None,
        slide=slide,
        mouse_pos=mouse_pos,
        right_reserve=copy_reserve,
    )
    copy_parts = [f'[{tension.kind_label}] {tension.claim}']
    if tension.evidence:
        copy_parts.append('\n'.join(f'- {item}' for item in tension.evidence))
    if tension.proposed_end_state:
        copy_parts.append(f'Proposed End State:\n{tension.proposed_end_state}')
    copy_btn = pygame.Rect(
        close_btn.left - close_btn.width - painter.scaled_pixels(6),
        close_btn.top,
        close_btn.width,
        close_btn.height,
    )
    painter.copy_button(
        copy_btn,
        '\n\n'.join(copy_parts),
        'Copied design tension',
        scope='tension_inspector',
        mouse_pos=mouse_pos,
        accent=status_color,
        icon_px=13,
    )

    body_rect = widgets['body']

    def _render_outgoing(dx: int) -> None:
        assert outgoing_context is not None
        out_spec, out_tension, _out_pos, _out_total = outgoing_context
        _draw_tension_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            out_spec,
            out_tension,
            scroll=slide.outgoing_scroll,
            offset_x=dx,
        )

    def _render_incoming(dx: int) -> int:
        return _draw_tension_content(
            painter,
            rect,
            body_rect,
            header_rect.bottom,
            spec,
            tension,
            scroll=ide.workspace.tension_inspector_scroll,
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
    if clamped_scroll != ide.workspace.tension_inspector_scroll:
        ide.workspace.tension_inspector_scroll = clamped_scroll

    counter_field = widgets['counter_field']
    counter_active = active_field == 'tension_counter'
    counter_value = buffer if counter_active else ide.workspace.tension_counter_draft
    painter.field(
        counter_field,
        counter_value,
        active=counter_active,
        placeholder='Optional reason or principle to save as a Project Axiom…',
        cursor=cursor if counter_active else None,
    )

    hold_btn = widgets['hold_button']
    axiom_btn = widgets['save_axiom_button']
    spar_btn = widgets['spar_button']
    adopt_btn = widgets['adopt_button']
    can_adopt = spec.can_revise and not spec.archived and tension.has_proposal

    draw_modal_footer_nav(
        painter,
        widgets['prev_button'],
        widgets['next_button'],
        total=total,
        right_bound=hold_btn.left,
        hint_text='←→ step · ↑↓ scroll · Esc close',
        mouse_pos=mouse_pos,
    )

    draw_theme_button(
        painter,
        hold_btn,
        'Hold Ground',
        solid=False,
        hovered=mouse_pos is not None and hold_btn.collidepoint(mouse_pos),
    )
    draw_theme_button(
        painter,
        axiom_btn,
        'Hold + Axiom',
        solid=False,
        hovered=mouse_pos is not None and axiom_btn.collidepoint(mouse_pos),
    )
    draw_theme_button(
        painter,
        spar_btn,
        'Spar in Discover',
        solid=tension.is_open and not can_adopt,
        hovered=mouse_pos is not None and spar_btn.collidepoint(mouse_pos),
    )
    draw_theme_button(
        painter,
        adopt_btn,
        'Adopt',
        solid=can_adopt and tension.is_open,
        disabled=not can_adopt,
        hovered=can_adopt and mouse_pos is not None and adopt_btn.collidepoint(mouse_pos),
    )
