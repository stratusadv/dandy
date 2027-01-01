import math
from pathlib import Path

import pygame

from dandy_ide.domain.discover.links import IdeLink
from dandy_ide.domain.markdown import parse_markdown
from dandy_ide.domain.planning import Specification, SpecificationLibrary, WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_INLINE_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    SelectableDocumentGeometry,
    SelectableLineHit,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.layout.spec import wrap_criterion_text
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import (
    MeasuredMarkdown,
    draw_markdown,
    measure_markdown,
    selection_span_for_item,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.measure import measure_markdown_text
from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale
from dandy_ide.infrastructure.workspace_renderer.planning.rows import (
    ROW_CORNER_RADIUS,
    draw_detail_header,
    draw_ghost_button,
    draw_list_row_bg,
    draw_list_section_divider,
    draw_section_divider,
    draw_segmented_option,
    draw_status_dot,
    draw_theme_button,
)
from dandy_ide.infrastructure.workspace_renderer.planning.timing_ui import (
    draw_completion_summary_section,
    draw_timing_section,
    format_timing_pill_label,
)
from dandy_ide.infrastructure.workspace_renderer.spec.crucible_ui import draw_tension_banner
from dandy_ide.infrastructure.workspace_renderer.spec.execution_ui import (
    MeasuredPlansSection,
    draw_deviation_banner,
    draw_plans_section,
    draw_rollback_banner,
    draw_steering_bar,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import EDGE_STROKE_WIDTH, Painter


def _criteria_heading(specification: Specification, pulse_clock: float = 0.0) -> str:
    completed_count = len(specification.completed_criteria)
    total_count = len(specification.criteria)
    heading = f'CRITERIA ({completed_count} of {total_count} validated)'
    if specification.suggesting_criteria:
        heading += ' · suggesting...'
    elif specification.validating_criteria:
        dots = '.' * (((int(pulse_clock * 3) + 2) % 3) + 1)
        heading += f' · validating{dots}'
    return heading


def _draw_question_banner(
    painter: Painter,
    widgets: PanelWidgets,
    specification: Specification,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if 'question_banner' not in widgets or not specification.questions:
        return
    theme = painter.theme
    banner_rect: pygame.Rect = widgets['question_banner']
    action_rect: pygame.Rect = widgets['question_action']
    unanswered = specification.unanswered_question_count
    total = len(specification.questions)
    banner_hovered = mouse_pos is not None and banner_rect.collidepoint(mouse_pos)
    action_hovered = mouse_pos is not None and action_rect.collidepoint(mouse_pos)

    if unanswered > 0:
        accent_color = theme.warning
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=accent_color, fill=fill)
        icon_name = 'ui/question'
        q_key = painter.hint_key('spec_questions')
        q_suffix = f' — press {q_key} to answer' if q_key else ''
        label = f'{unanswered} unanswered question{"s" if unanswered != 1 else ""}{q_suffix}'
        btn_label = 'Answer'
        text_color = accent_color
    elif specification.asking_questions:
        accent_color = theme.accent
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=accent_color, fill=fill)
        icon_name = 'ui/question'
        label = 'Checking answers for follow-up questions...'
        btn_label = 'Review'
        text_color = accent_color
    else:
        accent_color = theme.color('status_complete')
        fill = theme.box if banner_hovered else theme.surface
        painter.box(banner_rect, border=theme.border_strong, fill=fill)
        icon_name = 'ui/check'
        q_key = painter.hint_key('spec_questions')
        q_suffix = f' — press {q_key} to review' if q_key else ''
        label = f'{total} spec decision{"s" if total != 1 else ""} recorded{q_suffix}'
        btn_label = 'Review'
        text_color = theme.muted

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
    draw_theme_button(painter, action_rect, btn_label, solid=unanswered > 0, hovered=action_hovered)


def _draw_spec_row(
    painter: Painter,
    row_rect: pygame.Rect,
    specification: Specification,
    *,
    selected: bool,
    focused: bool,
    hovered: bool,
    accent: tuple[int, int, int],
    right_limit: int | None = None,
    target_card_width: int | None = None,
) -> None:
    theme = painter.theme
    status_color = theme.status(specification.status.value)
    archived_color = theme.color('status_archived')
    is_archived = specification.archived

    draw_list_row_bg(
        painter,
        row_rect,
        selected=selected,
        focused=focused,
        hovered=hovered,
        accent=archived_color if is_archived else accent,
    )

    pad_left = painter.scaled_pixels(7)
    pad_right = painter.scaled_pixels(6)
    pad_top = painter.scaled_pixels(4)

    text_left = row_rect.left + pad_left
    title_right_edge = row_rect.right - pad_right
    meta_right_edge = right_limit if right_limit is not None else title_right_edge
    content_width = max(16, title_right_edge - text_left)
    target_content_width = (
        max(content_width, target_card_width - pad_left - pad_right)
        if target_card_width is not None
        else None
    )
    target_meta_width = (
        max(
            16,
            meta_right_edge - text_left,
            target_card_width - pad_left - (row_rect.right - meta_right_edge),
        )
        if target_card_width is not None
        else None
    )

    title_h = painter.scaled_pixels(17)
    title_rect = pygame.Rect(text_left, row_rect.top + pad_top, content_width, title_h)
    title_color = theme.muted if is_archived else theme.text
    painter.clipped(
        specification.title,
        title_rect,
        title_color,
        small=True,
        pad=0,
        fit_width=target_content_width,
    )

    meta_h = painter.scaled_pixels(15)
    meta_y = title_rect.bottom + painter.scaled_pixels(1)
    meta_rect = pygame.Rect(text_left, meta_y, max(10, meta_right_edge - text_left), meta_h)
    plan_count = len(specification.plans) if is_archived else len(specification.active_plans)
    if is_archived:
        meta_text = 'Archived · Quick' if specification.is_quick else f'Archived · {plan_count}P'
        meta_color = archived_color
    elif specification.classifying:
        meta_text = 'Classifying…'
        meta_color = accent
    elif specification.zero_state_working:
        meta_text = 'Analyzing…'
        meta_color = accent
    elif specification.asking_questions:
        meta_text = 'Asking…'
        meta_color = accent
    elif specification.suggesting_criteria:
        meta_text = 'Criteria…'
        meta_color = accent
    elif specification.validating_criteria:
        meta_text = 'Validating…'
        meta_color = accent
    elif specification.generating_plans:
        meta_text = 'Drafting plans…'
        meta_color = accent
    elif specification.has_unanswered_questions:
        q_count = specification.unanswered_question_count
        quick_suffix = ' · Quick' if specification.is_quick else ''
        meta_text = f'{specification.status.label} · ? {q_count}Q{quick_suffix}'
        meta_color = theme.color('status_attention')
    elif specification.unacknowledged_deviation_count > 0:
        dev_count = specification.unacknowledged_deviation_count
        quick_suffix = ' · Quick' if specification.is_quick else ''
        meta_text = f'{specification.status.label} · {dev_count} dev{quick_suffix}'
        meta_color = theme.color('status_attention')
    elif specification.is_quick:
        meta_text = f'{specification.status.label} · Quick'
        meta_color = (
            status_color
            if specification.status.value
            in ('complete', 'in_progress', 'attention', 'approved', 'errored', 'halted')
            else theme.muted
        )
    else:
        zero_marker = ' ✓' if specification.zero_state_ready else ''
        meta_text = f'{specification.status.label} · {len(specification.criteria)}C · {plan_count}P{zero_marker}'
        meta_color = (
            status_color
            if specification.status.value
            in ('complete', 'in_progress', 'attention', 'errored', 'halted')
            else theme.muted
        )
    duration_label = format_timing_pill_label(specification.timing)
    if duration_label and not is_archived:
        meta_text = f'{meta_text} · {duration_label}'
    painter.clipped(
        meta_text,
        meta_rect,
        meta_color,
        small=True,
        pad=0,
        fit_width=target_meta_width,
        font=painter.hint_font,
    )


def _draw_compact(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: SpecificationLibrary,
    accent: tuple[int, int, int],
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, panel_rect)
    active_specs = library.active_specs

    compact_rows: list[tuple[str, pygame.Rect]] = widgets.get('compact_rows', [])
    if not compact_rows:
        painter.centered('No specs', widgets['compact_area'], theme.muted, small=True)
        return

    compact_divider_y = widgets.get('compact_divider_y')
    if isinstance(compact_divider_y, int):
        compact_area: pygame.Rect = widgets['compact_area']
        pygame.draw.line(
            painter.surface,
            theme.border,
            (compact_area.left + painter.scaled_pixels(4), compact_divider_y),
            (compact_area.right - painter.scaled_pixels(4), compact_divider_y),
            1,
        )

    selected_id = library.selected_spec.id if library.selected_spec else None
    specs_by_id = {spec.id: spec for spec in active_specs}
    hovered_compact_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in compact_rows])
    for row_idx, (spec_id, row_rect) in enumerate(compact_rows):
        spec = specs_by_id.get(spec_id)
        if spec is None:
            continue
        is_selected = spec.id == selected_id
        is_hovered = row_idx == hovered_compact_idx
        draw_list_row_bg(
            painter,
            row_rect,
            selected=is_selected,
            focused=False,
            hovered=is_hovered,
            accent=accent,
        )
        dot_x = row_rect.left + painter.scaled_pixels(8)
        draw_status_dot(painter, (dot_x, row_rect.centery), spec.status)
        title_left = dot_x + painter.scaled_pixels(9)
        title_rect = pygame.Rect(
            title_left,
            row_rect.top,
            max(10, row_rect.right - title_left - painter.scaled_pixels(4)),
            row_rect.height,
        )
        painter.clipped(
            spec.title,
            title_rect,
            theme.text if is_selected or is_hovered else theme.muted,
            small=True,
            pad=0,
        )


