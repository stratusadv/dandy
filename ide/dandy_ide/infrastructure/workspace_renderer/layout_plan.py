from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning import Plan, SpecificationLibrary, Task, WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
    EXPLORE_ROW_GAP,
    EXPLORE_ROW_HEIGHT,
    PANEL_LIST_PADDING,
)
from dandy_ide.infrastructure.workspace_renderer.markdown_measure import (
    MeasuredMarkdown,
    WrapCache,
    measure_markdown_text,
    measured_markdown_lines,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.planning_timing_ui import (
    build_plan_timing_rows,
    format_timing_pill_label,
    measure_timing_box_height,
)

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_PLAN_LAYOUT_CACHE_LIMIT = 32


def task_crew_tag(task: Task) -> tuple[str, bool]:
    """Return (label, is_active) for the optional pit-crew scouting tag on a task row."""
    if task.archived or task.status in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS):
        return '', False
    if task.scouting:
        return 'Scouting…', True
    if task.brief is not None:
        return 'Scouted', False
    return '', False


def wrap_task_text(
    text: str, max_width: int, metrics: Metrics, painter: 'Painter | None' = None
) -> tuple[list[str], int]:
    """Return (wrapped_lines, line_height) for a Plan task row."""
    effective_width = max(20, max_width)
    if painter is not None:
        font = painter.small_font
        line_height = font.get_height() + painter.scaled_pixels(3)
        lines = painter._wrap(text, effective_width, font, max_lines=None)
        return lines or [''], line_height
    char_w = max(5, metrics.scaled_pixels(7))
    line_height = max(14, metrics.scaled_pixels(20))
    max_chars = max(1, effective_width // char_w)
    lines: list[str] = []
    for paragraph in text.split('\n'):
        current = ''
        for word in paragraph.split(' '):
            candidate = word if not current else f'{current} {word}'
            if len(candidate) <= max_chars or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [''], line_height


def _compact_widgets(
    panel_rect: pygame.Rect,
    view_state: PanelViewState,
    library: SpecificationLibrary,
    metrics: Metrics,
) -> PanelWidgets:
    pad_x = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.width // 2))
    pad_y = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.height // 2))
    inner_left = panel_rect.left + pad_x
    inner_width = max(0, panel_rect.width - 2 * pad_x)

    compact_area = pygame.Rect(
        inner_left, panel_rect.top + pad_y, inner_width, max(0, panel_rect.height - 2 * pad_y)
    )

    spec = library.selected_spec
    active_plans = spec.visible_plans(include_archived=False) if spec is not None else []
    row_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
    row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
    compact_divider_gap = metrics.scaled_pixels(8)
    rows: list[tuple[str, pygame.Rect]] = []
    compact_divider_y: int | None = None
    has_open_row = False
    cursor_y = compact_area.top
    for plan in active_plans:
        if plan.status == WorkStatus.COMPLETE and has_open_row and compact_divider_y is None:
            if cursor_y + compact_divider_gap + row_height > compact_area.bottom:
                break
            compact_divider_y = cursor_y + (compact_divider_gap - row_gap) // 2
            cursor_y += compact_divider_gap
        if cursor_y + row_height > compact_area.bottom:
            break
        rows.append((plan.id, pygame.Rect(inner_left, cursor_y, inner_width, row_height)))
        if plan.status != WorkStatus.COMPLETE:
            has_open_row = True
        cursor_y += row_height + row_gap

    result: PanelWidgets = {
        'view_state': view_state,
        'compact_area': compact_area,
        'compact_rows': rows,
    }
    if compact_divider_y is not None:
        result['compact_divider_y'] = compact_divider_y
    return result


def _build_plan_list_geometry(
    container: pygame.Rect, visible_plans: list[Plan], metrics: Metrics, scroll: int
) -> tuple[
    list[tuple[str, pygame.Rect]], list[tuple[str, pygame.Rect]], pygame.Rect, int, int, int
]:
    pad_x = metrics.scaled_pixels(PANEL_LIST_PADDING)
    pad_top = metrics.scaled_pixels(PANEL_LIST_PADDING)
    pad_bottom = metrics.scaled_pixels(PANEL_LIST_PADDING)
    row_height = metrics.card_height
    row_gap = metrics.card_gap
    step = row_height + row_gap
    divider_h_mid = metrics.scaled_pixels(20)
    divider_h_top = metrics.scaled_pixels(18)
    list_area = pygame.Rect(
        container.left + pad_x,
        container.top + pad_top,
        max(20, container.width - 2 * pad_x),
        max(0, container.height - pad_top - pad_bottom),
    )
    has_completed = any(
        not plan.archived and plan.status == WorkStatus.COMPLETE for plan in visible_plans
    )
    has_archived = any(plan.archived for plan in visible_plans)
    divider_count = int(has_completed) + int(has_archived)
    if list_area.height < row_height:
        capacity = 0
    elif divider_count > 0:
        divider_budget = divider_count * (divider_h_mid + row_gap)
        effective_height = max(0, list_area.height - divider_budget)
        if effective_height >= row_height:
            capacity = max(1, (effective_height + row_gap) // max(1, step))
        elif list_area.height >= divider_h_top + row_gap + row_height:
            capacity = 1
        else:
            capacity = 0
    else:
        capacity = max(0, (list_area.height + row_gap) // max(1, step))
    total = len(visible_plans)
    clamped_scroll = max(0, min(scroll, max(0, total - max(1, capacity))))
    needs_scrollbar = capacity > 0 and total > capacity
    row_width = max(20, list_area.width - (metrics.scaled_pixels(10) if needs_scrollbar else 0))
    rects: list[tuple[str, pygame.Rect]] = []
    section_dividers: list[tuple[str, pygame.Rect]] = []
    completed_divider_placed = False
    archived_divider_placed = False
    cursor_y = list_area.top
    for plan in visible_plans[clamped_scroll:]:
        if (
            not plan.archived
            and plan.status == WorkStatus.COMPLETE
            and not completed_divider_placed
        ):
            div_h = divider_h_mid if rects else divider_h_top
            if cursor_y + div_h + row_gap + row_height > list_area.bottom:
                break
            section_dividers.append(
                ('COMPLETED', pygame.Rect(list_area.left, cursor_y, row_width, div_h))
            )
            cursor_y += div_h + row_gap
            completed_divider_placed = True
        elif plan.archived and not archived_divider_placed:
            div_h = divider_h_mid if rects else divider_h_top
            if cursor_y + div_h + row_gap + row_height > list_area.bottom:
                break
            section_dividers.append(
                ('ARCHIVED', pygame.Rect(list_area.left, cursor_y, row_width, div_h))
            )
            cursor_y += div_h + row_gap
            archived_divider_placed = True
        if cursor_y + row_height > list_area.bottom:
            break
        rects.append((plan.id, pygame.Rect(list_area.left, cursor_y, row_width, row_height)))
        cursor_y += step
    return rects, section_dividers, list_area, total, capacity, clamped_scroll


def widgets(
    panel_rect: pygame.Rect,
    header_rect: pygame.Rect,
    view_state: PanelViewState,
    library: SpecificationLibrary,
    metrics: Metrics,
    creating_plan: bool = False,
    agent_running: bool = False,
    show_archived: bool = False,
    show_archived_tasks: bool = False,
    target_panel_width: int | None = None,
    list_scroll: int = 0,
    detail_scroll: int = 0,
    steering_open: bool = False,
    active_field: str | None = None,
    pending_rollback_plan_id: str | None = None,
    painter: 'Painter | None' = None,
    diagram_source_keys: AbstractSet[str] | None = None,
    timing_expanded: bool = False,
) -> PanelWidgets:
    padding = metrics.padding
    gap = metrics.gap
    out: PanelWidgets = {'view_state': view_state}
    specification = library.selected_spec

    if view_state == PanelViewState.COMPACT:
        return _compact_widgets(panel_rect, view_state, library, metrics)

    visible_plans = (
        specification.visible_plans(include_archived=show_archived)
        if specification is not None
        else []
    )

    if view_state == PanelViewState.INFO:
        cards, section_dividers, list_area, total, capacity, _ = _build_plan_list_geometry(
            panel_rect, visible_plans, metrics, list_scroll
        )
        effective_target_width = (
            max(panel_rect.width, target_panel_width)
            if target_panel_width is not None
            else panel_rect.width
        )
        out.update(
            {
                'list_area': list_area,
                'list_total': total,
                'list_capacity': capacity,
                'cards': cards,
                'section_dividers': section_dividers,
                'target_card_width': max(
                    20, effective_target_width - 2 * metrics.scaled_pixels(PANEL_LIST_PADDING)
                ),
            }
        )
        return out

    if specification is None or not specification.is_valid:
        out['locked'] = True
        btn_w = metrics.scaled_pixels(112)
        btn_h = metrics.button_height
        out['open_spec'] = pygame.Rect(
            panel_rect.centerx - btn_w // 2,
            panel_rect.centery + metrics.scaled_pixels(18),
            btn_w,
            btn_h,
        )
        return out

    cell_width = header_rect.height
    new_plan_button = pygame.Rect(
        header_rect.right - cell_width, header_rect.top, cell_width, header_rect.height
    )
    out['new_plan'] = new_plan_button

    archived_count = specification.archived_plan_count
    if archived_count > 0 or show_archived:
        out['toggle_archived'] = pygame.Rect(
            new_plan_button.left - cell_width, header_rect.top, cell_width, header_rect.height
        )

    list_width = max(
        metrics.scaled_pixels(172), min(metrics.scaled_pixels(236), int(panel_rect.width * 0.30))
    )
    list_pane = pygame.Rect(panel_rect.left, panel_rect.top, list_width, panel_rect.height)
    detail_pane = pygame.Rect(
        list_pane.right + 1,
        panel_rect.top,
        max(0, panel_rect.right - list_pane.right - 1),
        panel_rect.height,
    )
    out['list_pane'] = list_pane
    out['detail_pane'] = detail_pane
    out['search'] = pygame.Rect(
        header_rect.left, header_rect.top, list_pane.width, header_rect.height
    )

    effective_target_width = (
        max(panel_rect.width, target_panel_width)
        if target_panel_width is not None
        else panel_rect.width
    )
    target_list_width = max(
        metrics.scaled_pixels(172),
        min(metrics.scaled_pixels(236), int(effective_target_width * 0.30)),
    )
    target_detail_width = max(0, effective_target_width - target_list_width - 1)
    out['target_inner_width'] = max(40, target_detail_width - 2 * padding)
    out['target_card_width'] = max(
        20, target_list_width - 2 * metrics.scaled_pixels(PANEL_LIST_PADDING)
    )

    base_rows, section_dividers, list_area, total, capacity, _ = _build_plan_list_geometry(
        list_pane, visible_plans, metrics, list_scroll
    )
    btn_size = metrics.scaled_pixels(16)
    btn_gap = metrics.scaled_pixels(2)
    btn_bottom_pad = metrics.scaled_pixels(4)
    plan_rows: list[tuple[str, pygame.Rect, pygame.Rect, pygame.Rect]] = []
    for plan_id, row_rect in base_rows:
        btn_y = row_rect.bottom - btn_bottom_pad - btn_size
        demote_rect = pygame.Rect(
            row_rect.right - btn_size - metrics.scaled_pixels(4), btn_y, btn_size, btn_size
        )
        promote_rect = pygame.Rect(demote_rect.left - btn_size - btn_gap, btn_y, btn_size, btn_size)
        plan_rows.append((plan_id, row_rect, promote_rect, demote_rect))
    out.update(
        {
            'list_area': list_area,
            'list_total': total,
            'list_capacity': capacity,
            'plan_rows': plan_rows,
            'section_dividers': section_dividers,
        }
    )

    detail_header = pygame.Rect(
        detail_pane.left, detail_pane.top, detail_pane.width, metrics.detail_header_height
    )
    out['detail_header'] = detail_header

    inner_x = detail_pane.left + padding
    inner_width = max(40, detail_pane.width - 2 * padding)
    selected_plan = specification.selected_plan
    if selected_plan is not None and selected_plan.archived and not show_archived:
        selected_plan = None

    if creating_plan or (selected_plan is None and archived_count == 0):
        name_header_top = detail_header.bottom + metrics.section_gap + metrics.scaled_pixels(4)
        out['new_plan_name_header'] = pygame.Rect(
            inner_x, name_header_top, inner_width, metrics.section_header_height
        )
        name_field = pygame.Rect(
            inner_x,
            name_header_top + metrics.section_header_height + metrics.section_label_gap,
            inner_width,
            metrics.input_height,
        )
        state_header_top = name_field.bottom + metrics.section_gap
        out['new_plan_state_header'] = pygame.Rect(
            inner_x, state_header_top, inner_width, metrics.section_header_height
        )
        state_field_top = (
            state_header_top + metrics.section_header_height + metrics.section_label_gap
        )
        max_new_state_h = max(
            metrics.scaled_pixels(72),
            detail_pane.bottom
            - padding
            - metrics.button_height
            - metrics.section_gap
            - state_field_top,
        )
        state_field = pygame.Rect(
            inner_x, state_field_top, inner_width, min(metrics.scaled_pixels(156), max_new_state_h)
        )
        submit_button = pygame.Rect(
            inner_x,
            state_field.bottom + metrics.section_gap,
            metrics.scaled_pixels(116),
            metrics.button_height,
        )
        out['new_plan_name'] = name_field
        out['new_plan_state'] = state_field
        out['submit_plan'] = submit_button
        return out

    if selected_plan is None:
        out['all_archived'] = True
        return out

    ctrl_h = metrics.scaled_pixels(22)
    ctrl_y = detail_header.centery - ctrl_h // 2
    ctrl_gap = metrics.scaled_pixels(6)
    right_cursor = detail_header.right - padding
    title_min_width = metrics.scaled_pixels(84)
    title_left = inner_x

    archive_width = (
        metrics.scaled_pixels(88) if selected_plan.archived else metrics.scaled_pixels(26)
    )
    if right_cursor - archive_width >= title_left + title_min_width:
        arch_rect = pygame.Rect(right_cursor - archive_width, ctrl_y, archive_width, ctrl_h)
        out['archive_btn'] = arch_rect
        right_cursor = arch_rect.left - ctrl_gap

    if not selected_plan.archived and selected_plan.is_valid:
        has_tasks = bool(selected_plan.active_tasks)
        avail_gen = right_cursor - (title_left + title_min_width)
        if not has_tasks and avail_gen >= metrics.scaled_pixels(92):
            gen_w = metrics.scaled_pixels(92)
        elif avail_gen >= metrics.scaled_pixels(26):
            gen_w = metrics.scaled_pixels(26)
        else:
            gen_w = 0
        if gen_w > 0:
            gen_rect = pygame.Rect(right_cursor - gen_w, ctrl_y, gen_w, ctrl_h)
            out['generate_tasks'] = gen_rect
            right_cursor = gen_rect.left - ctrl_gap

    in_countdown = (
        selected_plan.status == WorkStatus.APPROVED and selected_plan.approval_countdown > 0.0
    )
    is_running = agent_running or selected_plan.status == WorkStatus.IN_PROGRESS
    if is_running:
        halt_w = metrics.scaled_pixels(58)
        if right_cursor - halt_w >= title_left + title_min_width:
            out['halt_agent'] = pygame.Rect(right_cursor - halt_w, ctrl_y, halt_w, ctrl_h)
            right_cursor = out['halt_agent'].left - ctrl_gap
    elif in_countdown:
        cancel_w = metrics.scaled_pixels(84)
        if right_cursor - cancel_w >= title_left + title_min_width:
            out['cancel_approval_btn'] = pygame.Rect(
                right_cursor - cancel_w, ctrl_y, cancel_w, ctrl_h
            )
            right_cursor = out['cancel_approval_btn'].left - ctrl_gap
    elif not selected_plan.archived and selected_plan.status != WorkStatus.COMPLETE:
        approve_w = metrics.scaled_pixels(70)
        if right_cursor - approve_w >= title_left + title_min_width:
            out['approve_btn'] = pygame.Rect(right_cursor - approve_w, ctrl_y, approve_w, ctrl_h)
            right_cursor = out['approve_btn'].left - ctrl_gap

    pill_h = metrics.scaled_pixels(22)
    pill_w = metrics.scaled_pixels(86)
    if right_cursor - pill_w >= title_left + title_min_width:
        out['status_btn'] = pygame.Rect(
            right_cursor - pill_w, detail_header.centery - pill_h // 2, pill_w, pill_h
        )
        right_cursor = out['status_btn'].left - ctrl_gap

    duration_label = format_timing_pill_label(selected_plan.timing)
    if duration_label:
        duration_w = max(
            metrics.scaled_pixels(46),
            (
                painter._measure_text(painter.hint_font, duration_label) + metrics.scaled_pixels(16)
                if painter is not None
                else len(duration_label) * metrics.scaled_pixels(7) + metrics.scaled_pixels(14)
            ),
        )
        if right_cursor - duration_w >= title_left + title_min_width:
            out['duration_pill'] = pygame.Rect(
                right_cursor - duration_w, detail_header.centery - pill_h // 2, duration_w, pill_h
            )
            right_cursor = out['duration_pill'].left - ctrl_gap

    out['edit_plan_name'] = pygame.Rect(
        title_left, ctrl_y, max(36, right_cursor - title_left), ctrl_h
    )

    section_gap = metrics.scaled_pixels(12)
    section_header_height = metrics.section_header_height
    section_label_gap = metrics.section_label_gap
    has_timing_section = selected_plan.timing.has_data
    timing_rows = build_plan_timing_rows(selected_plan) if has_timing_section else []
    timing_box_h = measure_timing_box_height(metrics, len(timing_rows)) if timing_expanded else 0
    timing_section_h = 0
    if has_timing_section:
        timing_section_h = section_gap + section_header_height
        if timing_expanded:
            timing_section_h += section_label_gap + timing_box_h
    viewport_pad_y = max(0, section_gap - 1)
    scrollbar_lane = metrics.scaled_pixels(10)

    bottom_cursor = detail_pane.bottom - padding

    add_task_width = metrics.scaled_pixels(58)
    new_task_input = pygame.Rect(
        inner_x,
        bottom_cursor - metrics.input_height,
        max(40, inner_width - add_task_width - gap),
        metrics.input_height,
    )
    add_task_button = pygame.Rect(
        new_task_input.right + gap, new_task_input.top, add_task_width, metrics.input_height
    )
    out['new_task_input'] = new_task_input
    out['add_task'] = add_task_button
    bottom_cursor = new_task_input.top - gap

    steering_visible = (
        steering_open
        or is_running
        or in_countdown
        or bool(selected_plan.steering_notes)
        or active_field == 'plan_steer'
    )
    out['steering_visible'] = steering_visible
    if steering_visible:
        steer_send_width = metrics.scaled_pixels(58)
        steer_input = pygame.Rect(
            inner_x,
            bottom_cursor - metrics.input_height,
            max(40, inner_width - steer_send_width - gap),
            metrics.input_height,
        )
        steer_send = pygame.Rect(
            steer_input.right + gap, steer_input.top, steer_send_width, metrics.input_height
        )
        out['steer_input'] = steer_input
        out['steer_send'] = steer_send
        bottom_cursor = steer_input.top - metrics.scaled_pixels(4)
        if selected_plan.steering_notes:
            notes_h = metrics.scaled_pixels(18)
            out['steer_notes_rect'] = pygame.Rect(
                inner_x, bottom_cursor - notes_h, inner_width, notes_h
            )
            bottom_cursor -= notes_h + metrics.scaled_pixels(4)
        bottom_cursor -= metrics.scaled_pixels(4)

    selected_task = selected_plan.selected_task
    viewport_top = detail_header.bottom + 1
    min_viewport_height = metrics.scaled_pixels(96)
    headroom = bottom_cursor - viewport_top

    if (
        pending_rollback_plan_id == selected_plan.id
        and selected_plan.checkpoint_sha
        and headroom >= min_viewport_height + metrics.scaled_pixels(48)
    ):
        rb_h = metrics.scaled_pixels(44)
        rb_banner = pygame.Rect(inner_x, bottom_cursor - rb_h, inner_width, rb_h)
        rb_btn_h = metrics.scaled_pixels(22)
        rb_btn_y = rb_banner.centery - rb_btn_h // 2
        rb_confirm_w = metrics.scaled_pixels(124)
        rb_cancel_w = metrics.scaled_pixels(56)
        rb_gap = metrics.scaled_pixels(6)
        rb_confirm = pygame.Rect(
            rb_banner.right - metrics.scaled_pixels(6) - rb_confirm_w,
            rb_btn_y,
            rb_confirm_w,
            rb_btn_h,
        )
        rb_cancel = pygame.Rect(
            rb_confirm.left - rb_gap - rb_cancel_w, rb_btn_y, rb_cancel_w, rb_btn_h
        )
        out['rollback_banner'] = rb_banner
        out['rollback_cancel'] = rb_cancel
        out['rollback_confirm'] = rb_confirm
        bottom_cursor = rb_banner.top - gap
        headroom -= rb_h + gap

    detail_viewport = pygame.Rect(
        detail_pane.left, viewport_top, detail_pane.width, max(40, bottom_cursor - viewport_top)
    )
    out['detail_viewport'] = detail_viewport

    visible_tasks = selected_plan.visible_tasks(include_archived=show_archived_tasks)
    selected_task_id = selected_task.id if selected_task is not None else None
    pad_left = metrics.scaled_pixels(8)
    pad_right = metrics.scaled_pixels(8)
    pad_top = metrics.scaled_pixels(5)
    pad_bottom = metrics.scaled_pixels(5)
    meta_gap = metrics.scaled_pixels(2)
    meta_height = metrics.scaled_pixels(15)
    dev_gap_top = metrics.scaled_pixels(6)
    dev_height = metrics.scaled_pixels(30)
    dev_gap_bottom = metrics.scaled_pixels(4)
    task_row_gap = metrics.scaled_pixels(4)

    shared_wrap_cache: WrapCache = {}

    def _measure_state_height(width: int) -> tuple[MeasuredMarkdown | None, int]:
        is_editing = active_field == 'plan_edit_state'
        min_h = metrics.scaled_pixels(120) if is_editing else metrics.scaled_pixels(26)
        if not selected_plan.planned_state.strip():
            return None, min_h
        if not is_editing and painter is not None:
            measured_md = measure_markdown_text(
                painter,
                selected_plan.planned_state,
                width,
                wrap_cache=shared_wrap_cache,
                diagram_source_keys=diagram_source_keys,
            )
            return measured_md, max(min_h, measured_md.height + metrics.scaled_pixels(6))
        lines, line_height = wrap_task_text(
            selected_plan.planned_state, width, metrics, painter=painter
        )
        return None, max(min_h, len(lines) * line_height + metrics.scaled_pixels(8))

    def _measure_tasks(
        row_width: int,
    ) -> tuple[list[tuple[str, list[str], int, int, int, MeasuredMarkdown | None]], int]:
        measured: list[tuple[str, list[str], int, int, int, MeasuredMarkdown | None]] = []
        total_h = 0
        text_width = max(40, row_width - pad_left - pad_right - metrics.scaled_pixels(4))
        for index, task in enumerate(visible_tasks):
            is_editing_task = task.id == selected_task_id and active_field == 'plan_edit_task'
            dev_extra_h = (dev_gap_top + dev_height + dev_gap_bottom) if task.deviations else 0
            gap_before_meta = 0 if task.deviations else meta_gap
            if not is_editing_task and painter is not None and task.instructions.strip():
                md_task = measure_markdown_text(
                    painter,
                    task.instructions,
                    text_width,
                    wrap_cache=shared_wrap_cache,
                    diagram_source_keys=diagram_source_keys,
                )
                line_height = painter.small_font.get_height() + painter.scaled_pixels(4)
                text_block_h = max(line_height, md_task.height)
                row_height = (
                    pad_top
                    + text_block_h
                    + dev_extra_h
                    + gap_before_meta
                    + meta_height
                    + pad_bottom
                )
                measured.append(
                    (
                        task.id,
                        measured_markdown_lines(md_task),
                        line_height,
                        text_block_h,
                        row_height,
                        md_task,
                    )
                )
            else:
                lines, line_height = wrap_task_text(
                    task.instructions, text_width, metrics, painter=painter
                )
                text_block_h = len(lines) * line_height
                if is_editing_task:
                    text_block_h = max(text_block_h, metrics.scaled_pixels(36))
                row_height = (
                    pad_top
                    + text_block_h
                    + dev_extra_h
                    + gap_before_meta
                    + meta_height
                    + pad_bottom
                )
                measured.append((task.id, lines, line_height, text_block_h, row_height, None))
            total_h += row_height
            if index > 0:
                total_h += task_row_gap
        return measured, total_h

    def _measure_detail(
        measure_width: int,
    ) -> tuple[
        MeasuredMarkdown | None,
        int,
        list[tuple[str, list[str], int, int, int, MeasuredMarkdown | None]],
        int,
        int,
    ]:
        state_md, state_h = _measure_state_height(measure_width)
        measured_tasks, tasks_total_h = _measure_tasks(measure_width)
        tasks_box_h = (
            max(metrics.scaled_pixels(48), tasks_total_h)
            if visible_tasks
            else metrics.scaled_pixels(56)
        )
        total_h = (
            viewport_pad_y
            + section_header_height
            + section_label_gap
            + state_h
            + section_gap
            + section_header_height
            + section_label_gap
            + tasks_box_h
            + timing_section_h
            + viewport_pad_y
        )
        return state_md, state_h, measured_tasks, tasks_box_h, total_h

    diagram_cache_key = frozenset(diagram_source_keys) if diagram_source_keys else ()
    plan_content_key: tuple[object, ...] = (
        selected_plan.id,
        selected_plan.planned_state,
        active_field == 'plan_edit_state',
        selected_task_id if active_field == 'plan_edit_task' else None,
        has_timing_section,
        timing_expanded,
        tuple(timing_rows),
        tuple((task.id, task.instructions, bool(task.deviations)) for task in visible_tasks),
        metrics.scale,
        diagram_cache_key,
    )

    def _measure_detail_cached(
        measure_width: int,
    ) -> tuple[
        MeasuredMarkdown | None,
        int,
        list[tuple[str, list[str], int, int, int, MeasuredMarkdown | None]],
        int,
        int,
    ]:
        if painter is None:
            return _measure_detail(measure_width)
        cache_key = (plan_content_key, measure_width)
        cached = painter._plan_layout_cache.get(cache_key)
        if cached is not None:
            painter._plan_layout_cache.move_to_end(cache_key)
            return cached  # type: ignore[return-value]
        computed = _measure_detail(measure_width)
        if len(painter._plan_layout_cache) >= _PLAN_LAYOUT_CACHE_LIMIT:
            painter._plan_layout_cache.popitem(last=False)
        painter._plan_layout_cache[cache_key] = computed
        return computed

    base_target_content_w = max(40, int(out.get('target_inner_width', inner_width)))
    scrolled_target_w = max(40, base_target_content_w - scrollbar_lane)
    state_md, state_height, measured_tasks, tasks_box_h, detail_total = _measure_detail_cached(
        scrolled_target_w
    )
    needs_detail_sb = detail_total > detail_viewport.height
    if needs_detail_sb:
        target_content_w = scrolled_target_w
    else:
        target_content_w = base_target_content_w
        state_md, state_height, measured_tasks, tasks_box_h, detail_total = _measure_detail_cached(
            target_content_w
        )
        needs_detail_sb = detail_total > detail_viewport.height
    content_width = max(40, inner_width - (scrollbar_lane if needs_detail_sb else 0))
    out['target_inner_width'] = target_content_w
    out['plan_state_markdown'] = state_md
    out['link_buttons'] = []
    out['diagram_toggle_buttons'] = []
    out['diagram_expand_buttons'] = []

    max_detail_scroll = max(0, detail_total - detail_viewport.height)
    clamped_detail_scroll = max(0, min(detail_scroll, max_detail_scroll))
    out['detail_total'] = detail_total
    out['detail_capacity'] = detail_viewport.height
    out['detail_scroll'] = clamped_detail_scroll

    content_y = viewport_pad_y
    origin_y = detail_viewport.top - clamped_detail_scroll

    plan_state_header = pygame.Rect(
        inner_x, origin_y + content_y, content_width, section_header_height
    )
    out['plan_state_header'] = plan_state_header
    if selected_plan.checkpoint_sha and not selected_plan.archived:
        chk_btn_h = max(metrics.scaled_pixels(18), section_header_height)
        chk_btn_y = plan_state_header.centery - chk_btn_h // 2
        chk_gap = metrics.scaled_pixels(4)
        rb_w = metrics.scaled_pixels(62)
        diff_w = metrics.scaled_pixels(44)
        chk_right = plan_state_header.right
        if chk_right - rb_w - diff_w - chk_gap >= plan_state_header.left + metrics.scaled_pixels(
            120
        ):
            rb_rect = pygame.Rect(chk_right - rb_w, chk_btn_y, rb_w, chk_btn_h)
            diff_rect = pygame.Rect(rb_rect.left - chk_gap - diff_w, chk_btn_y, diff_w, chk_btn_h)
            out['checkpoint_rollback'] = rb_rect
            out['checkpoint_diff'] = diff_rect

    state_top_offset = content_y + section_header_height + section_label_gap
    out['edit_plan_state'] = pygame.Rect(
        inner_x, origin_y + state_top_offset, content_width, state_height
    )
    out['edit_state_span'] = (content_y, state_top_offset + state_height)
    content_y = state_top_offset + state_height
    out['divider_state_tasks_y'] = origin_y + content_y + section_gap // 2
    content_y += section_gap

    tasks_header = pygame.Rect(inner_x, origin_y + content_y, content_width, section_header_height)
    out['tasks_header'] = tasks_header

    th_right = tasks_header.right
    if selected_plan.archived_task_count > 0 or show_archived_tasks:
        arch_t_w = metrics.scaled_pixels(22)
        out['toggle_archived_tasks'] = pygame.Rect(
            th_right - arch_t_w, tasks_header.top, arch_t_w, section_header_height
        )
        th_right = out['toggle_archived_tasks'].left - metrics.scaled_pixels(4)

    steer_label_w = (
        metrics.scaled_pixels(74) if selected_plan.steering_notes else metrics.scaled_pixels(54)
    )
    if th_right - steer_label_w >= tasks_header.left + metrics.scaled_pixels(110):
        out['toggle_steer'] = pygame.Rect(
            th_right - steer_label_w, tasks_header.top, steer_label_w, section_header_height
        )

    tasks_top_offset = content_y + section_header_height + section_label_gap
    tasks_list_area = pygame.Rect(inner_x, origin_y + tasks_top_offset, content_width, tasks_box_h)
    out['tasks_list_area'] = tasks_list_area

    task_rows: list[tuple[str, pygame.Rect, pygame.Rect]] = []
    task_row_lines: dict[str, tuple[list[str], int, int]] = {}
    task_markdown: dict[str, MeasuredMarkdown] = {}
    task_deviation_banners: dict[str, pygame.Rect] = {}
    task_deviation_acks: dict[str, pygame.Rect] = {}
    selected_task_span: tuple[int, int] | None = None
    ack_w = metrics.scaled_pixels(50)
    ack_h = metrics.scaled_pixels(20)
    task_content_y = tasks_top_offset
    for task, (_task_id, lines, line_height, text_block_h, row_height, md_task) in zip(
        visible_tasks, measured_tasks, strict=True
    ):
        if task.id == selected_task_id:
            selected_task_span = (task_content_y, task_content_y + row_height)
        row_rect = pygame.Rect(inner_x, origin_y + task_content_y, content_width, row_height)
        if row_rect.bottom > detail_viewport.top and row_rect.top < detail_viewport.bottom:
            status_label = 'Archived' if task.archived else task.status.label
            status_w = (
                painter._measure_text(painter.hint_font, status_label)
                if painter is not None
                else len(status_label) * metrics.scaled_pixels(6)
            )
            if task.deviations:
                dev_top = row_rect.top + pad_top + text_block_h + dev_gap_top
                dev_rect = pygame.Rect(
                    row_rect.left + pad_left,
                    dev_top,
                    max(40, row_rect.width - pad_left - pad_right),
                    dev_height,
                )
                ack_rect = pygame.Rect(
                    dev_rect.right - metrics.scaled_pixels(5) - ack_w,
                    dev_rect.centery - ack_h // 2,
                    ack_w,
                    ack_h,
                )
                task_deviation_banners[task.id] = dev_rect
                task_deviation_acks[task.id] = ack_rect
                meta_y = dev_rect.bottom + dev_gap_bottom
            else:
                meta_y = row_rect.top + pad_top + text_block_h + meta_gap
            max_status_w = max(24, row_rect.width - pad_left - pad_right)
            status_rect = pygame.Rect(
                row_rect.left + pad_left,
                meta_y,
                min(max(24, status_w + metrics.scaled_pixels(4)), max_status_w),
                meta_height,
            )
            task_rows.append((task.id, row_rect, status_rect))
            task_row_lines[task.id] = (lines, line_height, pad_top)
            if md_task is not None:
                task_markdown[task.id] = md_task
        task_content_y += row_height + task_row_gap

    out['task_rows'] = task_rows
    out['task_row_lines'] = task_row_lines
    out['task_markdown'] = task_markdown
    out['task_deviation_banners'] = task_deviation_banners
    out['task_deviation_acks'] = task_deviation_acks
    out['timing_rows'] = timing_rows
    if has_timing_section:
        timing_content_y = tasks_top_offset + tasks_box_h
        out['divider_timing_y'] = origin_y + timing_content_y + section_gap // 2
        timing_content_y += section_gap
        out['timing_header'] = pygame.Rect(
            inner_x, origin_y + timing_content_y, content_width, section_header_height
        )
        if timing_expanded:
            timing_box_y = timing_content_y + section_header_height + section_label_gap
            out['timing_box'] = pygame.Rect(
                inner_x, origin_y + timing_box_y, content_width, timing_box_h
            )
    out['tasks_total'] = detail_total
    out['tasks_capacity'] = detail_viewport.height
    out['tasks_scroll'] = clamped_detail_scroll
    out['selected_task_span'] = selected_task_span
    return out
