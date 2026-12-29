import math
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.markdown import parse_markdown
from dandy_ide.domain.planning import Plan, SpecificationLibrary, WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_INLINE_PX, ICON_MICRO_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    SelectableDocumentGeometry,
    SelectableLineHit,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.icons import draw_spinner_icon
from dandy_ide.infrastructure.workspace_renderer.layout_plan import task_crew_tag, wrap_task_text
from dandy_ide.infrastructure.workspace_renderer.markdown import (
    MeasuredMarkdown,
    draw_markdown,
    measure_markdown,
    selection_span_for_item,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale
from dandy_ide.infrastructure.workspace_renderer.planning_rows import (
    ROW_CORNER_RADIUS,
    draw_detail_header,
    draw_ghost_button,
    draw_list_row_bg,
    draw_list_section_divider,
    draw_progress_rail,
    draw_section_divider,
    draw_status_dot,
    draw_theme_button,
)
from dandy_ide.infrastructure.workspace_renderer.planning_timing_ui import (
    draw_timing_section,
    format_timing_pill_label,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import EDGE_STROKE_WIDTH, Painter

if TYPE_CHECKING:
    from dandy_ide.domain.discover.links import IdeLink


def _draw_top_shimmer_bar(
    painter: Painter, area: pygame.Rect, color: tuple[int, int, int], pulse_clock: float
) -> None:
    if area.width < 12:
        return
    track_rect = pygame.Rect(area.left, area.top, area.width, EDGE_STROKE_WIDTH)
    pygame.draw.rect(painter.surface, painter.theme.border, track_rect)
    sweep_w = max(painter.scaled_pixels(32), area.width // 3)
    phase = 0.5 - 0.5 * math.cos(pulse_clock * 3.4)
    sweep_x = area.left + int(phase * max(0, area.width - sweep_w))
    pygame.draw.rect(
        painter.surface, color, (sweep_x, area.top, sweep_w, EDGE_STROKE_WIDTH), border_radius=1
    )


def _draw_generating_plans_state(
    painter: Painter,
    area: pygame.Rect,
    color: tuple[int, int, int],
    pulse_clock: float,
    *,
    compact: bool = False,
    subtitle: str | None = None,
) -> None:
    theme = painter.theme
    spin_angle = -round(((pulse_clock * 240.0) % 360.0) / 6.0) * 6.0
    dots = '.' * ((int(pulse_clock * 3.0) % 3) + 1)

    if compact:
        spin_size = painter.scaled_pixels(16)
        label_h = painter.small_font.get_height()
        gap = painter.scaled_pixels(6)
        total_h = spin_size + gap + label_h
        top_y = area.centery - total_h // 2
        draw_spinner_icon(
            painter,
            (area.centerx, top_y + spin_size // 2),
            spin_size,
            spin_angle,
            color,
            active=True,
        )
        label_rect = pygame.Rect(
            area.left + painter.scaled_pixels(4),
            top_y + spin_size + gap,
            max(12, area.width - painter.scaled_pixels(8)),
            label_h + 2,
        )
        painter.centered(f'Drafting{dots}', label_rect, color, small=True)
        return

    spin_size = painter.scaled_pixels(20)
    title_h = painter.small_font.get_height()
    bar_h = EDGE_STROKE_WIDTH
    sub_h = painter.hint_font.get_height() if subtitle else 0
    gap_sm = painter.scaled_pixels(8)
    total_h = spin_size + gap_sm + title_h + gap_sm + bar_h + (gap_sm + sub_h if subtitle else 0)
    cursor_y = area.centery - total_h // 2

    draw_spinner_icon(
        painter,
        (area.centerx, cursor_y + spin_size // 2),
        spin_size,
        spin_angle,
        color,
        active=True,
    )
    cursor_y += spin_size + gap_sm

    base_word = 'Generating plans' if area.width >= painter.scaled_pixels(155) else 'Drafting'
    stable_w = painter.text_width(f'{base_word}...', small=True)
    title_surf = painter.glyphs(painter.small_font, f'{base_word}{dots}', theme.text)
    painter.surface.blit(
        title_surf,
        (max(area.left + painter.scaled_pixels(8), area.centerx - stable_w // 2), cursor_y),
    )
    cursor_y += title_h + gap_sm

    track_w = min(
        painter.scaled_pixels(140),
        max(painter.scaled_pixels(48), area.width - painter.scaled_pixels(36)),
    )
    track_rect = pygame.Rect(area.centerx - track_w // 2, cursor_y, track_w, bar_h)
    pygame.draw.rect(painter.surface, theme.border, track_rect, border_radius=1)
    sweep_w = max(painter.scaled_pixels(24), track_w // 3)
    phase = 0.5 - 0.5 * math.cos(pulse_clock * 3.4)
    sweep_x = track_rect.left + int(phase * max(0, track_w - sweep_w))
    pygame.draw.rect(
        painter.surface, color, (sweep_x, track_rect.top, sweep_w, bar_h), border_radius=1
    )
    cursor_y += bar_h + gap_sm

    if subtitle and area.width >= painter.scaled_pixels(160):
        sub_surf = painter.glyphs(painter.hint_font, subtitle, theme.muted)
        if sub_surf.get_width() <= area.width - painter.scaled_pixels(16):
            painter.surface.blit(sub_surf, (area.centerx - sub_surf.get_width() // 2, cursor_y))


def _plan_task_counts(plan: Plan) -> tuple[int, int]:
    if plan.archived:
        completed = sum(1 for task in plan.tasks if task.status == WorkStatus.COMPLETE)
        return completed, len(plan.tasks)
    return plan.completed_task_count, len(plan.active_tasks)


def _draw_plan_row(
    painter: Painter,
    row_rect: pygame.Rect,
    plan: Plan,
    *,
    selected: bool,
    focused: bool,
    hovered: bool,
    accent: tuple[int, int, int],
    right_limit: int | None = None,
    target_card_width: int | None = None,
) -> None:
    theme = painter.theme
    status_color = theme.status(plan.status.value)
    archived_color = theme.color('status_archived')
    is_archived = plan.archived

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
    title_right_edge = row_rect.right - pad_right
    meta_right_edge = right_limit if right_limit is not None else title_right_edge

    text_left = row_rect.left + pad_left
    title_width = max(16, title_right_edge - text_left)
    target_title_width = (
        max(title_width, target_card_width - pad_left - pad_right)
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
    title_rect = pygame.Rect(text_left, row_rect.top + pad_top, title_width, title_h)
    painter.clipped(
        plan.name,
        title_rect,
        theme.muted if is_archived else theme.text,
        small=True,
        pad=0,
        fit_width=target_title_width,
    )

    completed_tasks, total_tasks = _plan_task_counts(plan)
    deviation_count = len(plan.unacknowledged_deviations)
    meta_h = painter.scaled_pixels(15)
    meta_y = title_rect.bottom + painter.scaled_pixels(1)
    meta_x = text_left

    if is_archived:
        meta_text = f'Archived · {completed_tasks}/{total_tasks}'
        meta_color = archived_color
    elif deviation_count > 0:
        attention_color = theme.color('status_attention')
        icon_size = painter.scaled_pixels(ICON_MICRO_PX)
        painter.icon(
            'ui/warning',
            (meta_x + icon_size // 2, meta_y + meta_h // 2),
            icon_size,
            attention_color,
        )
        meta_x += icon_size + painter.scaled_pixels(3)
        dev_label = 'deviation' if deviation_count == 1 else 'deviations'
        meta_text = f'{deviation_count} {dev_label} · {completed_tasks}/{total_tasks}'
        meta_color = attention_color
    elif plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0:
        seconds_left = max(1, math.ceil(plan.approval_countdown))
        meta_text = f'Starting {seconds_left}s · {completed_tasks}/{total_tasks}'
        meta_color = status_color
    else:
        meta_text = f'{plan.status.label} · {completed_tasks}/{total_tasks}'
        meta_color = (
            status_color
            if plan.status.value in ('complete', 'in_progress', 'attention', 'errored', 'halted')
            else theme.muted
        )

    meta_rect = pygame.Rect(meta_x, meta_y, max(10, meta_right_edge - meta_x), meta_h)
    plan_duration_label = format_timing_pill_label(plan.timing)
    if plan_duration_label and not is_archived:
        meta_text = f'{meta_text} · {plan_duration_label}'
    painter.clipped(
        meta_text,
        meta_rect,
        meta_color,
        small=True,
        pad=0,
        fit_width=target_meta_width,
        font=painter.hint_font,
    )

    rail_color: tuple[int, int, int] | None = None
    if is_archived:
        rail_color = archived_color
    elif plan.status == WorkStatus.ATTENTION or (
        deviation_count > 0 and total_tasks > 0 and completed_tasks >= total_tasks
    ):
        rail_color = theme.color('status_attention')
    draw_progress_rail(
        painter, row_rect, completed_tasks, total_tasks, color=rail_color, draw_track=False
    )


def _draw_compact(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: SpecificationLibrary,
    accent: tuple[int, int, int],
    *,
    pulse_clock: float = 0.0,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, panel_rect)
    spec = library.selected_spec
    active_plans = spec.visible_plans(include_archived=False) if spec is not None else []

    compact_rows: list[tuple[str, pygame.Rect]] = widgets.get('compact_rows', [])
    if not compact_rows:
        if spec is not None and spec.generating_plans:
            _draw_generating_plans_state(
                painter, widgets['compact_area'], accent, pulse_clock, compact=True
            )
        else:
            painter.centered('No plans', widgets['compact_area'], theme.muted, small=True)
        return
    if spec is not None and spec.generating_plans:
        _draw_top_shimmer_bar(painter, panel_rect, accent, pulse_clock)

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

    selected_id = spec.selected_plan.id if spec is not None and spec.selected_plan else None
    plans_by_id = {plan.id: plan for plan in active_plans}
    hovered_compact_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in compact_rows])
    for row_idx, (plan_id, row_rect) in enumerate(compact_rows):
        plan = plans_by_id.get(plan_id)
        if plan is None:
            continue
        is_selected = plan.id == selected_id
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
        draw_status_dot(painter, (dot_x, row_rect.centery), plan.status)
        title_left = dot_x + painter.scaled_pixels(9)
        title_rect = pygame.Rect(
            title_left,
            row_rect.top,
            max(10, row_rect.right - title_left - painter.scaled_pixels(4)),
            row_rect.height,
        )
        painter.clipped(
            plan.name,
            title_rect,
            theme.text if is_selected or is_hovered else theme.muted,
            small=True,
            pad=0,
        )
        completed, total = _plan_task_counts(plan)
        if total > 0 and completed > 0:
            compact_rail_color = (
                theme.color('status_attention')
                if plan.status == WorkStatus.ATTENTION
                or (plan.has_unacknowledged_deviations and completed >= total)
                else None
            )
            draw_progress_rail(
                painter, row_rect, completed, total, color=compact_rail_color, draw_track=False
            )


def _draw_info(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    library: SpecificationLibrary,
    accent: tuple[int, int, int],
    *,
    pulse_clock: float = 0.0,
    show_archived: bool = False,
    list_scroll: int = 0,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, panel_rect)
    specification = library.selected_spec
    visible_plans = (
        specification.visible_plans(include_archived=show_archived)
        if specification is not None
        else []
    )
    if specification is None or not visible_plans:
        if specification is not None and specification.generating_plans:
            _draw_generating_plans_state(
                painter, panel_rect, accent, pulse_clock, subtitle='Drafting plans & tasks'
            )
            return
        empty_label = (
            'All plans archived'
            if specification is not None
            and specification.archived_plan_count > 0
            and not show_archived
            else 'No plans yet'
        )
        painter.centered(empty_label, panel_rect, theme.muted, small=True)
        return
    if specification.generating_plans:
        _draw_top_shimmer_bar(painter, panel_rect, accent, pulse_clock)

    for label, divider_rect in widgets.get('section_dividers', []):
        draw_list_section_divider(painter, label, divider_rect)

    selected_id = specification.selected_plan.id if specification.selected_plan else None
    plans_by_id = {plan.id: plan for plan in visible_plans}
    target_card_width = widgets.get('target_card_width')
    cards = widgets.get('cards', [])
    hovered_card_idx = hovered_vertical_row_index(mouse_pos, [r for _id, r in cards])
    for row_idx, (plan_id, row_rect) in enumerate(cards):
        plan = plans_by_id.get(plan_id)
        if plan is None:
            continue
        is_selected = plan.id == selected_id
        is_hovered = row_idx == hovered_card_idx
        _draw_plan_row(
            painter,
            row_rect,
            plan,
            selected=is_selected,
            focused=False,
            hovered=is_hovered,
            accent=accent,
            target_card_width=target_card_width,
        )

    list_area: pygame.Rect | None = widgets.get('list_area')
    list_total = int(widgets.get('list_total', 0))
    list_capacity = int(widgets.get('list_capacity', 0))
    if list_area is not None and list_capacity > 0 and list_total > list_capacity:
        hot = mouse_pos is not None and panel_rect.collidepoint(mouse_pos)
        painter._draw_vertical_scrollbar(
            list_area,
            list_total,
            list_capacity,
            list_scroll,
            thumb_color=painter.theme.accent if hot else None,
            scroll_target='plan_list',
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
    mouse_pos: tuple[int, int] | None = None,
    show_archived: bool = False,
    show_archived_tasks: bool = False,
    list_scroll: int = 0,
    detail_scroll: int = 0,
    focus_area: str = 'plans',
    plan_draft_name: str = '',
    plan_draft_state: str = '',
    timing_expanded: bool = False,
) -> None:
    view_state: PanelViewState = widgets['view_state']
    theme = painter.theme
    accent = theme.accent
    specification = library.selected_spec

    if view_state == PanelViewState.COMPACT:
        _draw_compact(
            painter,
            panel_rect,
            widgets,
            library,
            accent,
            pulse_clock=pulse_clock,
            mouse_pos=mouse_pos,
        )
        return

    if view_state == PanelViewState.INFO:
        _draw_info(
            painter,
            panel_rect,
            widgets,
            library,
            accent,
            pulse_clock=pulse_clock,
            show_archived=show_archived,
            list_scroll=list_scroll,
            mouse_pos=mouse_pos,
        )
        return

    pygame.draw.rect(painter.surface, theme.background, panel_rect)
    if widgets.get('locked') or specification is None:
        painter.centered(
            'Complete Spec (End State, Criteria, Zero State) to unlock Plans',
            pygame.Rect(
                panel_rect.left,
                panel_rect.top,
                panel_rect.width,
                max(20, panel_rect.height - painter.scaled_pixels(32)),
            ),
            theme.muted,
            small=True,
        )
        if 'open_spec' in widgets:
            open_rect: pygame.Rect = widgets['open_spec']
            open_hovered = mouse_pos is not None and open_rect.collidepoint(mouse_pos)
            draw_theme_button(painter, open_rect, 'Open Spec', solid=False, hovered=open_hovered)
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

    visible_plans = specification.visible_plans(include_archived=show_archived)
    selected_plan = specification.selected_plan
    selected_id = selected_plan.id if selected_plan else None
    plans_focused = focus_area != 'tasks' and active_field is None

    if not visible_plans:
        if specification.generating_plans:
            _draw_generating_plans_state(
                painter,
                list_pane,
                accent,
                pulse_clock,
                compact=list_pane.width < painter.scaled_pixels(160),
                subtitle='Drafting in background',
            )
        else:
            empty_list_label = (
                'No matching plans'
                if specification.plan_search_query.strip()
                else (
                    'All plans archived'
                    if specification.archived_plan_count > 0 and not show_archived
                    else 'No plans yet'
                )
            )
            painter.centered(empty_list_label, list_pane, theme.muted, small=True)
    else:
        if specification.generating_plans:
            _draw_top_shimmer_bar(painter, list_pane, accent, pulse_clock)
        for label, divider_rect in widgets.get('section_dividers', []):
            draw_list_section_divider(painter, label, divider_rect)
        open_positions: dict[str, int] = {}
        pos = 0
        for plan in visible_plans:
            if not plan.archived and plan.status != WorkStatus.COMPLETE:
                pos += 1
                open_positions[plan.id] = pos
        open_count = pos
        plans_by_id = {plan.id: plan for plan in visible_plans}
        target_card_width = widgets.get('target_card_width')
        plan_rows = widgets.get('plan_rows', [])
        hovered_plan_idx = hovered_vertical_row_index(
            mouse_pos, [r for _id, r, _p, _d in plan_rows]
        )
        for row_idx, (plan_id, row_rect, promote_rect, demote_rect) in enumerate(plan_rows):
            plan = plans_by_id.get(plan_id)
            if plan is None:
                continue
            is_selected = plan.id == selected_id
            is_hovered = row_idx == hovered_plan_idx
            position_index = open_positions.get(plan.id)
            show_reorder = (
                position_index is not None and open_count > 1 and (is_selected or is_hovered)
            )
            right_limit = promote_rect.left - painter.scaled_pixels(4) if show_reorder else None
            _draw_plan_row(
                painter,
                row_rect,
                plan,
                selected=is_selected,
                focused=plans_focused and is_selected,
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

        list_area: pygame.Rect | None = widgets.get('list_area')
        list_total = int(widgets.get('list_total', 0))
        list_capacity = int(widgets.get('list_capacity', 0))
        if list_area is not None and list_capacity > 0 and list_total > list_capacity:
            hot = mouse_pos is not None and list_pane.collidepoint(mouse_pos)
            painter._draw_vertical_scrollbar(
                list_area,
                list_total,
                list_capacity,
                list_scroll,
                thumb_color=theme.accent if hot else None,
                scroll_target='plan_list',
            )

    detail_header: pygame.Rect = widgets['detail_header']
    tasks_focused = focus_area == 'tasks' and active_field is None

    if 'new_plan_name' in widgets:
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        painter.clipped('New Plan', detail_header, theme.text, small=True, pad=12)
        name_rect: pygame.Rect = widgets['new_plan_name']
        state_rect: pygame.Rect = widgets['new_plan_state']
        painter.clipped(
            'NAME',
            widgets['new_plan_name_header'],
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        name_active = active_field == 'plan_new_name'
        painter.field(
            name_rect,
            buffer if name_active else plan_draft_name,
            active=name_active,
            placeholder='Plan name... (Tab for Planned State)',
            cursor=cursor if name_active else None,
        )
        painter.clipped(
            'PLANNED STATE',
            widgets['new_plan_state_header'],
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        state_active = active_field == 'plan_new_state'
        painter.wrapped_field(
            state_rect,
            buffer if state_active else plan_draft_state,
            active=state_active,
            placeholder='Describe the shape of the project when this plan completes...',
            cursor=cursor if state_active else None,
        )
        submit_plan_rect: pygame.Rect = widgets['submit_plan']
        draw_theme_button(
            painter,
            submit_plan_rect,
            'Add Plan',
            solid=True,
            hovered=mouse_pos is not None and submit_plan_rect.collidepoint(mouse_pos),
        )
        hint_y = widgets['submit_plan'].bottom + painter.scaled_pixels(10)
        painter.clipped(
            'Enter creates · Shift+Enter newline · Tab switches field.',
            pygame.Rect(name_rect.left, hint_y, name_rect.width, painter.scaled_pixels(18)),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        return

    if widgets.get('all_archived'):
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        painter.clipped('Plans', detail_header, theme.muted, small=True, pad=12)
        body_rect = pygame.Rect(
            detail_pane.left,
            detail_header.bottom,
            detail_pane.width,
            max(0, detail_pane.bottom - detail_header.bottom),
        )
        painter.centered(
            'All plans archived · press h or archive icon to view & restore',
            body_rect,
            theme.muted,
            small=True,
        )
        return

    if selected_plan is None or (selected_plan.archived and not show_archived):
        draw_detail_header(painter, detail_header, focused=False, accent=accent)
        if specification.generating_plans:
            painter.clipped('Generating Plans', detail_header, accent, small=True, pad=12)
            body_rect = pygame.Rect(
                detail_pane.left,
                detail_header.bottom,
                detail_pane.width,
                max(0, detail_pane.bottom - detail_header.bottom),
            )
            _draw_generating_plans_state(
                painter,
                body_rect,
                accent,
                pulse_clock,
                subtitle='Drafting plans & tasks from your criteria',
            )
        return

    draw_detail_header(painter, detail_header, focused=tasks_focused, accent=accent)

    name_rect = widgets['edit_plan_name']
    name_active = active_field == 'plan_edit_name'
    if name_active:
        painter.field(name_rect, buffer, active=True, placeholder='Plan name...', cursor=cursor)
    else:
        name_hovered = (
            not selected_plan.archived
            and mouse_pos is not None
            and name_rect.collidepoint(mouse_pos)
        )
        if name_hovered:
            pygame.draw.rect(
                painter.surface,
                theme.box,
                name_rect.inflate(painter.scaled_pixels(6), 0),
                border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
            )
        painter.clipped(
            selected_plan.name,
            name_rect,
            theme.muted if selected_plan.archived else theme.text,
            small=True,
            pad=0,
        )

    if 'duration_pill' in widgets:
        duration_label = format_timing_pill_label(selected_plan.timing)
        if duration_label:
            painter.pill(widgets['duration_pill'], duration_label, theme.muted)

    if 'status_btn' in widgets:
        if selected_plan.verifying:
            painter.pill(widgets['status_btn'], 'Verifying', theme.accent)
        else:
            status_color = theme.status(selected_plan.status.value)
            painter.pill(widgets['status_btn'], selected_plan.status.label, status_color)

    if 'halt_agent' in widgets:
        halt_rect: pygame.Rect = widgets['halt_agent']
        draw_theme_button(
            painter,
            halt_rect,
            'Halt',
            solid=False,
            hovered=mouse_pos is not None and halt_rect.collidepoint(mouse_pos),
        )
    elif 'cancel_approval_btn' in widgets:
        cancel_rect: pygame.Rect = widgets['cancel_approval_btn']
        seconds_left = max(1, math.ceil(selected_plan.approval_countdown))
        cancel_hot = mouse_pos is not None and cancel_rect.collidepoint(mouse_pos)
        draw_theme_button(
            painter, cancel_rect, f'Cancel {seconds_left}s', solid=False, hovered=cancel_hot
        )
    elif 'approve_btn' in widgets:
        approve_rect: pygame.Rect = widgets['approve_btn']
        approve_hot = mouse_pos is not None and approve_rect.collidepoint(mouse_pos)
        if selected_plan.status == WorkStatus.HALTED:
            approve_label = 'Resume'
        elif selected_plan.status == WorkStatus.ERRORED:
            approve_label = 'Retry'
        elif (
            selected_plan.status == WorkStatus.ATTENTION
            and selected_plan.has_unacknowledged_deviations
        ):
            approve_label = 'Review'
        else:
            approve_label = 'Approve'
        draw_theme_button(painter, approve_rect, approve_label, solid=True, hovered=approve_hot)

    if 'generate_tasks' in widgets:
        gen_rect: pygame.Rect = widgets['generate_tasks']
        gen_hot = mouse_pos is not None and gen_rect.collidepoint(mouse_pos)
        if gen_rect.width >= painter.scaled_pixels(72):
            gen_label = 'Working…' if selected_plan.generating_tasks else 'Gen Tasks'
            draw_theme_button(
                painter,
                gen_rect,
                gen_label,
                solid=False,
                hovered=gen_hot,
                disabled=selected_plan.generating_tasks,
                icon_name='ui/sparkles',
            )
        else:
            draw_ghost_button(
                painter,
                gen_rect,
                '',
                color=theme.icon_active if gen_hot else theme.icon,
                hovered=gen_hot,
                disabled=selected_plan.generating_tasks,
                icon_name='ui/sparkles',
            )

    if 'archive_btn' in widgets:
        arch_rect: pygame.Rect = widgets['archive_btn']
        arch_hot = mouse_pos is not None and arch_rect.collidepoint(mouse_pos)
        if selected_plan.archived:
            draw_theme_button(
                painter,
                arch_rect,
                'Restore',
                solid=True,
                hovered=arch_hot,
                icon_name='ui/unarchive',
            )
        else:
            draw_ghost_button(
                painter,
                arch_rect,
                '',
                color=theme.icon_active if arch_hot else theme.icon,
                hovered=arch_hot,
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
    painter.surface.set_clip(effective_clip)
    try:
        state_field: pygame.Rect = widgets['edit_plan_state']
        state_active = active_field == 'plan_edit_state'
        state_hovered = (
            in_viewport and mouse_pos is not None and state_field.collidepoint(mouse_pos)
        )
        state_header_rect: pygame.Rect = widgets['plan_state_header']
        state_header_right = state_header_rect.right
        if 'checkpoint_diff' in widgets and 'checkpoint_rollback' in widgets:
            diff_rect: pygame.Rect = widgets['checkpoint_diff']
            rb_rect: pygame.Rect = widgets['checkpoint_rollback']
            state_header_right = diff_rect.left - painter.scaled_pixels(8)
            diff_hot = in_viewport and mouse_pos is not None and diff_rect.collidepoint(mouse_pos)
            rb_hot = in_viewport and mouse_pos is not None and rb_rect.collidepoint(mouse_pos)
            draw_theme_button(painter, diff_rect, 'Diff', solid=False, hovered=diff_hot)
            draw_theme_button(painter, rb_rect, 'Rollback', solid=False, hovered=rb_hot)
        if selected_plan.planned_state.strip() and not state_active:
            copy_sz = max(14, min(state_header_rect.height, painter.scaled_pixels(18)))
            state_copy_rect = pygame.Rect(
                state_header_right - copy_sz,
                state_header_rect.centery - copy_sz // 2,
                copy_sz,
                copy_sz,
            )
            if state_copy_rect.left > state_header_rect.left + painter.scaled_pixels(50):
                painter.copy_button(
                    state_copy_rect,
                    selected_plan.planned_state,
                    'Copied planned state',
                    scope='plan',
                    mouse_pos=mouse_pos,
                    accent=accent,
                    clip_rect=effective_clip,
                    icon_px=11,
                )
                state_header_right = state_copy_rect.left - painter.scaled_pixels(4)
        state_label = 'PLANNED STATE'
        if selected_plan.checkpoint_sha:
            state_label = f'PLANNED STATE · chk {selected_plan.checkpoint_sha[:7]}'
        painter.clipped(
            state_label,
            pygame.Rect(
                state_header_rect.left,
                state_header_rect.top,
                max(10, state_header_right - state_header_rect.left),
                state_header_rect.height,
            ),
            accent if state_active else theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        plan_ordered_items: list[tuple[str, str]] = []
        plan_state_md_cached = widgets.get('plan_state_markdown')
        if not state_active and selected_plan.planned_state.strip():
            state_plain = (
                plan_state_md_cached.plain_text
                if isinstance(plan_state_md_cached, MeasuredMarkdown)
                else selected_plan.planned_state
            )
            plan_ordered_items.append(('plan:state', state_plain))
        current_selected_task = selected_plan.selected_task
        current_selected_task_id = (
            current_selected_task.id if current_selected_task is not None else None
        )
        task_md_map_all = widgets.get('task_markdown', {})
        for candidate_task in selected_plan.visible_tasks(include_archived=show_archived_tasks):
            if candidate_task.id == current_selected_task_id and active_field == 'plan_edit_task':
                continue
            measured_candidate = task_md_map_all.get(candidate_task.id)
            task_plain = (
                measured_candidate.plain_text
                if isinstance(measured_candidate, MeasuredMarkdown)
                else candidate_task.instructions
            )
            if task_plain:
                plan_ordered_items.append((f'plan:task:{candidate_task.id}', task_plain))
        plan_item_order = {
            item_id: order_index for order_index, (item_id, _text) in enumerate(plan_ordered_items)
        }
        plan_selectable_lines: list[SelectableLineHit] = []

        if state_active:
            painter.wrapped_field(
                state_field,
                buffer,
                active=True,
                placeholder='Describe planned state...',
                cursor=cursor,
            )
        else:
            if state_hovered and not selected_plan.archived:
                pygame.draw.rect(
                    painter.surface,
                    theme.surface,
                    state_field.inflate(painter.scaled_pixels(8), painter.scaled_pixels(2)),
                    border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
                )
            if selected_plan.planned_state.strip() and (
                state_field.bottom >= effective_clip.top
                and state_field.top <= effective_clip.bottom
            ):
                target_inner_width = int(widgets.get('target_inner_width', state_field.width))
                measured_state = widgets.get('plan_state_markdown')
                if not isinstance(measured_state, MeasuredMarkdown):
                    measured_state = measure_markdown(
                        painter, parse_markdown(selected_plan.planned_state), target_inner_width
                    )
                state_span = selection_span_for_item(
                    painter,
                    'plan',
                    selected_plan.id,
                    'plan:state',
                    len(measured_state.plain_text),
                    plan_item_order,
                )
                draw_markdown(
                    painter,
                    measured_state,
                    state_field.left,
                    state_field.top,
                    target_inner_width,
                    effective_clip,
                    base_color=theme.muted if selected_plan.archived else theme.text,
                    link_buttons=link_buttons,
                    diagram_toggle_buttons=diagram_toggle_buttons,
                    diagram_expand_buttons=diagram_expand_buttons,
                    mouse_pos=mouse_pos,
                    copy_scope='plan',
                    selection_item_id='plan:state',
                    selection_span=state_span,
                    selection_collector=plan_selectable_lines,
                )
            else:
                painter.clipped(
                    'Add planned state... (u)', state_field, theme.muted, small=True, pad=0
                )

        draw_section_divider(painter, inner_x, inner_right, widgets['divider_state_tasks_y'])

        completed_tasks, total_tasks = _plan_task_counts(selected_plan)
        tasks_title = f'TASKS · {completed_tasks}/{total_tasks}'
        if selected_plan.status == WorkStatus.APPROVED and selected_plan.approval_countdown > 0.0:
            seconds_left = max(1, math.ceil(selected_plan.approval_countdown))
            tasks_title += f' · auto-starting in {seconds_left}s'
        tasks_header_rect: pygame.Rect = widgets['tasks_header']
        header_right_bound = tasks_header_rect.right
        for key in ('toggle_steer', 'toggle_archived_tasks'):
            if key in widgets:
                header_right_bound = min(
                    header_right_bound, widgets[key].left - painter.scaled_pixels(6)
                )
        if selected_plan.active_tasks:
            copy_sz = max(14, min(tasks_header_rect.height, painter.scaled_pixels(18)))
            tasks_copy_rect = pygame.Rect(
                header_right_bound - copy_sz,
                tasks_header_rect.centery - copy_sz // 2,
                copy_sz,
                copy_sz,
            )
            if tasks_copy_rect.left > tasks_header_rect.left + painter.scaled_pixels(50):
                tasks_payload = '\n'.join(
                    f'{idx + 1}. [{task.status.label}] {task.instructions}'
                    for idx, task in enumerate(selected_plan.active_tasks)
                )
                painter.copy_button(
                    tasks_copy_rect,
                    tasks_payload,
                    'Copied tasks',
                    scope='plan',
                    mouse_pos=mouse_pos,
                    accent=accent,
                    clip_rect=effective_clip,
                    icon_px=11,
                )
                header_right_bound = tasks_copy_rect.left - painter.scaled_pixels(4)
        painter.clipped(
            tasks_title,
            pygame.Rect(
                tasks_header_rect.left,
                tasks_header_rect.top,
                max(10, header_right_bound - tasks_header_rect.left),
                tasks_header_rect.height,
            ),
            accent if tasks_focused else theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )

        if 'toggle_steer' in widgets:
            ts_rect: pygame.Rect = widgets['toggle_steer']
            ts_hot = in_viewport and mouse_pos is not None and ts_rect.collidepoint(mouse_pos)
            steering_visible = bool(widgets.get('steering_visible', False))
            note_count = len(selected_plan.steering_notes)
            ts_label = f'Guide ({note_count})' if note_count else 'Guide'
            draw_theme_button(
                painter,
                ts_rect,
                ts_label,
                solid=False,
                hovered=ts_hot,
                active=steering_visible or bool(note_count),
            )

        if 'toggle_archived_tasks' in widgets:
            tat_rect: pygame.Rect = widgets['toggle_archived_tasks']
            tat_hot = in_viewport and mouse_pos is not None and tat_rect.collidepoint(mouse_pos)
            draw_ghost_button(
                painter,
                tat_rect,
                '',
                color=theme.icon_active if (show_archived_tasks or tat_hot) else theme.icon_muted,
                hovered=tat_hot,
                icon_name='ui/archive',
            )

        tasks_list_area: pygame.Rect = widgets['tasks_list_area']
        visible_tasks = selected_plan.visible_tasks(include_archived=show_archived_tasks)
        selected_task = selected_plan.selected_task
        selected_task_id = selected_task.id if selected_task is not None else None
        tasks_by_id = {task.id: task for task in visible_tasks}
        task_rows: list[tuple[str, pygame.Rect, pygame.Rect]] = widgets.get('task_rows', [])
        task_row_lines: dict[str, tuple[list[str], int, int]] = widgets.get('task_row_lines', {})
        task_dev_banners: dict[str, pygame.Rect] = widgets.get('task_deviation_banners', {})
        task_dev_acks: dict[str, pygame.Rect] = widgets.get('task_deviation_acks', {})
        if not visible_tasks:
            empty_tasks = (
                'All tasks archived'
                if selected_plan.archived_task_count > 0 and not show_archived_tasks
                else 'No tasks yet · add below (t) or generate (Shift+G)'
            )
            painter.centered(empty_tasks, tasks_list_area, theme.muted, small=True)
        else:
            micro_icon_size = painter.scaled_pixels(ICON_MICRO_PX)
            pad_left = painter.scaled_pixels(8)
            pad_right = painter.scaled_pixels(8)
            hovered_task_idx = (
                hovered_vertical_row_index(mouse_pos, [r for _id, r, _s in task_rows])
                if in_viewport
                else None
            )
            for row_idx, (task_id, row_rect, status_rect) in enumerate(task_rows):
                task = tasks_by_id.get(task_id)
                if task is None:
                    continue
                is_selected = task.id == selected_task_id
                is_hovered = row_idx == hovered_task_idx
                status_hovered = (
                    in_viewport and mouse_pos is not None and status_rect.collidepoint(mouse_pos)
                )
                task_status_color = theme.status(task.status.value)

                draw_list_row_bg(
                    painter,
                    row_rect,
                    selected=is_selected,
                    focused=tasks_focused and is_selected,
                    hovered=is_hovered,
                    accent=(task_status_color if task.status == WorkStatus.IN_PROGRESS else accent),
                )

                text_left = row_rect.left + pad_left
                text_right = row_rect.right - pad_right
                text_width = max(20, text_right - text_left)
                is_editing_task = is_selected and active_field == 'plan_edit_task'
                line_meta = task_row_lines.get(task.id)
                if line_meta is not None:
                    wrapped_lines, line_height, pad_top = line_meta
                else:
                    pad_top = painter.scaled_pixels(5)
                    wrapped_lines, line_height = wrap_task_text(
                        task.instructions,
                        text_width,
                        metrics_for_scale(painter.scale),
                        painter=painter,
                    )

                task_dev_rect = task_dev_banners.get(task.id)
                task_ack_rect = task_dev_acks.get(task.id)
                if is_editing_task:
                    editor_bottom_limit = (
                        task_dev_rect.top - painter.scaled_pixels(4)
                        if task_dev_rect is not None
                        else status_rect.top - painter.scaled_pixels(2)
                    )
                    instruction_rect = pygame.Rect(
                        text_left,
                        row_rect.top + painter.scaled_pixels(3),
                        text_width,
                        max(18, editor_bottom_limit - (row_rect.top + painter.scaled_pixels(3))),
                    )
                    painter.wrapped_field(
                        instruction_rect,
                        buffer,
                        active=True,
                        placeholder='Task instructions...',
                        cursor=cursor,
                    )
                else:
                    text_color = theme.muted if task.archived else theme.text
                    line_clip = effective_clip.clip(
                        pygame.Rect(text_left, row_rect.top, text_width, row_rect.height)
                    )
                    task_md_map = widgets.get('task_markdown', {})
                    measured_task = task_md_map.get(task.id)
                    painter.surface.set_clip(line_clip)
                    try:
                        if isinstance(measured_task, MeasuredMarkdown):
                            task_item_id = f'plan:task:{task.id}'
                            task_span = selection_span_for_item(
                                painter,
                                'plan',
                                selected_plan.id,
                                task_item_id,
                                len(measured_task.plain_text),
                                plan_item_order,
                            )
                            draw_markdown(
                                painter,
                                measured_task,
                                text_left,
                                row_rect.top + pad_top,
                                text_width,
                                line_clip,
                                base_color=text_color,
                                link_buttons=link_buttons,
                                diagram_toggle_buttons=diagram_toggle_buttons,
                                diagram_expand_buttons=diagram_expand_buttons,
                                mouse_pos=mouse_pos,
                                copy_scope='plan',
                                selection_item_id=task_item_id,
                                selection_span=task_span,
                                selection_collector=plan_selectable_lines,
                            )
                        else:
                            for line_idx, line_text in enumerate(wrapped_lines):
                                if not line_text:
                                    continue
                                surf = painter.glyphs(painter.small_font, line_text, text_color)
                                line_y = (
                                    row_rect.top
                                    + pad_top
                                    + line_idx * line_height
                                    + (line_height - surf.get_height()) // 2
                                )
                                painter.surface.blit(surf, (text_left, line_y))
                    finally:
                        painter.surface.set_clip(effective_clip)
                    if task.instructions:
                        task_copy_sz = painter.scaled_pixels(18)
                        task_copy_rect = pygame.Rect(
                            row_rect.right - task_copy_sz - painter.scaled_pixels(4),
                            row_rect.top + painter.scaled_pixels(4),
                            task_copy_sz,
                            task_copy_sz,
                        )
                        painter.copy_button(
                            task_copy_rect,
                            task.instructions,
                            'Copied task',
                            scope='plan',
                            mouse_pos=mouse_pos,
                            accent=accent,
                            idle_visible=is_hovered,
                            clip_rect=effective_clip,
                            icon_px=11,
                        )

                if task_dev_rect is not None and task_ack_rect is not None and task.deviations:
                    unack = task.unacknowledged_deviations
                    latest_dev = unack[0] if unack else task.deviations[-1]
                    dev_color = theme.warning if unack else theme.color('status_complete')
                    dev_hovered = (
                        in_viewport
                        and mouse_pos is not None
                        and task_dev_rect.collidepoint(mouse_pos)
                    )
                    ack_hovered = (
                        in_viewport
                        and mouse_pos is not None
                        and task_ack_rect.collidepoint(mouse_pos)
                    )
                    painter.box(
                        task_dev_rect,
                        border=dev_color,
                        fill=theme.selected_row
                        if (dev_hovered and not ack_hovered)
                        else theme.surface,
                        radius=painter.scaled_pixels(5),
                    )
                    dev_icon_x = task_dev_rect.left + painter.scaled_pixels(11)
                    painter.icon(
                        'ui/warning' if unack else 'ui/check',
                        (dev_icon_x, task_dev_rect.centery),
                        painter.scaled_pixels(ICON_INLINE_PX),
                        dev_color,
                    )
                    dev_text_left = task_dev_rect.left + painter.scaled_pixels(23)
                    dev_text_rect = pygame.Rect(
                        dev_text_left,
                        task_dev_rect.top,
                        max(20, task_ack_rect.left - dev_text_left - painter.scaled_pixels(6)),
                        task_dev_rect.height,
                    )
                    painter.clipped(latest_dev.summary, dev_text_rect, dev_color, small=True, pad=0)
                    draw_theme_button(
                        painter,
                        task_ack_rect,
                        'Ack' if unack else 'View',
                        solid=bool(unack),
                        hovered=ack_hovered,
                    )

                meta_y = status_rect.top
                meta_h = status_rect.height
                meta_x = text_left
                if task.archived:
                    status_label = 'Archived'
                    status_text_color = theme.color('status_archived')
                else:
                    status_label = task.status.label
                    status_text_color = (
                        theme.muted if task.status == WorkStatus.PLANNING else task_status_color
                    )

                status_surf = painter.glyphs(painter.hint_font, status_label, status_text_color)
                status_draw_y = meta_y + (meta_h - status_surf.get_height()) // 2
                painter.surface.blit(status_surf, (meta_x, status_draw_y))
                if status_hovered and not task.archived:
                    underline_y = min(row_rect.bottom - 1, status_draw_y + status_surf.get_height())
                    pygame.draw.line(
                        painter.surface,
                        status_text_color,
                        (meta_x, underline_y),
                        (meta_x + status_surf.get_width(), underline_y),
                        1,
                    )
                meta_x += status_surf.get_width()

                dev_count = len(task.unacknowledged_deviations)
                if dev_count > 0:
                    sep_surf = painter.glyphs(painter.hint_font, ' · ', theme.muted)
                    if meta_x + sep_surf.get_width() + micro_icon_size < text_right:
                        painter.surface.blit(
                            sep_surf, (meta_x, meta_y + (meta_h - sep_surf.get_height()) // 2)
                        )
                        meta_x += sep_surf.get_width()
                        painter.icon(
                            'ui/warning',
                            (meta_x + micro_icon_size // 2, meta_y + meta_h // 2),
                            micro_icon_size,
                            theme.warning,
                        )
                        meta_x += micro_icon_size + painter.scaled_pixels(3)
                        dev_label = '1 deviation' if dev_count == 1 else f'{dev_count} deviations'
                        dev_rect = pygame.Rect(meta_x, meta_y, max(0, text_right - meta_x), meta_h)
                        if dev_rect.width >= painter.scaled_pixels(20):
                            painter.clipped(
                                dev_label,
                                dev_rect,
                                theme.warning,
                                small=True,
                                pad=0,
                                font=painter.hint_font,
                            )
                            meta_x += painter._measure_text(painter.hint_font, dev_label)

                crew_tag, crew_active = task_crew_tag(task)
                if crew_tag and not is_editing_task:
                    sep_surf = painter.glyphs(painter.hint_font, ' · ', theme.muted)
                    crew_color = theme.accent if crew_active else theme.muted
                    if meta_x + sep_surf.get_width() < text_right - painter.scaled_pixels(20):
                        painter.surface.blit(
                            sep_surf, (meta_x, meta_y + (meta_h - sep_surf.get_height()) // 2)
                        )
                        meta_x += sep_surf.get_width()
                        crew_rect = pygame.Rect(meta_x, meta_y, max(0, text_right - meta_x), meta_h)
                        painter.clipped(
                            crew_tag,
                            crew_rect,
                            crew_color,
                            small=True,
                            pad=0,
                            font=painter.hint_font,
                        )
                        meta_x += painter._measure_text(painter.hint_font, crew_tag)

                task_duration = format_timing_pill_label(task.timing)
                if task_duration and not is_editing_task:
                    sep_surf = painter.glyphs(painter.hint_font, ' · ', theme.muted)
                    if meta_x + sep_surf.get_width() < text_right - painter.scaled_pixels(18):
                        painter.surface.blit(
                            sep_surf, (meta_x, meta_y + (meta_h - sep_surf.get_height()) // 2)
                        )
                        meta_x += sep_surf.get_width()
                        dur_rect = pygame.Rect(meta_x, meta_y, max(0, text_right - meta_x), meta_h)
                        painter.clipped(
                            task_duration,
                            dur_rect,
                            theme.muted,
                            small=True,
                            pad=0,
                            font=painter.hint_font,
                        )
        if 'timing_header' in widgets:
            if 'divider_timing_y' in widgets:
                draw_section_divider(painter, inner_x, inner_right, widgets['divider_timing_y'])
            draw_timing_section(
                painter,
                widgets['timing_header'],
                widgets.get('timing_box'),
                timing=selected_plan.timing,
                rows=widgets.get('timing_rows', []),
                expanded=timing_expanded,
                mouse_pos=mouse_pos,
                accent=accent,
                in_viewport=in_viewport,
            )
    finally:
        painter.surface.set_clip(previous_clip)

    if plan_ordered_items:
        painter.register_selectable_document(
            SelectableDocumentGeometry(
                surface='plan',
                scope_id=selected_plan.id,
                clip_rect=effective_clip.copy(),
                ordered_items=tuple(plan_ordered_items),
                lines=tuple(plan_selectable_lines),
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
            scroll_target='plan_detail',
        )

    if 'rollback_banner' in widgets and selected_plan.checkpoint_sha:
        rb_banner: pygame.Rect = widgets['rollback_banner']
        rb_cancel: pygame.Rect = widgets['rollback_cancel']
        rb_confirm: pygame.Rect = widgets['rollback_confirm']
        err_color = theme.color('status_errored')
        painter.box(rb_banner, border=err_color, fill=theme.surface)
        msg_rect = pygame.Rect(
            rb_banner.left + painter.scaled_pixels(8),
            rb_banner.top,
            max(20, rb_cancel.left - rb_banner.left - painter.scaled_pixels(14)),
            rb_banner.height,
        )
        painter.clipped(
            f'Reset working tree to checkpoint {selected_plan.checkpoint_sha[:7]}?',
            msg_rect,
            theme.warning,
            small=True,
            pad=0,
        )
        draw_theme_button(
            painter,
            rb_cancel,
            'Cancel',
            solid=False,
            hovered=mouse_pos is not None and rb_cancel.collidepoint(mouse_pos),
        )
        draw_theme_button(
            painter,
            rb_confirm,
            'Confirm Rollback',
            solid=True,
            hovered=mouse_pos is not None and rb_confirm.collidepoint(mouse_pos),
        )

    if 'steer_notes_rect' in widgets and selected_plan.steering_notes:
        notes_rect: pygame.Rect = widgets['steer_notes_rect']
        joined = ' · '.join(selected_plan.steering_notes[-2:])
        prefix = f'Queued ({len(selected_plan.steering_notes)}): '
        painter.clipped(
            f'{prefix}{joined}', notes_rect, accent, small=True, pad=2, font=painter.hint_font
        )

    if 'steer_input' in widgets:
        steer_input: pygame.Rect = widgets['steer_input']
        steer_active = active_field == 'plan_steer'
        painter.field(
            steer_input,
            buffer if steer_active else '',
            active=steer_active,
            placeholder='Guide agent for next task... (i)',
            cursor=cursor if steer_active else None,
        )
        ss_rect: pygame.Rect = widgets['steer_send']
        ss_hot = mouse_pos is not None and ss_rect.collidepoint(mouse_pos)
        draw_theme_button(
            painter, ss_rect, 'Guide', solid=False, hovered=ss_hot, active=steer_active
        )

    new_task_input: pygame.Rect = widgets['new_task_input']
    task_input_active = active_field == 'plan_task_input'
    painter.field(
        new_task_input,
        buffer if task_input_active else '',
        active=task_input_active,
        placeholder='Add task instructions... (t)',
        cursor=cursor if task_input_active else None,
    )
    add_rect: pygame.Rect = widgets['add_task']
    add_hot = mouse_pos is not None and add_rect.collidepoint(mouse_pos)
    draw_theme_button(
        painter, add_rect, 'Add', solid=False, hovered=add_hot, active=task_input_active
    )