def _draw_spec_list(
    painter: Painter,
    container: pygame.Rect,
    widgets: PanelWidgets,
    library: SpecificationLibrary,
    *,
    focused: bool,
    accent: tuple[int, int, int],
    show_archived: bool,
    list_scroll: int,
    mouse_pos: tuple[int, int] | None,
) -> None:
    theme = painter.theme
    visible_specs = library.visible_specs(include_archived=show_archived)
    if not visible_specs:
        empty_label = (
            'No matching specs'
            if library.search_query.strip()
            else (
                'All specs archived'
                if library.archived_spec_count > 0 and not show_archived
                else 'No specs yet'
            )
        )
        painter.centered(empty_label, container, theme.muted, small=True)
        return

    for label, divider_rect in widgets.get('section_dividers', []):
        draw_list_section_divider(painter, label, divider_rect)

    specs_by_id = {spec.id: spec for spec in visible_specs}
    selected_id = library.selected_spec.id if library.selected_spec else None
    target_card_width = widgets.get('target_card_width')
    spec_rows = widgets.get('spec_rows')
    if spec_rows is not None:
        open_positions: dict[str, int] = {}
        pos = 0
        for spec in visible_specs:
            if not spec.archived and spec.status != WorkStatus.COMPLETE:
                pos += 1
                open_positions[spec.id] = pos
        open_count = pos
        hovered_spec_idx = hovered_vertical_row_index(
            mouse_pos, [r for _id, r, _p, _d in spec_rows]
        )
        for row_idx, (spec_id, row_rect, promote_rect, demote_rect) in enumerate(spec_rows):
            specification = specs_by_id.get(spec_id)
            if specification is None:
                continue
            is_selected = specification.id == selected_id
            is_hovered = row_idx == hovered_spec_idx
            position_index = open_positions.get(specification.id)
            show_reorder = (
                position_index is not None and open_count > 1 and (is_selected or is_hovered)
            )
            right_limit = promote_rect.left - painter.scaled_pixels(4) if show_reorder else None
            _draw_spec_row(
                painter,
                row_rect,
                specification,
                selected=is_selected,
                focused=focused and is_selected,
                hovered=is_hovered,
                accent=accent,
                right_limit=right_limit,
                target_card_width=target_card_width,
            )
            if show_reorder:
                promote_disabled = position_index == 1
                demote_disabled = position_index == open_count
                p_hot = mouse_pos is not None and promote_rect.collidepoint(mouse_pos)
                d_hot = mouse_pos is not None and demote_rect.collidepoint(mouse_pos)
                draw_ghost_button(
                    painter,
                    promote_rect,
                    '↑',
                    color=theme.text if p_hot else theme.muted,
                    hovered=p_hot,
                    disabled=promote_disabled,
                )
                draw_ghost_button(
                    painter,
                    demote_rect,
                    '↓',
                    color=theme.text if d_hot else theme.muted,
                    hovered=d_hot,
                    disabled=demote_disabled,
                )
    else:
        cards = widgets.get('cards', [])
        hovered_card_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in cards])
        for row_idx, (spec_id, row_rect) in enumerate(cards):
            specification = specs_by_id.get(spec_id)
            if specification is None:
                continue
            is_selected = specification.id == selected_id
            is_hovered = row_idx == hovered_card_idx
            _draw_spec_row(
                painter,
                row_rect,
                specification,
                selected=is_selected,
                focused=focused and is_selected,
                hovered=is_hovered,
                accent=accent,
                target_card_width=target_card_width,
            )

    list_area: pygame.Rect | None = widgets.get('list_area')
    list_total = int(widgets.get('list_total', 0))
    list_capacity = int(widgets.get('list_capacity', 0))
    if list_area is not None and list_capacity > 0 and list_total > list_capacity:
        hot = mouse_pos is not None and container.collidepoint(mouse_pos)
        painter._draw_vertical_scrollbar(
            list_area,
            list_total,
            list_capacity,
            list_scroll,
            thumb_color=painter.theme.accent if hot else None,
            scroll_target='spec_list',
        )


def _display_image_label(image_path: str) -> str:
    name = Path(image_path).name
    if '__' in name:
        prefix, remainder = name.split('__', 1)
        if len(prefix) == 15 and prefix[8:9] == 'T' and remainder:
            return remainder
    return name or image_path


def _draw_spec_image_chip(
    painter: Painter,
    chip_rect: pygame.Rect,
    label: str,
    *,
    hovered: bool,
    accent: tuple[int, int, int],
    removable: bool = False,
    remove_hovered: bool = False,
    icon_name: str = 'ui/image',
) -> pygame.Rect | None:
    theme = painter.theme
    radius = painter.scaled_pixels(4)
    pygame.draw.rect(
        painter.surface,
        theme.selected_row if hovered else theme.surface,
        chip_rect,
        border_radius=radius,
    )
    pygame.draw.rect(
        painter.surface,
        accent if hovered else theme.border,
        chip_rect,
        width=1,
        border_radius=radius,
    )
    icon_size = painter.scaled_pixels(12)
    icon_center = (chip_rect.left + painter.scaled_pixels(6) + icon_size // 2, chip_rect.centery)
    painter.icon(icon_name, icon_center, icon_size, accent if hovered else theme.icon)
    text_left = chip_rect.left + painter.scaled_pixels(10) + icon_size
    remove_rect: pygame.Rect | None = None
    text_right = chip_rect.right - painter.scaled_pixels(6)
    if removable:
        rm_size = painter.scaled_pixels(16)
        remove_rect = pygame.Rect(
            chip_rect.right - rm_size - painter.scaled_pixels(3),
            chip_rect.centery - rm_size // 2,
            rm_size,
            rm_size,
        )
        text_right = remove_rect.left - painter.scaled_pixels(2)
        painter.centered(
            '×', remove_rect, theme.text if remove_hovered else theme.muted, small=True
        )
    painter.clipped(
        label,
        pygame.Rect(text_left, chip_rect.top, max(10, text_right - text_left), chip_rect.height),
        accent if hovered else theme.text,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    return remove_rect


def _draw_spec_images_section(
    painter: Painter,
    widgets: PanelWidgets,
    selected: Specification,
    *,
    mouse_pos: tuple[int, int] | None,
    accent: tuple[int, int, int],
    inner_x: int,
    inner_right: int,
    clip_rect: pygame.Rect,
    link_buttons: list[tuple[IdeLink, pygame.Rect]],
) -> None:
    if 'spec_images_box' not in widgets or not (selected.image_paths or selected.file_paths):
        return
    theme = painter.theme
    if 'divider_spec_images_y' in widgets:
        draw_section_divider(painter, inner_x, inner_right, widgets['divider_spec_images_y'])
    if selected.image_paths and selected.file_paths:
        section_title = 'ATTACHMENTS'
    elif selected.file_paths:
        section_title = 'ATTACHED FILES'
    else:
        section_title = 'ATTACHED IMAGES'
    painter.clipped(
        section_title,
        widgets['spec_images_header'],
        theme.muted,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    box: pygame.Rect = widgets['spec_images_box']
    chip_h = painter.scaled_pixels(24)
    chip_gap = painter.scaled_pixels(6)
    chip_x = box.left
    chip_y = box.centery - chip_h // 2
    entries: list[tuple[str, str]] = [('ui/image', path) for path in selected.image_paths] + [
        ('files/text', path) for path in selected.file_paths
    ]
    for icon_name, attachment_path in entries:
        label = _display_image_label(attachment_path)
        chip_w = min(
            max(painter.scaled_pixels(64), box.right - chip_x),
            painter.glyphs(painter.hint_font, label, theme.text).get_width()
            + painter.scaled_pixels(30),
        )
        if chip_x + painter.scaled_pixels(48) > box.right:
            break
        chip_rect = pygame.Rect(chip_x, chip_y, chip_w, chip_h)
        hovered = (
            mouse_pos is not None
            and chip_rect.collidepoint(mouse_pos)
            and clip_rect.collidepoint(mouse_pos)
        )
        _draw_spec_image_chip(
            painter, chip_rect, label, hovered=hovered, accent=accent, icon_name=icon_name
        )
        if chip_rect.colliderect(clip_rect):
            link_buttons.append(
                (
                    IdeLink(label=label, kind='file', target=attachment_path),
                    chip_rect.clip(clip_rect),
                )
            )
        chip_x = chip_rect.right + chip_gap


def _draw_discovery_context_section(
    painter: Painter,
    widgets: PanelWidgets,
    selected: Specification,
    *,
    active_field: str | None,
    buffer: str,
    cursor: int | None,
    mouse_pos: tuple[int, int] | None,
    accent: tuple[int, int, int],
    inner_x: int,
    inner_right: int,
    clip_rect: pygame.Rect,
    link_buttons: list[tuple[IdeLink, pygame.Rect]],
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]],
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]],
    selection_item_id: str | None = None,
    selection_span: tuple[int, int] | None = None,
    selection_collector: list[SelectableLineHit] | None = None,
) -> None:
    if 'context_box' not in widgets:
        return
    theme = painter.theme
    in_viewport = mouse_pos is not None and clip_rect.collidepoint(mouse_pos)
    if 'divider_criteria_context_y' in widgets:
        draw_section_divider(painter, inner_x, inner_right, widgets['divider_criteria_context_y'])

    ctx_box: pygame.Rect = widgets['context_box']
    ctx_header: pygame.Rect = widgets['context_header']
    ctx_active = active_field == 'spec_edit_context'
    ctx_hovered = in_viewport and mouse_pos is not None and ctx_box.collidepoint(mouse_pos)
    source_btn: pygame.Rect | None = widgets.get('source_chat_btn')
    ctx_label_right = (
        source_btn.left - painter.scaled_pixels(6) if source_btn is not None else ctx_header.right
    )
    if selected.context.strip() and not ctx_active:
        copy_sz = max(14, min(ctx_header.height, painter.scaled_pixels(18)))
        ctx_copy_rect = pygame.Rect(
            ctx_label_right - copy_sz, ctx_header.centery - copy_sz // 2, copy_sz, copy_sz
        )
        if ctx_copy_rect.left > ctx_header.left + painter.scaled_pixels(50):
            painter.copy_button(
                ctx_copy_rect,
                selected.context,
                'Copied discovery context',
                scope='spec',
                mouse_pos=mouse_pos,
                accent=accent,
                clip_rect=clip_rect,
                icon_px=11,
            )
            ctx_label_right = ctx_copy_rect.left - painter.scaled_pixels(4)
    painter.clipped(
        'DISCOVERY CONTEXT',
        pygame.Rect(
            ctx_header.left,
            ctx_header.top,
            max(10, ctx_label_right - ctx_header.left),
            ctx_header.height,
        ),
        accent if ctx_active else theme.muted,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    if source_btn is not None:
        src_hovered = in_viewport and mouse_pos is not None and source_btn.collidepoint(mouse_pos)
        src_label = '' if source_btn.width < painter.scaled_pixels(64) else 'Open Chat'
        if src_label:
            draw_theme_button(
                painter,
                source_btn,
                src_label,
                solid=False,
                hovered=src_hovered,
                icon_name='panels/discover',
            )
        else:
            draw_ghost_button(
                painter,
                source_btn,
                '',
                color=theme.icon_active if src_hovered else theme.icon,
                hovered=src_hovered,
                icon_name='panels/discover',
            )
    if ctx_active:
        painter.wrapped_field(
            ctx_box,
            buffer,
            active=True,
            placeholder='Notes, agreed approach, target files, or constraints...',
            cursor=cursor,
        )
    elif selected.context.strip():
        if ctx_box.bottom >= clip_rect.top and ctx_box.top <= clip_rect.bottom:
            if ctx_hovered and not selected.archived:
                pygame.draw.rect(
                    painter.surface,
                    theme.surface,
                    ctx_box.inflate(painter.scaled_pixels(8), painter.scaled_pixels(2)),
                    border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
                )
            ctx_width = int(widgets.get('target_inner_width', ctx_box.width))
            measured_ctx = widgets.get('context_markdown')
            if not isinstance(measured_ctx, MeasuredMarkdown):
                measured_ctx = measure_markdown(
                    painter, parse_markdown(selected.context), ctx_width
                )
            draw_markdown(
                painter,
                measured_ctx,
                ctx_box.left,
                ctx_box.top,
                ctx_width,
                clip_rect,
                base_color=theme.muted if selected.archived else theme.text,
                link_buttons=link_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
                mouse_pos=mouse_pos,
                copy_scope='spec',
                selection_item_id=selection_item_id,
                selection_span=selection_span,
                selection_collector=selection_collector,
            )
    else:
        painter.centered(
            'Click to add discovery notes or implementation context',
            ctx_box,
            theme.muted,
            small=True,
        )


def draw(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: SpecificationLibrary,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    pulse_clock: float = 0.0,
    show_archived: bool = False,
    list_scroll: int = 0,
    detail_scroll: int = 0,
    focus_area: str = 'list',
    mouse_pos: tuple[int, int] | None = None,
    spec_draft_name: str = '',
    spec_draft_end_state: str = '',
    spec_create_mode: str = 'auto',
    pending_spec_images: tuple[str, ...] = (),
    pending_spec_files: tuple[str, ...] = (),
    plans_expanded: bool = False,
    agent_running: bool = False,
    timing_expanded: bool = False,
) -> None:
    view_state: PanelViewState = widgets['view_state']
    theme = painter.theme
    accent = theme.accent

    if view_state == PanelViewState.COMPACT:
        _draw_compact(painter, panel_rect, widgets, library, accent, mouse_pos=mouse_pos)
        return

    if view_state == PanelViewState.INFO:
        pygame.draw.rect(painter.surface, theme.surface, panel_rect)
        visible_specs = library.visible_specs(include_archived=show_archived)
        if not visible_specs:
            empty_label = (
                'All specs archived'
                if library.archived_spec_count > 0 and not show_archived
                else 'No specs yet'
            )
            painter.centered(empty_label, panel_rect, theme.muted, small=True)
            return
        _draw_spec_list(
            painter,
            panel_rect,
            widgets,
            library,
            focused=False,
            accent=accent,
            show_archived=show_archived,
            list_scroll=list_scroll,
            mouse_pos=mouse_pos,
        )
        return

    list_pane: pygame.Rect = widgets['list_pane']
    detail_pane: pygame.Rect = widgets['detail_pane']
    pygame.draw.rect(painter.surface, theme.surface, list_pane)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (list_pane.right, list_pane.top),
        (list_pane.right, list_pane.bottom),
        1,
    )
    pygame.draw.rect(painter.surface, theme.background, detail_pane)

    list_focused = focus_area != 'detail' and active_field is None
    _draw_spec_list(
        painter,
        list_pane,
        widgets,
        library,
        focused=list_focused,
        accent=accent,
        show_archived=show_archived,
        list_scroll=list_scroll,
        mouse_pos=mouse_pos,
    )

    detail_header: pygame.Rect = widgets['detail_header']
    detail_focused = focus_area == 'detail' and active_field is None

    if 'end_state_field' in widgets:
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        painter.clipped('New Specification', detail_header, theme.text, small=True, pad=12)
        field_rect: pygame.Rect = widgets['end_state_field']
        new_end_header: pygame.Rect = widgets['new_end_state_header']
        painter.clipped(
            'WHAT DO YOU WANT TO CHANGE OR ACHIEVE?',
            new_end_header,
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        end_active = active_field == 'spec_end_state'
        painter.wrapped_field(
            field_rect,
            buffer if end_active else spec_draft_end_state,
            active=end_active,
            placeholder=(
                'Describe a change, goal, bug fix, or idea. Dandy will shape it '
                'into a clear end state...'
            ),
            cursor=cursor if end_active else None,
        )
        name_rect: pygame.Rect = widgets['spec_name_field']
        new_name_header: pygame.Rect = widgets['new_spec_name_header']
        painter.clipped(
            f'NAME (optional · {painter.hint_key("field_next_field")})'
            if painter.hint_key('field_next_field')
            else 'NAME (optional)',
            new_name_header,
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        name_active = active_field == 'spec_new_name'
        painter.field(
            name_rect,
            buffer if name_active else spec_draft_name,
            active=name_active,
            placeholder='Leave blank for AI-generated spec name...',
            cursor=cursor if name_active else None,
        )
        images_header: pygame.Rect | None = widgets.get('new_spec_images_header')
        if images_header is not None:
            painter.clipped(
                'ATTACHMENTS (optional · attach, drop, or paste)',
                images_header,
                theme.muted,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
        remove_spec_buttons: list[tuple[int, pygame.Rect]] = []
        remove_spec_file_buttons: list[tuple[int, pygame.Rect]] = []
        widgets['remove_spec_image_buttons'] = remove_spec_buttons
        widgets['remove_spec_file_buttons'] = remove_spec_file_buttons
        attach_spec_rect: pygame.Rect | None = widgets.get('attach_spec_image')
        if attach_spec_rect is not None:
            attach_hovered = mouse_pos is not None and attach_spec_rect.collidepoint(mouse_pos)
            painter.box(
                attach_spec_rect,
                border=accent if attach_hovered else theme.border_strong,
                fill=theme.selected_row if attach_hovered else theme.surface,
                radius=painter.scaled_pixels(4),
            )
            icon_sz = painter.scaled_pixels(13)
            icon_cx = attach_spec_rect.left + painter.scaled_pixels(10) + icon_sz // 2
            painter.icon(
                'ui/paperclip',
                (icon_cx, attach_spec_rect.centery),
                icon_sz,
                accent if attach_hovered else theme.icon,
            )
            text_left = icon_cx + icon_sz // 2 + painter.scaled_pixels(6)
            painter.clipped(
                'Attach Files',
                pygame.Rect(
                    text_left,
                    attach_spec_rect.top,
                    max(10, attach_spec_rect.right - text_left - painter.scaled_pixels(6)),
                    attach_spec_rect.height,
                ),
                accent if attach_hovered else theme.text,
                small=True,
                pad=0,
            )
        pending_bar: pygame.Rect | None = widgets.get('spec_pending_image_bar')
        pending_entries: list[tuple[str, int, str]] = [
            ('image', img_index, image_path)
            for img_index, image_path in enumerate(pending_spec_images)
        ] + [
            ('file', file_index, file_path)
            for file_index, file_path in enumerate(pending_spec_files)
        ]
        if pending_bar is not None and pending_entries:
            chip_gap = painter.scaled_pixels(6)
            chip_h = min(pending_bar.height, painter.scaled_pixels(26))
            chip_y = pending_bar.centery - chip_h // 2
            chip_x = pending_bar.left
            total_pending = len(pending_entries)
            shown_count = 0
            for entry_idx, (entry_kind, item_index, item_path) in enumerate(pending_entries):
                label = _display_image_label(item_path)
                reserve_overflow = painter.scaled_pixels(34) if entry_idx < total_pending - 1 else 0
                available_w = pending_bar.right - reserve_overflow - chip_x
                if available_w < painter.scaled_pixels(54):
                    break
                chip_w = min(
                    available_w,
                    painter.glyphs(painter.hint_font, label, theme.text).get_width()
                    + painter.scaled_pixels(48),
                )
                chip_rect = pygame.Rect(chip_x, chip_y, chip_w, chip_h)
                rm_probe = pygame.Rect(
                    chip_rect.right - painter.scaled_pixels(19),
                    chip_rect.top,
                    painter.scaled_pixels(19),
                    chip_rect.height,
                )
                rm_hovered = mouse_pos is not None and rm_probe.collidepoint(mouse_pos)
                chip_hovered = (
                    mouse_pos is not None and chip_rect.collidepoint(mouse_pos) and not rm_hovered
                )
                remove_rect = _draw_spec_image_chip(
                    painter,
                    chip_rect,
                    label,
                    hovered=chip_hovered,
                    accent=accent,
                    removable=True,
                    remove_hovered=rm_hovered,
                    icon_name='ui/image' if entry_kind == 'image' else 'files/text',
                )
                if remove_rect is not None:
                    if entry_kind == 'image':
                        remove_spec_buttons.append((item_index, remove_rect))
                    else:
                        remove_spec_file_buttons.append((item_index, remove_rect))
                chip_x = chip_rect.right + chip_gap
                shown_count += 1
            overflow = total_pending - shown_count
            if overflow > 0 and chip_x < pending_bar.right - painter.scaled_pixels(16):
                painter.clipped(
                    f'+{overflow}',
                    pygame.Rect(chip_x, chip_y, pending_bar.right - chip_x, chip_h),
                    theme.muted,
                    small=True,
                    pad=4,
                    font=painter.hint_font,
                )
        submit_rect: pygame.Rect = widgets['submit_spec']
        draw_theme_button(
            painter,
            submit_rect,
            'Create Spec',
            solid=True,
            hovered=mouse_pos is not None and submit_rect.collidepoint(mouse_pos),
        )
        mode_switch: pygame.Rect | None = widgets.get('spec_mode_switch')
        if mode_switch is not None:
            draw_segmented_option(
                painter,
                mode_switch,
                (
                    ('auto', 'Auto', widgets['spec_mode_auto']),
                    ('quick', 'Quick', widgets['spec_mode_quick']),
                    ('full', 'Full', widgets['spec_mode_full']),
                ),
                spec_create_mode,
                mouse_pos=mouse_pos,
            )
        hint_y = widgets['submit_spec'].bottom + painter.scaled_pixels(10)
        if spec_create_mode == 'quick':
            hint_text = 'Quick skips triage & zero state and auto-approves (5s countdown).'
        elif spec_create_mode == 'full':
            hint_text = 'Dandy converts your input into an end state & gathers Zero State.'
        else:
            hint_text = 'Dandy converts your input into an end state & triages Quick vs Full.'
        painter.clipped(
            hint_text,
            pygame.Rect(field_rect.left, hint_y, field_rect.width, painter.scaled_pixels(18)),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        return

    if widgets.get('all_archived'):
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        painter.clipped('Specifications', detail_header, theme.muted, small=True, pad=12)
        body_rect = pygame.Rect(
            detail_pane.left,
            detail_header.bottom,
            detail_pane.width,
            max(0, detail_pane.bottom - detail_header.bottom),
        )
        archived_key = painter.hint_key('toggle_archived')
        archived_msg = (
            f'All specs archived · press {archived_key} or archive icon to view & restore'
            if archived_key
            else 'All specs archived · click archive icon to view & restore'
        )
        painter.centered(archived_msg, body_rect, theme.muted, small=True)
        return

    selected = library.selected_spec
    if selected is None or (selected.archived and not show_archived):
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        return

    draw_detail_header(painter, detail_header, focused=detail_focused, accent=accent)

    name_rect = widgets['edit_spec_name']
    name_active = active_field == 'spec_edit_name'
    if name_active:
        painter.field(
            name_rect, buffer, active=True, placeholder='Specification name...', cursor=cursor
        )
    else:
        name_hovered = (
            not selected.archived and mouse_pos is not None and name_rect.collidepoint(mouse_pos)
        )
        if name_hovered:
            pygame.draw.rect(
                painter.surface,
                theme.box,
                name_rect.inflate(painter.scaled_pixels(6), 0),
                border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
            )
        display_title = selected.title
        title_color = theme.muted if selected.archived else theme.text
        painter.clipped(display_title, name_rect, title_color, small=True, pad=0)

    if 'quick_badge' in widgets:
        painter.pill(widgets['quick_badge'], 'Quick', accent)

    if 'status_btn' in widgets:
        status_rect: pygame.Rect = widgets['status_btn']
        if selected.validating_criteria:
            painter.pill(status_rect, 'Validating', accent)
        elif selected.is_verifying_plan:
            dots = '.' * ((int(pulse_clock * 2.5) % 3) + 1)
            painter.pill(status_rect, f'Verifying{dots}', accent)
        elif selected.generating_plans:
            dots = '.' * ((int(pulse_clock * 2.5) % 3) + 1)
            painter.pill(status_rect, f'Drafting{dots}', accent)
        else:
            status_color = theme.status(selected.status.value)
            painter.pill(status_rect, selected.status.label, status_color)

    if 'halt_agent' in widgets:
        halt_rect: pygame.Rect = widgets['halt_agent']
        halt_hovered = mouse_pos is not None and halt_rect.collidepoint(mouse_pos)
        draw_theme_button(painter, halt_rect, 'Halt', solid=False, hovered=halt_hovered)

    if 'cancel_approval_btn' in widgets:
        cancel_rect: pygame.Rect = widgets['cancel_approval_btn']
        cancel_hovered = mouse_pos is not None and cancel_rect.collidepoint(mouse_pos)
        seconds = max(1, math.ceil(selected.active_countdown_seconds))
        draw_theme_button(
            painter, cancel_rect, f'Cancel ({seconds}s)', solid=False, hovered=cancel_hovered
        )

    if 'approve_btn' in widgets:
        approve_rect: pygame.Rect = widgets['approve_btn']
        approve_hovered = mouse_pos is not None and approve_rect.collidepoint(mouse_pos)
        approve_label = (
            'Resume' if selected.status in (WorkStatus.HALTED, WorkStatus.ERRORED) else 'Approve'
        )
        draw_theme_button(painter, approve_rect, approve_label, solid=True, hovered=approve_hovered)

    if 'convert_to_full' in widgets:
        conv_rect: pygame.Rect = widgets['convert_to_full']
        conv_hovered = mouse_pos is not None and conv_rect.collidepoint(mouse_pos)
        conv_label = (
            'Convert to Full' if conv_rect.width >= painter.scaled_pixels(98) else 'To Full'
        )
        draw_theme_button(painter, conv_rect, conv_label, solid=False, hovered=conv_hovered)

    if 'ask_questions' in widgets:
        ask_rect: pygame.Rect = widgets['ask_questions']
        ask_hovered = mouse_pos is not None and ask_rect.collidepoint(mouse_pos)
        ask_color = (
            accent
            if (selected.has_unanswered_questions or selected.asking_questions)
            else (theme.icon_active if ask_hovered else theme.icon)
        )
        draw_ghost_button(
            painter, ask_rect, '', color=ask_color, hovered=ask_hovered, icon_name='ui/question'
        )

    if 'remake_btn' in widgets:
        rm_rect: pygame.Rect = widgets['remake_btn']
        rm_hovered = mouse_pos is not None and rm_rect.collidepoint(mouse_pos)
        draw_theme_button(painter, rm_rect, 'Remake', solid=False, hovered=rm_hovered)

    if 'archive_btn' in widgets:
        arch_rect: pygame.Rect = widgets['archive_btn']
        arch_hovered = mouse_pos is not None and arch_rect.collidepoint(mouse_pos)
        if selected.archived:
            draw_theme_button(
                painter,
                arch_rect,
                'Restore',
                solid=True,
                hovered=arch_hovered,
                icon_name='ui/unarchive',
            )
        else:
            draw_ghost_button(
                painter,
                arch_rect,
                '',
                color=theme.icon_active if arch_hovered else theme.icon,
                hovered=arch_hovered,
                icon_name='ui/archive',
            )

    inner_x = detail_pane.left + painter.scaled_pixels(12)
    detail_viewport: pygame.Rect = widgets['detail_viewport']
    detail_total = int(widgets.get('detail_total', 0))
    detail_capacity = int(widgets.get('detail_capacity', 0))
    effective_detail_scroll = int(widgets.get('detail_scroll', detail_scroll))
    has_detail_scrollbar = detail_capacity > 0 and detail_total > detail_capacity
    inner_right = (
        detail_pane.right
        - painter.scaled_pixels(12)
        - (painter.scaled_pixels(10) if has_detail_scrollbar else 0)
    )
    in_viewport = mouse_pos is not None and detail_viewport.collidepoint(mouse_pos)

    link_buttons: list[tuple[IdeLink, pygame.Rect]] = []
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]] = []
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]] = []
    widgets['link_buttons'] = link_buttons
    widgets['diagram_toggle_buttons'] = diagram_toggle_buttons
    widgets['diagram_expand_buttons'] = diagram_expand_buttons

    previous_clip = painter.surface.get_clip()
    effective_clip = (
        previous_clip.clip(detail_viewport) if previous_clip is not None else detail_viewport
    )
    target_inner_width_default = int(
        widgets.get('target_inner_width', max(40, inner_right - inner_x))
    )
    spec_ordered_items: list[tuple[str, str]] = []
    if 'completion_summary_box' in widgets and selected.completion_summary.strip():
        cached_summary_md = widgets.get('completion_summary_markdown')
        if not isinstance(cached_summary_md, MeasuredMarkdown):
            cached_summary_md = measure_markdown_text(
                painter, selected.completion_summary, target_inner_width_default
            )
            widgets['completion_summary_markdown'] = cached_summary_md
        spec_ordered_items.append(('spec:completion_summary', cached_summary_md.plain_text))
    if active_field != 'spec_edit_end_state' and selected.end_state.strip():
        cached_end_md = widgets.get('end_state_markdown')
        if not isinstance(cached_end_md, MeasuredMarkdown):
            cached_end_md = measure_markdown_text(
                painter, selected.end_state, target_inner_width_default
            )
            widgets['end_state_markdown'] = cached_end_md
        spec_ordered_items.append(('spec:end_state', cached_end_md.plain_text))
    if selected.zero_state:
        cached_zero_md = widgets.get('zero_state_markdown')
        if not isinstance(cached_zero_md, MeasuredMarkdown):
            facts_md = '\n'.join(f'- {fact}' for fact in selected.zero_state)
            cached_zero_md = measure_markdown_text(painter, facts_md, target_inner_width_default)
            widgets['zero_state_markdown'] = cached_zero_md
        spec_ordered_items.append(('spec:zero_state', cached_zero_md.plain_text))
    criteria_md_all = widgets.get('criteria_markdown', {})
    for crit_index, crit_text in enumerate(selected.criteria):
        cached_crit_md = criteria_md_all.get(crit_index)
        spec_ordered_items.append(
            (
                f'spec:criterion:{crit_index}',
                cached_crit_md.plain_text
                if isinstance(cached_crit_md, MeasuredMarkdown)
                else crit_text,
            )
        )
    if active_field != 'spec_edit_context' and selected.context.strip():
        cached_ctx_md = widgets.get('context_markdown')
        if not isinstance(cached_ctx_md, MeasuredMarkdown):
            cached_ctx_md = measure_markdown_text(
                painter, selected.context, target_inner_width_default
            )
            widgets['context_markdown'] = cached_ctx_md
        spec_ordered_items.append(('spec:context', cached_ctx_md.plain_text))
    spec_item_order = {
        item_id: order_index for order_index, (item_id, _text) in enumerate(spec_ordered_items)
    }
    spec_selectable_lines: list[SelectableLineHit] = []
    painter.surface.set_clip(effective_clip)
    try:
        if (
            'completion_summary_header' in widgets
            and 'completion_summary_box' in widgets
            and selected.completion_summary.strip()
        ):
            cached_summary_md = widgets.get('completion_summary_markdown')
            summary_md_val = (
                cached_summary_md if isinstance(cached_summary_md, MeasuredMarkdown) else None
            )
            draw_completion_summary_section(
                painter,
                widgets['completion_summary_header'],
                widgets['completion_summary_box'],
                summary_text=selected.completion_summary,
                measured_md=summary_md_val,
                target_width=target_inner_width_default,
                archived=selected.archived,
                mouse_pos=mouse_pos,
                accent=accent,
                clip_rect=effective_clip,
                in_viewport=in_viewport,
                link_buttons=link_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
                selection_item_id='spec:completion_summary',
                selection_span=selection_span_for_item(
                    painter,
                    'spec',
                    selected.id,
                    'spec:completion_summary',
                    len(
                        summary_md_val.plain_text
                        if summary_md_val is not None
                        else selected.completion_summary
                    ),
                    spec_item_order,
                ),
                selection_collector=spec_selectable_lines,
            )
            if 'divider_summary_end_y' in widgets:
                draw_section_divider(
                    painter, inner_x, inner_right, widgets['divider_summary_end_y']
                )

        end_box: pygame.Rect = widgets['end_state_box']
        end_active = active_field == 'spec_edit_end_state'
        end_hovered = in_viewport and mouse_pos is not None and end_box.collidepoint(mouse_pos)
        if selected.classifying:
            end_heading = 'YOUR INPUT'
        elif selected.is_quick:
            end_heading = 'REQUEST'
        elif selected.can_revise:
            end_heading = 'END STATE'
        elif selected.plans and not selected.archived:
            end_heading = 'END STATE · locked'
        else:
            end_heading = 'END STATE'
        end_header: pygame.Rect = widgets['end_state_header']
        end_label_right = end_header.right
        if selected.end_state.strip() and not end_active:
            copy_sz = max(14, min(end_header.height, painter.scaled_pixels(18)))
            end_copy_rect = pygame.Rect(
                end_label_right - copy_sz, end_header.centery - copy_sz // 2, copy_sz, copy_sz
            )
            if end_copy_rect.left > end_header.left + painter.scaled_pixels(40):
                painter.copy_button(
                    end_copy_rect,
                    selected.end_state,
                    'Copied spec end state',
                    scope='spec',
                    mouse_pos=mouse_pos,
                    accent=accent,
                    clip_rect=effective_clip,
                    icon_px=11,
                )
                end_label_right = end_copy_rect.left - painter.scaled_pixels(4)
        painter.clipped(
            end_heading,
            pygame.Rect(
                end_header.left,
                end_header.top,
                max(10, end_label_right - end_header.left),
                end_header.height,
            ),
            accent if end_active else theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        if end_active:
            painter.wrapped_field(
                end_box,
                buffer,
                active=True,
                placeholder='Describe the desired end state...',
                cursor=cursor,
            )
        else:
            if end_hovered and selected.can_revise:
                pygame.draw.rect(
                    painter.surface,
                    theme.surface,
                    end_box.inflate(painter.scaled_pixels(8), painter.scaled_pixels(2)),
                    border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
                )
            target_inner_width = int(widgets.get('target_inner_width', end_box.width))
            if selected.end_state.strip() and (
                end_box.bottom >= effective_clip.top and end_box.top <= effective_clip.bottom
            ):
                measured_end = widgets.get('end_state_markdown')
                if not isinstance(measured_end, MeasuredMarkdown):
                    measured_end = measure_markdown(
                        painter, parse_markdown(selected.end_state), target_inner_width
                    )
                end_span = selection_span_for_item(
                    painter,
                    'spec',
                    selected.id,
                    'spec:end_state',
                    len(measured_end.plain_text),
                    spec_item_order,
                )
                draw_markdown(
                    painter,
                    measured_end,
                    end_box.left,
                    end_box.top,
                    target_inner_width,
                    effective_clip,
                    base_color=theme.muted if selected.archived else theme.text,
                    link_buttons=link_buttons,
                    diagram_toggle_buttons=diagram_toggle_buttons,
                    diagram_expand_buttons=diagram_expand_buttons,
                    mouse_pos=mouse_pos,
                    copy_scope='spec',
                    selection_item_id='spec:end_state',
                    selection_span=end_span,
                    selection_collector=spec_selectable_lines,
                )

        draw_section_divider(painter, inner_x, inner_right, widgets['divider_end_zero_y'])

        if 'classifying_box' in widgets:
            dots = '.' * (int(pulse_clock * 3) % 4)
            painter.clipped(
                f'SHAPING SPEC · analyzing{dots}',
                widgets['classifying_header'],
                accent,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
            cls_box: pygame.Rect = widgets['classifying_box']
            sweep_width = max(painter.scaled_pixels(36), cls_box.width // 4)
            phase = 0.5 - 0.5 * math.cos(pulse_clock * 3.2)
            sweep_x = cls_box.left + int(phase * max(0, cls_box.width - sweep_width))
            pygame.draw.rect(
                painter.surface,
                accent,
                (sweep_x, cls_box.top, sweep_width, EDGE_STROKE_WIDTH),
                border_radius=1,
            )
            painter.centered(
                f'Converting input into an end state & checking scope{dots}',
                cls_box,
                theme.muted,
                small=True,
            )
        elif 'quick_summary_box' in widgets:
            painter.clipped(
                'QUICK EXECUTION',
                widgets['quick_summary_header'],
                theme.muted,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
            summary_box: pygame.Rect = widgets['quick_summary_box']
            lines: list[str] = []
            if selected.classification_reason:
                lines.append(f'Auto-detected Quick: {selected.classification_reason}')
            if selected.pending_quick_approval and selected.asking_questions:
                lines.append(
                    'Reviewing your answers for any follow-up questions before auto-approving...'
                )
            elif selected.pending_quick_approval and selected.has_unanswered_questions:
                lines.append(
                    f'Waiting on {selected.unanswered_question_count} clarifying '
                    f'question{"s" if selected.unanswered_question_count != 1 else ""} '
                    'before auto-approving.'
                )
            active_plans = selected.active_plans
            if active_plans:
                primary_plan = active_plans[0]
                if primary_plan.approval_countdown > 0.0:
                    seconds_left = max(1, math.ceil(primary_plan.approval_countdown))
                    approve_key = painter.hint_key('spec_approve')
                    steer_key = painter.hint_key('spec_steer')
                    cancel_part = f'press {approve_key} to cancel' if approve_key else 'cancel'
                    steer_part = f', or {steer_key} to steer' if steer_key else ''
                    lines.append(
                        f'Auto-approved · starting in {seconds_left}s — expand Plans & Tasks below, {cancel_part}{steer_part}.'
                    )
                else:
                    done = primary_plan.completed_task_count
                    total = len(primary_plan.active_tasks)
                    lines.append(
                        f'{len(active_plans)} plan · {primary_plan.status.label} ({done}/{total} tasks).'
                    )
            else:
                lines.append('No active plans.')
            lines.append(
                'Zero state and completion criteria are skipped. Use Convert to Full if this change grows.'
            )
            painter.wrapped_text(
                summary_box,
                '\n\n'.join(lines),
                color=theme.muted,
                small=True,
                pad=0,
                wrap_width=int(widgets.get('target_inner_width', summary_box.width)),
            )
            _draw_discovery_context_section(
                painter,
                widgets,
                selected,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
                accent=accent,
                inner_x=inner_x,
                inner_right=inner_right,
                clip_rect=effective_clip,
                link_buttons=link_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
                selection_item_id='spec:context',
                selection_span=selection_span_for_item(
                    painter,
                    'spec',
                    selected.id,
                    'spec:context',
                    len(
                        widgets['context_markdown'].plain_text
                        if isinstance(widgets.get('context_markdown'), MeasuredMarkdown)
                        else selected.context
                    ),
                    spec_item_order,
                ),
                selection_collector=spec_selectable_lines,
            )
            _draw_spec_images_section(
                painter,
                widgets,
                selected,
                mouse_pos=mouse_pos,
                accent=accent,
                inner_x=inner_x,
                inner_right=inner_right,
                clip_rect=effective_clip,
                link_buttons=link_buttons,
            )
        else:
            zero_box: pygame.Rect = widgets['zero_state_box']
            dots = '.' * (int(pulse_clock * 3) % 4)
            zero_header: pygame.Rect = widgets['zero_state_header']
            regen_rect: pygame.Rect | None = widgets.get('regenerate_zero_state')

            if selected.zero_state_working:
                zero_label = f'ZERO STATE · analyzing{dots}'
                zero_color = accent
            elif selected.zero_state_ready:
                zero_label = f'ZERO STATE · {len(selected.zero_state)} facts ✓'
                zero_color = theme.muted
            else:
                zero_label = 'ZERO STATE · pending'
                zero_color = theme.muted

            label_right = (
                regen_rect.left - painter.scaled_pixels(6)
                if regen_rect is not None
                else zero_header.right
            )
            if selected.zero_state and not selected.zero_state_working:
                copy_sz = max(14, min(zero_header.height, painter.scaled_pixels(18)))
                zero_copy_rect = pygame.Rect(
                    label_right - copy_sz, zero_header.centery - copy_sz // 2, copy_sz, copy_sz
                )
                if zero_copy_rect.left > zero_header.left + painter.scaled_pixels(50):
                    painter.copy_button(
                        zero_copy_rect,
                        '\n'.join(f'- {fact}' for fact in selected.zero_state),
                        'Copied zero state',
                        scope='spec',
                        mouse_pos=mouse_pos,
                        accent=accent,
                        clip_rect=effective_clip,
                        icon_px=11,
                    )
                    label_right = zero_copy_rect.left - painter.scaled_pixels(4)
            painter.clipped(
                zero_label,
                pygame.Rect(
                    zero_header.left,
                    zero_header.top,
                    max(10, label_right - zero_header.left),
                    zero_header.height,
                ),
                zero_color,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
            if regen_rect is not None:
                rg_hovered = (
                    in_viewport and mouse_pos is not None and regen_rect.collidepoint(mouse_pos)
                )
                rg_label = (
                    ''
                    if regen_rect.width < painter.scaled_pixels(64)
                    else ('Restart' if selected.zero_state_working else 'Regenerate')
                )
                if rg_label:
                    draw_theme_button(
                        painter,
                        regen_rect,
                        rg_label,
                        solid=False,
                        hovered=rg_hovered,
                        icon_name='ui/refresh',
                    )
                else:
                    draw_ghost_button(
                        painter,
                        regen_rect,
                        '',
                        color=theme.icon_active if rg_hovered else theme.icon,
                        hovered=rg_hovered,
                        icon_name='ui/refresh',
                    )

            if selected.zero_state_working:
                sweep_width = max(painter.scaled_pixels(36), zero_box.width // 4)
                phase = 0.5 - 0.5 * math.cos(pulse_clock * 3.2)
                sweep_x = zero_box.left + int(phase * max(0, zero_box.width - sweep_width))
                pygame.draw.rect(
                    painter.surface,
                    accent,
                    (sweep_x, zero_box.top, sweep_width, EDGE_STROKE_WIDTH),
                    border_radius=1,
                )
                painter.centered(
                    f'Agent gathering project zero state{dots}', zero_box, theme.muted, small=True
                )
            elif selected.zero_state:
                if zero_box.bottom >= effective_clip.top and zero_box.top <= effective_clip.bottom:
                    target_inner_width = int(widgets.get('target_inner_width', zero_box.width))
                    measured_zero = widgets.get('zero_state_markdown')
                    if not isinstance(measured_zero, MeasuredMarkdown):
                        facts_md = '\n'.join(f'- {fact}' for fact in selected.zero_state)
                        measured_zero = measure_markdown(
                            painter, parse_markdown(facts_md), target_inner_width
                        )
                    zero_span = selection_span_for_item(
                        painter,
                        'spec',
                        selected.id,
                        'spec:zero_state',
                        len(measured_zero.plain_text),
                        spec_item_order,
                    )
                    draw_markdown(
                        painter,
                        measured_zero,
                        zero_box.left,
                        zero_box.top,
                        target_inner_width,
                        effective_clip,
                        base_color=theme.text,
                        link_buttons=link_buttons,
                        diagram_toggle_buttons=diagram_toggle_buttons,
                        diagram_expand_buttons=diagram_expand_buttons,
                        mouse_pos=mouse_pos,
                        copy_scope='spec',
                        selection_item_id='spec:zero_state',
                        selection_span=zero_span,
                        selection_collector=spec_selectable_lines,
                    )
            else:
                painter.centered('Zero state pending', zero_box, theme.muted, small=True)

            draw_section_divider(painter, inner_x, inner_right, widgets['divider_zero_criteria_y'])

            criteria_box: pygame.Rect = widgets['criteria_box']
            criteria_header: pygame.Rect = widgets['criteria_header']
            validate_rect: pygame.Rect | None = widgets.get('validate_criteria')
            suggest_rect: pygame.Rect | None = widgets.get('suggest_criteria')
            criteria_heading = _criteria_heading(selected, pulse_clock=pulse_clock)
            right_action_rect = validate_rect if validate_rect is not None else suggest_rect
            criteria_label_right = (
                right_action_rect.left - painter.scaled_pixels(6)
                if right_action_rect is not None
                else criteria_header.right
            )
            if selected.criteria:
                copy_sz = max(14, min(criteria_header.height, painter.scaled_pixels(18)))
                crit_copy_rect = pygame.Rect(
                    criteria_label_right - copy_sz,
                    criteria_header.centery - copy_sz // 2,
                    copy_sz,
                    copy_sz,
                )
                if crit_copy_rect.left > criteria_header.left + painter.scaled_pixels(50):
                    crit_text = '\n'.join(
                        f'[{"x" if selected.is_criterion_complete(i) else " "}] {c}'
                        for i, c in enumerate(selected.criteria)
                    )
                    painter.copy_button(
                        crit_copy_rect,
                        crit_text,
                        'Copied criteria',
                        scope='spec',
                        mouse_pos=mouse_pos,
                        accent=accent,
                        clip_rect=effective_clip,
                        icon_px=11,
                    )
                    criteria_label_right = crit_copy_rect.left - painter.scaled_pixels(4)
            painter.clipped(
                criteria_heading,
                pygame.Rect(
                    criteria_header.left,
                    criteria_header.top,
                    max(10, criteria_label_right - criteria_header.left),
                    criteria_header.height,
                ),
                theme.color('status_complete')
                if selected.all_criteria_complete
                else (
                    accent
                    if selected.validating_criteria or selected.suggesting_criteria
                    else theme.muted
                ),
                small=True,
                pad=0,
                font=painter.hint_font,
            )
            if validate_rect is not None:
                val_hovered = (
                    in_viewport and mouse_pos is not None and validate_rect.collidepoint(mouse_pos)
                )
                val_label = '' if validate_rect.width < painter.scaled_pixels(64) else 'Validate'
                draw_theme_button(
                    painter,
                    validate_rect,
                    val_label,
                    solid=False,
                    hovered=val_hovered,
                    icon_name='ui/check',
                )
            elif suggest_rect is not None:
                sug_hovered = (
                    in_viewport and mouse_pos is not None and suggest_rect.collidepoint(mouse_pos)
                )
                is_suggesting = selected.suggesting_criteria
                sug_label = (
                    ''
                    if suggest_rect.width < painter.scaled_pixels(64)
                    else ('Drafting...' if is_suggesting else 'Suggest')
                )
                draw_theme_button(
                    painter,
                    suggest_rect,
                    sug_label,
                    solid=False,
                    hovered=sug_hovered and not is_suggesting,
                    disabled=is_suggesting,
                    icon_name=None if (is_suggesting and sug_label) else 'ui/refresh',
                )
            if selected.validating_criteria or selected.suggesting_criteria:
                sweep_y = min(criteria_box.top - EDGE_STROKE_WIDTH, criteria_header.bottom + 1)
                track_rect = pygame.Rect(
                    criteria_box.left, sweep_y, criteria_box.width, EDGE_STROKE_WIDTH
                )
                pygame.draw.rect(painter.surface, theme.border, track_rect, border_radius=1)
                sweep_width = max(painter.scaled_pixels(36), criteria_box.width // 4)
                phase = 0.5 - 0.5 * math.cos(pulse_clock * 3.2)
                sweep_x = criteria_box.left + int(phase * max(0, criteria_box.width - sweep_width))
                pygame.draw.rect(
                    painter.surface,
                    accent,
                    (sweep_x, sweep_y, sweep_width, EDGE_STROKE_WIDTH),
                    border_radius=1,
                )
            if not selected.criteria:
                sug_dots = '.' * (((int(pulse_clock * 3) + 2) % 3) + 1)
                if selected.suggesting_criteria:
                    empty_msg = f'Drafting suggested completion criteria{sug_dots}'
                elif selected.zero_state_working or selected.classifying:
                    empty_msg = 'Criteria will be suggested once Zero State finishes'
                elif selected.can_suggest_criteria:
                    empty_msg = 'No criteria yet — click Suggest or add one below (c) to unlock Generate Plans'
                else:
                    empty_msg = 'Add criteria below to define when this spec is complete'
                empty_color = accent if selected.suggesting_criteria else theme.muted
                wrap_w = max(40, criteria_box.width - painter.scaled_pixels(16))
                wrapped_empty, empty_lh = wrap_criterion_text(
                    empty_msg, wrap_w, metrics_for_scale(painter.scale), painter=painter
                )
                total_h = len(wrapped_empty) * empty_lh
                start_y = criteria_box.top + max(0, (criteria_box.height - total_h) // 2)
                for idx, line_text in enumerate(wrapped_empty):
                    if not line_text:
                        continue
                    line_rect = pygame.Rect(
                        criteria_box.left + painter.scaled_pixels(8),
                        start_y + idx * empty_lh,
                        wrap_w,
                        empty_lh,
                    )
                    painter.centered(line_text, line_rect, empty_color, small=True)
            else:
                icon_size = painter.scaled_pixels(ICON_INLINE_PX)
                criteria_row_lines: dict[int, tuple[list[str], int, int]] = widgets.get(
                    'criteria_row_lines', {}
                )
                for criterion_index, row_rect, remove_rect in widgets.get('criteria_rows', []):
                    is_validated = selected.is_criterion_complete(criterion_index)
                    row_hovered = (
                        in_viewport and mouse_pos is not None and row_rect.collidepoint(mouse_pos)
                    )
                    rm_hovered = (
                        in_viewport
                        and mouse_pos is not None
                        and remove_rect.collidepoint(mouse_pos)
                    )
                    if row_hovered:
                        pygame.draw.rect(
                            painter.surface,
                            theme.box,
                            row_rect,
                            border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
                        )
                    text_left = row_rect.left + painter.scaled_pixels(20)
                    text_width = max(10, remove_rect.left - text_left - painter.scaled_pixels(4))
                    line_meta = criteria_row_lines.get(criterion_index)
                    if line_meta is not None:
                        wrapped_lines, line_height, pad_y = line_meta
                    else:
                        pad_y = painter.scaled_pixels(4)
                        wrapped_lines, line_height = wrap_criterion_text(
                            selected.criteria[criterion_index],
                            text_width,
                            metrics_for_scale(painter.scale),
                            painter=painter,
                        )
                    first_line_cy = row_rect.top + pad_y + line_height // 2
                    icon_center = (row_rect.left + painter.scaled_pixels(8), first_line_cy)
                    if is_validated:
                        painter.icon(
                            'ui/check', icon_center, icon_size, theme.color('status_complete')
                        )
                    else:
                        painter.indicator_dot(icon_center, theme.border_strong, hollow=True)
                    text_color = theme.color('status_complete') if is_validated else theme.text
                    line_clip = effective_clip.clip(
                        pygame.Rect(text_left, row_rect.top, text_width, row_rect.height)
                    )
                    criteria_md_map = widgets.get('criteria_markdown', {})
                    measured_crit = criteria_md_map.get(criterion_index)
                    painter.surface.set_clip(line_clip)
                    try:
                        if isinstance(measured_crit, MeasuredMarkdown):
                            crit_item_id = f'spec:criterion:{criterion_index}'
                            crit_span = selection_span_for_item(
                                painter,
                                'spec',
                                selected.id,
                                crit_item_id,
                                len(measured_crit.plain_text),
                                spec_item_order,
                            )
                            draw_markdown(
                                painter,
                                measured_crit,
                                text_left,
                                row_rect.top + pad_y,
                                text_width,
                                line_clip,
                                base_color=text_color,
                                link_buttons=link_buttons,
                                diagram_toggle_buttons=diagram_toggle_buttons,
                                diagram_expand_buttons=diagram_expand_buttons,
                                mouse_pos=mouse_pos,
                                copy_scope='spec',
                                selection_item_id=crit_item_id,
                                selection_span=crit_span,
                                selection_collector=spec_selectable_lines,
                            )
                        else:
                            for line_idx, line_text in enumerate(wrapped_lines):
                                if not line_text:
                                    continue
                                surf = painter.glyphs(painter.small_font, line_text, text_color)
                                line_y = (
                                    row_rect.top
                                    + pad_y
                                    + line_idx * line_height
                                    + (line_height - surf.get_height()) // 2
                                )
                                painter.surface.blit(surf, (text_left, line_y))
                    finally:
                        painter.surface.set_clip(effective_clip)
                    if row_hovered or rm_hovered:
                        painter.centered(
                            '×', remove_rect, theme.text if rm_hovered else theme.muted, small=True
                        )
                    crit_row_copy_sz = painter.scaled_pixels(16)
                    crit_row_copy_rect = pygame.Rect(
                        remove_rect.left - crit_row_copy_sz - painter.scaled_pixels(2),
                        remove_rect.centery - crit_row_copy_sz // 2,
                        crit_row_copy_sz,
                        crit_row_copy_sz,
                    )
                    painter.copy_button(
                        crit_row_copy_rect,
                        selected.criteria[criterion_index],
                        'Copied criterion',
                        scope='spec',
                        mouse_pos=mouse_pos,
                        accent=accent,
                        idle_visible=row_hovered or rm_hovered,
                        clip_rect=effective_clip,
                        icon_px=11,
                    )

            _draw_discovery_context_section(
                painter,
                widgets,
                selected,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
                accent=accent,
                inner_x=inner_x,
                inner_right=inner_right,
                clip_rect=effective_clip,
                link_buttons=link_buttons,
                diagram_toggle_buttons=diagram_toggle_buttons,
                diagram_expand_buttons=diagram_expand_buttons,
                selection_item_id='spec:context',
                selection_span=selection_span_for_item(
                    painter,
                    'spec',
                    selected.id,
                    'spec:context',
                    len(
                        widgets['context_markdown'].plain_text
                        if isinstance(widgets.get('context_markdown'), MeasuredMarkdown)
                        else selected.context
                    ),
                    spec_item_order,
                ),
                selection_collector=spec_selectable_lines,
            )
            _draw_spec_images_section(
                painter,
                widgets,
                selected,
                mouse_pos=mouse_pos,
                accent=accent,
                inner_x=inner_x,
                inner_right=inner_right,
                clip_rect=effective_clip,
                link_buttons=link_buttons,
            )
        plan_deviation_buttons: list[tuple[str, pygame.Rect]] = []
        widgets['plan_deviation_buttons'] = plan_deviation_buttons
        if 'plans_header' in widgets:
            if 'divider_plans_y' in widgets:
                draw_section_divider(painter, inner_x, inner_right, widgets['divider_plans_y'])
            plans_measured = widgets.get('plans_measured')
            draw_plans_section(
                painter,
                widgets['plans_header'],
                widgets.get('plans_box'),
                spec=selected,
                measured=plans_measured
                if isinstance(plans_measured, MeasuredPlansSection)
                else None,
                expanded=plans_expanded,
                mouse_pos=mouse_pos,
                accent=accent,
                in_viewport=in_viewport,
                clip_rect=effective_clip,
                checkpoint_diff_rect=widgets.get('checkpoint_diff'),
                checkpoint_rollback_rect=widgets.get('checkpoint_rollback'),
                deviation_buttons=plan_deviation_buttons,
            )
        if 'timing_header' in widgets:
            if 'divider_timing_y' in widgets:
                draw_section_divider(painter, inner_x, inner_right, widgets['divider_timing_y'])
            draw_timing_section(
                painter,
                widgets['timing_header'],
                widgets.get('timing_box'),
                timing=selected.timing,
                rows=widgets.get('timing_rows', []),
                expanded=timing_expanded,
                mouse_pos=mouse_pos,
                accent=accent,
                in_viewport=in_viewport,
            )
    finally:
        painter.surface.set_clip(previous_clip)

    if spec_ordered_items:
        painter.register_selectable_document(
            SelectableDocumentGeometry(
                surface='spec',
                scope_id=selected.id,
                clip_rect=effective_clip.copy(),
                ordered_items=tuple(spec_ordered_items),
                lines=tuple(spec_selectable_lines),
            )
        )

    if has_detail_scrollbar:
        sb_rect = pygame.Rect(
            detail_viewport.left,
            detail_viewport.top + painter.scaled_pixels(6),
            detail_viewport.width - painter.scaled_pixels(4),
            max(16, detail_viewport.height - painter.scaled_pixels(12)),
        )
        painter._draw_vertical_scrollbar(
            sb_rect,
            detail_total,
            detail_capacity,
            effective_detail_scroll,
            thumb_color=theme.accent if in_viewport else None,
            scroll_target='spec_detail',
        )

    if 'tension_banner' in widgets and 'tension_action' in widgets:
        draw_tension_banner(
            painter,
            widgets['tension_banner'],
            widgets['tension_action'],
            selected,
            mouse_pos=mouse_pos,
        )

    if 'question_banner' in widgets:
        _draw_question_banner(painter, widgets, selected, mouse_pos=mouse_pos)

    if 'deviation_banner' in widgets and 'deviation_action' in widgets:
        draw_deviation_banner(
            painter,
            widgets['deviation_banner'],
            widgets['deviation_action'],
            selected,
            mouse_pos=mouse_pos,
        )

    if (
        'rollback_banner' in widgets
        and 'rollback_cancel' in widgets
        and 'rollback_confirm' in widgets
    ):
        draw_rollback_banner(
            painter,
            widgets['rollback_banner'],
            widgets['rollback_cancel'],
            widgets['rollback_confirm'],
            selected.first_checkpoint_sha,
            mouse_pos=mouse_pos,
        )

    if 'steer_input' in widgets and 'steer_send' in widgets:
        steer_active = active_field == 'spec_steer'
        spec_running = selected.is_executing or (
            agent_running and selected.status == WorkStatus.IN_PROGRESS
        )
        draw_steering_bar(
            painter,
            widgets['steer_input'],
            widgets['steer_send'],
            widgets.get('steer_notes_rect'),
            selected,
            active=steer_active,
            buffer=buffer,
            cursor=cursor if steer_active else None,
            is_running=spec_running,
            mouse_pos=mouse_pos,
        )

    if 'criterion_field' in widgets and 'add_criterion' in widgets:
        criteria_active = active_field == 'spec_criterion'
        painter.field(
            widgets['criterion_field'],
            buffer if criteria_active else '',
            active=criteria_active,
            placeholder=(
                f'Add completion criterion... ({painter.hint_key("spec_add_criterion")})'
                if painter.hint_key('spec_add_criterion')
                else 'Add completion criterion...'
            ),
            cursor=cursor if criteria_active else None,
        )
        add_rect: pygame.Rect = widgets['add_criterion']
        add_hovered = mouse_pos is not None and add_rect.collidepoint(mouse_pos)
        draw_theme_button(
            painter, add_rect, 'Add', solid=False, hovered=add_hovered, active=criteria_active
        )
