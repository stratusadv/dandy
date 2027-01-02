from collections.abc import Set as AbstractSet
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning import Specification, SpecificationLibrary, WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.layout.explore import (
    EXPLORE_ROW_GAP,
    EXPLORE_ROW_HEIGHT,
    PANEL_LIST_PADDING,
)
from dandy_ide.infrastructure.workspace_renderer.markdown.measure import (
    MeasuredMarkdown,
    WrapCache,
    measure_markdown_text,
    measured_markdown_lines,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.planning.timing_ui import (
    build_spec_timing_rows,
    measure_timing_box_height,
)
from dandy_ide.infrastructure.workspace_renderer.build.execution_ui import (
    MeasuredPlansSection,
    measure_plans_section,
)

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_SPEC_LAYOUT_CACHE_LIMIT = 32


def wrap_criterion_text(
    text: str, max_width: int, metrics: Metrics, painter: 'Painter | None' = None
) -> tuple[list[str], int]:
    """Return (wrapped_lines, line_height) for a Spec completion criterion row."""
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

    list_top = min(panel_rect.bottom - pad_y, panel_rect.top + pad_y)
    compact_area = pygame.Rect(
        inner_left, list_top, inner_width, max(0, panel_rect.bottom - pad_y - list_top)
    )

    row_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
    row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
    compact_divider_gap = metrics.scaled_pixels(8)
    rows: list[tuple[str, pygame.Rect]] = []
    compact_divider_y: int | None = None
    has_open_row = False
    cursor_y = compact_area.top
    for spec in library.active_specs:
        if spec.status == WorkStatus.COMPLETE and has_open_row and compact_divider_y is None:
            if cursor_y + compact_divider_gap + row_height > compact_area.bottom:
                break
            compact_divider_y = cursor_y + (compact_divider_gap - row_gap) // 2
            cursor_y += compact_divider_gap
        if cursor_y + row_height > compact_area.bottom:
            break
        rows.append((spec.id, pygame.Rect(inner_left, cursor_y, inner_width, row_height)))
        if spec.status != WorkStatus.COMPLETE:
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


def _build_spec_rows(
    container: pygame.Rect, visible_specs: list[Specification], metrics: Metrics, scroll: int
) -> tuple[list[tuple[str, pygame.Rect]], list[tuple[str, pygame.Rect]], pygame.Rect, int, int]:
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
        not spec.archived and spec.status == WorkStatus.COMPLETE for spec in visible_specs
    )
    has_archived = any(spec.archived for spec in visible_specs)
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

    total = len(visible_specs)
    clamped_scroll = max(0, min(scroll, max(0, total - max(1, capacity))))
    needs_scrollbar = capacity > 0 and total > capacity
    row_width = max(20, list_area.width - (metrics.scaled_pixels(10) if needs_scrollbar else 0))

    cards: list[tuple[str, pygame.Rect]] = []
    section_dividers: list[tuple[str, pygame.Rect]] = []
    completed_divider_placed = False
    archived_divider_placed = False
    cursor_y = list_area.top
    for spec in visible_specs[clamped_scroll:]:
        if (
            not spec.archived
            and spec.status == WorkStatus.COMPLETE
            and not completed_divider_placed
        ):
            div_h = divider_h_mid if cards else divider_h_top
            if cursor_y + div_h + row_gap + row_height > list_area.bottom:
                break
            section_dividers.append(
                ('COMPLETED', pygame.Rect(list_area.left, cursor_y, row_width, div_h))
            )
            cursor_y += div_h + row_gap
            completed_divider_placed = True
        elif spec.archived and not archived_divider_placed:
            div_h = divider_h_mid if cards else divider_h_top
            if cursor_y + div_h + row_gap + row_height > list_area.bottom:
                break
            section_dividers.append(
                ('ARCHIVED', pygame.Rect(list_area.left, cursor_y, row_width, div_h))
            )
            cursor_y += div_h + row_gap
            archived_divider_placed = True
        if cursor_y + row_height > list_area.bottom:
            break
        cards.append((spec.id, pygame.Rect(list_area.left, cursor_y, row_width, row_height)))
        cursor_y += step
    return cards, section_dividers, list_area, total, capacity


def widgets(
    panel_rect: pygame.Rect,
    header_rect: pygame.Rect,
    view_state: PanelViewState,
    library: SpecificationLibrary,
    metrics: Metrics,
    creating_spec: bool = False,
    agent_running: bool = False,
    show_archived: bool = False,
    target_panel_width: int | None = None,
    list_scroll: int = 0,
    detail_scroll: int = 0,
    active_field: str | None = None,
    painter: 'Painter | None' = None,
    diagram_source_keys: AbstractSet[str] | None = None,
    plans_expanded: bool = False,
    steering_open: bool = False,
    pending_rollback_spec_id: str | None = None,
    timing_expanded: bool = False,
) -> PanelWidgets:
    padding = metrics.padding
    gap = metrics.gap
    out: PanelWidgets = {'view_state': view_state}

    if view_state == PanelViewState.COMPACT:
        return _compact_widgets(panel_rect, view_state, library, metrics)

    visible_specs = library.visible_specs(include_archived=show_archived)

    if view_state == PanelViewState.INFO:
        cards, section_dividers, list_area, total, capacity = _build_spec_rows(
            panel_rect, visible_specs, metrics, list_scroll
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

    cell_width = header_rect.height
    new_button = pygame.Rect(
        header_rect.right - cell_width, header_rect.top, cell_width, header_rect.height
    )
    out['new_spec'] = new_button

    archived_count = library.archived_spec_count
    if archived_count > 0 or show_archived:
        out['toggle_archived'] = pygame.Rect(
            new_button.left - cell_width, header_rect.top, cell_width, header_rect.height
        )

    list_width = max(
        metrics.scaled_pixels(168), min(metrics.scaled_pixels(236), int(panel_rect.width * 0.29))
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
        metrics.scaled_pixels(168),
        min(metrics.scaled_pixels(236), int(effective_target_width * 0.29)),
    )
    target_detail_width = max(0, effective_target_width - target_list_width - 1)
    out['target_inner_width'] = max(40, target_detail_width - 2 * padding)
    out['target_card_width'] = max(
        20, target_list_width - 2 * metrics.scaled_pixels(PANEL_LIST_PADDING)
    )

    cards, section_dividers, list_area, total, capacity = _build_spec_rows(
        list_pane, visible_specs, metrics, list_scroll
    )
    btn_size = metrics.scaled_pixels(16)
    btn_gap = metrics.scaled_pixels(2)
    btn_bottom_pad = metrics.scaled_pixels(4)
    spec_rows: list[tuple[str, pygame.Rect, pygame.Rect, pygame.Rect]] = []
    for spec_id, row_rect in cards:
        btn_y = row_rect.bottom - btn_bottom_pad - btn_size
        demote_rect = pygame.Rect(
            row_rect.right - btn_size - metrics.scaled_pixels(4), btn_y, btn_size, btn_size
        )
        promote_rect = pygame.Rect(demote_rect.left - btn_size - btn_gap, btn_y, btn_size, btn_size)
        spec_rows.append((spec_id, row_rect, promote_rect, demote_rect))
    out.update(
        {
            'list_area': list_area,
            'list_total': total,
            'list_capacity': capacity,
            'cards': cards,
            'spec_rows': spec_rows,
            'section_dividers': section_dividers,
        }
    )

    detail_header = pygame.Rect(
        detail_pane.left, detail_pane.top, detail_pane.width, metrics.detail_header_height
    )
    out['detail_header'] = detail_header

    inner_x = detail_pane.left + padding
    inner_width = max(40, detail_pane.width - 2 * padding)
    selected = library.selected_spec
    if selected is not None and selected.archived and not show_archived:
        selected = None

    if creating_spec or (selected is None and archived_count == 0):
        end_header_top = detail_header.bottom + metrics.section_gap + metrics.scaled_pixels(4)
        out['new_end_state_header'] = pygame.Rect(
            inner_x, end_header_top, inner_width, metrics.section_header_height
        )
        field_y = end_header_top + metrics.section_header_height + metrics.section_label_gap
        field_height = metrics.scaled_pixels(120)
        end_state_field = pygame.Rect(inner_x, field_y, inner_width, field_height)
        name_header_top = end_state_field.bottom + metrics.section_gap
        out['new_spec_name_header'] = pygame.Rect(
            inner_x, name_header_top, inner_width, metrics.section_header_height
        )
        name_y = name_header_top + metrics.section_header_height + metrics.section_label_gap
        spec_name_field = pygame.Rect(inner_x, name_y, inner_width, metrics.input_height)
        images_header_top = spec_name_field.bottom + metrics.section_gap
        out['new_spec_images_header'] = pygame.Rect(
            inner_x, images_header_top, inner_width, metrics.section_header_height
        )
        attach_y = images_header_top + metrics.section_header_height + metrics.section_label_gap
        attach_width = min(metrics.scaled_pixels(120), inner_width)
        attach_button = pygame.Rect(inner_x, attach_y, attach_width, metrics.button_height)
        out['attach_spec_image'] = attach_button
        bar_left = attach_button.right + metrics.scaled_pixels(8)
        bar_width = max(0, inner_x + inner_width - bar_left)
        if bar_width >= metrics.scaled_pixels(60):
            out['spec_pending_image_bar'] = pygame.Rect(
                bar_left, attach_y, bar_width, metrics.button_height
            )
        out['remove_spec_image_buttons'] = []
        out['remove_spec_file_buttons'] = []
        submit_width = metrics.scaled_pixels(132)
        submit_y = attach_button.bottom + metrics.section_gap
        submit_button = pygame.Rect(inner_x, submit_y, submit_width, metrics.button_height)
        out['end_state_field'] = end_state_field
        out['spec_name_field'] = spec_name_field
        out['submit_spec'] = submit_button

        mode_gap = metrics.scaled_pixels(12)
        available_mode_w = inner_width - submit_width - mode_gap
        mode_total_w = min(metrics.scaled_pixels(192), available_mode_w)
        if mode_total_w >= metrics.scaled_pixels(126):
            mode_rect = pygame.Rect(
                submit_button.right + mode_gap, submit_y, mode_total_w, metrics.button_height
            )
            seg_w = mode_total_w // 3
            auto_rect = pygame.Rect(mode_rect.left, mode_rect.top, seg_w, mode_rect.height)
            quick_rect = pygame.Rect(auto_rect.right, mode_rect.top, seg_w, mode_rect.height)
            full_rect = pygame.Rect(
                quick_rect.right,
                mode_rect.top,
                max(1, mode_rect.right - quick_rect.right),
                mode_rect.height,
            )
            out['spec_mode_switch'] = mode_rect
            out['spec_mode_auto'] = auto_rect
            out['spec_mode_quick'] = quick_rect
            out['spec_mode_full'] = full_rect
        return out

    if selected is None:
        out['all_archived'] = True
        return out

    ctrl_h = metrics.scaled_pixels(22)
    ctrl_y = detail_header.centery - ctrl_h // 2
    ctrl_gap = metrics.scaled_pixels(6)
    right_cursor = detail_header.right - padding
    title_min_width = metrics.scaled_pixels(96)
    title_left = inner_x

    archive_width = metrics.scaled_pixels(88) if selected.archived else metrics.scaled_pixels(26)
    if right_cursor - archive_width >= title_left + title_min_width:
        archive_rect = pygame.Rect(right_cursor - archive_width, ctrl_y, archive_width, ctrl_h)
        out['archive_btn'] = archive_rect
        right_cursor = archive_rect.left - ctrl_gap

    if selected.can_revise and not selected.is_quick and not selected.classifying:
        remake_width = metrics.scaled_pixels(60)
        if right_cursor - remake_width >= title_left + title_min_width:
            remake_rect = pygame.Rect(right_cursor - remake_width, ctrl_y, remake_width, ctrl_h)
            out['remake_btn'] = remake_rect
            right_cursor = remake_rect.left - ctrl_gap
        ask_width = metrics.scaled_pixels(26)
        if right_cursor - ask_width >= title_left + title_min_width:
            ask_rect = pygame.Rect(right_cursor - ask_width, ctrl_y, ask_width, ctrl_h)
            out['ask_questions'] = ask_rect
            right_cursor = ask_rect.left - ctrl_gap

    is_running = selected.is_executing or (
        agent_running and selected.status == WorkStatus.IN_PROGRESS
    )
    in_countdown = selected.has_approval_countdown

    if selected.is_quick and not selected.archived and not is_running:
        available_conv = right_cursor - (title_left + title_min_width)
        if available_conv >= metrics.scaled_pixels(68):
            conv_width = min(metrics.scaled_pixels(118), available_conv)
            conv_rect = pygame.Rect(right_cursor - conv_width, ctrl_y, conv_width, ctrl_h)
            out['convert_to_full'] = conv_rect
            right_cursor = conv_rect.left - ctrl_gap

    if is_running:
        halt_w = metrics.scaled_pixels(58)
        if right_cursor - halt_w >= title_left + title_min_width:
            out['halt_agent'] = pygame.Rect(right_cursor - halt_w, ctrl_y, halt_w, ctrl_h)
            right_cursor = out['halt_agent'].left - ctrl_gap
    elif in_countdown:
        cancel_w = metrics.scaled_pixels(96)
        if right_cursor - cancel_w >= title_left + title_min_width:
            out['cancel_approval_btn'] = pygame.Rect(
                right_cursor - cancel_w, ctrl_y, cancel_w, ctrl_h
            )
            right_cursor = out['cancel_approval_btn'].left - ctrl_gap
    elif not selected.archived and selected.status in (WorkStatus.HALTED, WorkStatus.ERRORED):
        resume_w = metrics.scaled_pixels(70)
        if right_cursor - resume_w >= title_left + title_min_width:
            out['approve_btn'] = pygame.Rect(right_cursor - resume_w, ctrl_y, resume_w, ctrl_h)
            right_cursor = out['approve_btn'].left - ctrl_gap
    elif selected.can_approve:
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

    if selected.is_quick:
        quick_w = metrics.scaled_pixels(52)
        if right_cursor - quick_w >= title_left + title_min_width:
            out['quick_badge'] = pygame.Rect(
                right_cursor - quick_w, detail_header.centery - pill_h // 2, quick_w, pill_h
            )
            right_cursor = out['quick_badge'].left - ctrl_gap

    title_width = max(36, right_cursor - title_left)
    out['edit_spec_name'] = pygame.Rect(title_left, ctrl_y, title_width, ctrl_h)

    section_gap = metrics.scaled_pixels(12)
    section_header_height = metrics.section_header_height
    section_label_gap = metrics.section_label_gap
    has_completion_summary = selected.status == WorkStatus.COMPLETE and bool(
        selected.completion_summary.strip()
    )
    has_plans_section = bool(selected.active_plans) or selected.generating_plans
    timing_rows = build_spec_timing_rows(selected) if selected.timing.has_data else []
    has_timing_section = selected.timing.has_data
    has_context_section = bool(selected.context.strip()) or selected.source_chat_id is not None
    viewport_pad_y = max(0, section_gap - 1)
    scrollbar_lane = metrics.scaled_pixels(10)

    def _measure_wrapped_block(text: str, width: int, *, min_height: int) -> int:
        if not text.strip():
            return min_height
        lines, line_height = wrap_criterion_text(text, width, metrics, painter=painter)
        return max(min_height, len(lines) * line_height + metrics.scaled_pixels(8))

    shared_wrap_cache: WrapCache = {}

    def _measure_markdown_block(
        text: str, width: int, *, min_height: int, is_editing: bool = False
    ) -> tuple[MeasuredMarkdown | None, int]:
        if is_editing or painter is None or not text.strip():
            return None, _measure_wrapped_block(text, width, min_height=min_height)
        measured_md = measure_markdown_text(
            painter,
            text,
            width,
            wrap_cache=shared_wrap_cache,
            diagram_source_keys=diagram_source_keys,
        )
        return measured_md, max(min_height, measured_md.height + metrics.scaled_pixels(6))

    def _add_source_chat_button(header_rect_for_ctx: pygame.Rect, content_width: int) -> None:
        if not selected.source_chat_id:
            return
        btn_width = (
            metrics.scaled_pixels(104)
            if content_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if btn_width <= content_width:
            out['source_chat_btn'] = pygame.Rect(
                header_rect_for_ctx.right - btn_width,
                header_rect_for_ctx.top,
                btn_width,
                header_rect_for_ctx.height,
            )

    def _quick_summary_text() -> str:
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
                lines.append(
                    'Auto-approved · starting soon — use Cancel above to stop, or expand Plans & Tasks below.'
                )
            else:
                done = primary_plan.completed_task_count
                total_tasks = len(primary_plan.active_tasks)
                lines.append(
                    f'{len(active_plans)} plan · {primary_plan.status.label} ({done}/{total_tasks} tasks).'
                )
        else:
            lines.append('No active plans.')
        lines.append(
            'Zero state and completion criteria are skipped. Use Convert to Full if this change grows.'
        )
        return '\n\n'.join(lines)

    viewport_top = detail_header.bottom + 1
    bottom_cursor = detail_pane.bottom - padding
    if not selected.classifying:
        if not selected.is_quick and selected.can_revise:
            criteria_input_height = metrics.input_height
            criteria_input_top = bottom_cursor - criteria_input_height
            add_width = metrics.scaled_pixels(58)
            criteria_input = pygame.Rect(
                inner_x,
                criteria_input_top,
                max(40, inner_width - add_width - gap),
                criteria_input_height,
            )
            criteria_add_button = pygame.Rect(
                criteria_input.right + gap, criteria_input.top, add_width, criteria_input_height
            )
            out['criterion_field'] = criteria_input
            out['add_criterion'] = criteria_add_button
            bottom_cursor = criteria_input_top - gap

        steering_visible = (
            not selected.archived
            and bool(selected.active_plans or is_running or in_countdown)
            and (
                steering_open
                or is_running
                or in_countdown
                or bool(selected.active_steering_notes)
                or active_field == 'spec_steer'
            )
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
            if selected.active_steering_notes:
                notes_h = metrics.scaled_pixels(18)
                out['steer_notes_rect'] = pygame.Rect(
                    inner_x, bottom_cursor - notes_h, inner_width, notes_h
                )
                bottom_cursor -= notes_h + metrics.scaled_pixels(4)
            bottom_cursor -= metrics.scaled_pixels(4)

        if (
            pending_rollback_spec_id == selected.id
            and selected.first_checkpoint_sha
            and bottom_cursor - viewport_top >= metrics.scaled_pixels(120)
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

        if selected.unacknowledged_deviation_count > 0 or (
            selected.status == WorkStatus.ATTENTION and selected.all_deviations
        ):
            banner_h = metrics.scaled_pixels(34)
            banner_top = bottom_cursor - banner_h
            banner_rect = pygame.Rect(inner_x, banner_top, inner_width, banner_h)
            action_w = metrics.scaled_pixels(70)
            action_h = metrics.scaled_pixels(24)
            action_rect = pygame.Rect(
                banner_rect.right - action_w - metrics.scaled_pixels(6),
                banner_rect.centery - action_h // 2,
                action_w,
                action_h,
            )
            out['deviation_banner'] = banner_rect
            out['deviation_action'] = action_rect
            bottom_cursor = banner_top - gap

        if selected.questions:
            banner_h = metrics.scaled_pixels(34)
            banner_top = bottom_cursor - banner_h
            banner_rect = pygame.Rect(inner_x, banner_top, inner_width, banner_h)
            action_w = metrics.scaled_pixels(70)
            action_h = metrics.scaled_pixels(24)
            action_rect = pygame.Rect(
                banner_rect.right - action_w - metrics.scaled_pixels(6),
                banner_rect.centery - action_h // 2,
                action_w,
                action_h,
            )
            out['question_banner'] = banner_rect
            out['question_action'] = action_rect
            bottom_cursor = banner_top - gap

        if not selected.is_quick and (selected.tensions or selected.checking_tensions):
            banner_h = metrics.scaled_pixels(34)
            banner_top = bottom_cursor - banner_h
            banner_rect = pygame.Rect(inner_x, banner_top, inner_width, banner_h)
            action_w = metrics.scaled_pixels(76)
            action_h = metrics.scaled_pixels(24)
            action_rect = pygame.Rect(
                banner_rect.right - action_w - metrics.scaled_pixels(6),
                banner_rect.centery - action_h // 2,
                action_w,
                action_h,
            )
            out['tension_banner'] = banner_rect
            out['tension_action'] = action_rect
            bottom_cursor = banner_top - gap

    viewport_bottom = bottom_cursor

    detail_viewport = pygame.Rect(
        detail_pane.left, viewport_top, detail_pane.width, max(40, viewport_bottom - viewport_top)
    )
    out['detail_viewport'] = detail_viewport

    min_row_height = metrics.scaled_pixels(28)
    pad_y = metrics.scaled_pixels(4)
    row_gap = metrics.scaled_pixels(4)
    remove_width = metrics.scaled_pixels(22)
    remove_height = metrics.scaled_pixels(24)
    remove_right_pad = metrics.scaled_pixels(2)
    text_left_offset = metrics.scaled_pixels(20)
    text_right_gap = metrics.scaled_pixels(4)

    def _measure_criteria(
        row_width: int,
    ) -> tuple[list[tuple[int, list[str], int, int, MeasuredMarkdown | None]], int]:
        measured: list[tuple[int, list[str], int, int, MeasuredMarkdown | None]] = []
        total_h = 0
        text_width = max(
            40,
            row_width
            - text_left_offset
            - remove_width
            - remove_right_pad
            - text_right_gap
            - metrics.scaled_pixels(4),
        )
        for index, criterion_text in enumerate(selected.criteria):
            if painter is not None and criterion_text.strip():
                md_crit = measure_markdown_text(
                    painter,
                    criterion_text,
                    text_width,
                    wrap_cache=shared_wrap_cache,
                    diagram_source_keys=diagram_source_keys,
                )
                line_height = painter.small_font.get_height() + painter.scaled_pixels(4)
                row_height = max(min_row_height, 2 * pad_y + md_crit.height)
                measured.append(
                    (index, measured_markdown_lines(md_crit), line_height, row_height, md_crit)
                )
            else:
                lines, line_height = wrap_criterion_text(
                    criterion_text, text_width, metrics, painter=painter
                )
                row_height = max(min_row_height, 2 * pad_y + len(lines) * line_height)
                measured.append((index, lines, line_height, row_height, None))
            total_h += row_height
            if index > 0:
                total_h += row_gap
        return measured, total_h

    def _measure_detail(
        measure_width: int,
    ) -> tuple[
        int,
        int,
        int,
        int,
        int,
        int,
        list[tuple[int, list[str], int, int, MeasuredMarkdown | None]],
        int,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredPlansSection | None,
    ]:
        summary_md: MeasuredMarkdown | None = None
        summary_box_h = 0
        summary_section_h = 0
        if has_completion_summary:
            summary_md, summary_box_h = _measure_markdown_block(
                selected.completion_summary, measure_width, min_height=metrics.scaled_pixels(28)
            )
            summary_section_h = (
                section_header_height + section_label_gap + summary_box_h + section_gap
            )

        plans_measured: MeasuredPlansSection | None = None
        plans_section_h = 0
        if has_plans_section:
            plans_measured = measure_plans_section(
                selected, measure_width, metrics, expanded=plans_expanded, painter=painter
            )
            plans_section_h = section_gap + section_header_height
            if plans_expanded:
                plans_section_h += section_label_gap + plans_measured.box_height

        timing_box_h = (
            measure_timing_box_height(metrics, len(timing_rows)) if timing_expanded else 0
        )
        timing_section_h = 0
        if has_timing_section:
            timing_section_h = section_gap + section_header_height
            if timing_expanded:
                timing_section_h += section_label_gap + timing_box_h

        end_editing = active_field == 'spec_edit_end_state'
        end_min = metrics.scaled_pixels(120) if end_editing else metrics.scaled_pixels(36)
        end_md, end_h = _measure_markdown_block(
            selected.end_state, measure_width, min_height=end_min, is_editing=end_editing
        )

        if selected.classifying:
            cls_h = metrics.scaled_pixels(84)
            total_h = (
                viewport_pad_y
                + summary_section_h
                + section_header_height
                + section_label_gap
                + end_h
                + section_gap
                + section_header_height
                + section_label_gap
                + cls_h
                + plans_section_h
                + timing_section_h
                + viewport_pad_y
            )
            return (
                summary_box_h,
                timing_box_h,
                end_h,
                cls_h,
                0,
                0,
                [],
                total_h,
                summary_md,
                end_md,
                None,
                None,
                plans_measured,
            )

        if selected.is_quick:
            summary_h = _measure_wrapped_block(
                _quick_summary_text(), measure_width, min_height=metrics.scaled_pixels(48)
            )
            ctx_editing = active_field == 'spec_edit_context'
            ctx_min = metrics.scaled_pixels(120) if ctx_editing else metrics.scaled_pixels(42)
            ctx_md, ctx_h = (
                _measure_markdown_block(
                    selected.context, measure_width, min_height=ctx_min, is_editing=ctx_editing
                )
                if has_context_section
                else (None, 0)
            )
            total_h = (
                viewport_pad_y
                + summary_section_h
                + section_header_height
                + section_label_gap
                + end_h
                + section_gap
                + section_header_height
                + section_label_gap
                + summary_h
            )
            if has_context_section:
                total_h += section_gap + section_header_height + section_label_gap + ctx_h
            if selected.image_paths or selected.file_paths:
                total_h += (
                    section_gap
                    + section_header_height
                    + section_label_gap
                    + metrics.scaled_pixels(28)
                )
            total_h += plans_section_h + timing_section_h + viewport_pad_y
            return (
                summary_box_h,
                timing_box_h,
                end_h,
                summary_h,
                0,
                ctx_h,
                [],
                total_h,
                summary_md,
                end_md,
                None,
                ctx_md,
                plans_measured,
            )

        zero_md: MeasuredMarkdown | None = None
        if selected.zero_state_working:
            zero_h = metrics.scaled_pixels(54)
        elif selected.zero_state:
            facts_md = '\n'.join(f'- {fact}' for fact in selected.zero_state)
            zero_md, zero_h = _measure_markdown_block(
                facts_md, measure_width, min_height=metrics.scaled_pixels(36)
            )
        else:
            zero_h = metrics.scaled_pixels(40)

        measured_criteria, criteria_total_h = _measure_criteria(measure_width)
        criteria_h = (
            max(metrics.scaled_pixels(28), criteria_total_h)
            if selected.criteria
            else metrics.scaled_pixels(56)
        )

        ctx_editing = active_field == 'spec_edit_context'
        ctx_min = metrics.scaled_pixels(120) if ctx_editing else metrics.scaled_pixels(42)
        ctx_md, ctx_h = (
            _measure_markdown_block(
                selected.context, measure_width, min_height=ctx_min, is_editing=ctx_editing
            )
            if has_context_section
            else (None, 0)
        )

        total_h = (
            viewport_pad_y
            + summary_section_h
            + section_header_height
            + section_label_gap
            + end_h
            + section_gap
            + section_header_height
            + section_label_gap
            + zero_h
            + section_gap
            + section_header_height
            + section_label_gap
            + criteria_h
        )
        if has_context_section:
            total_h += section_gap + section_header_height + section_label_gap + ctx_h
        if selected.image_paths or selected.file_paths:
            total_h += (
                section_gap + section_header_height + section_label_gap + metrics.scaled_pixels(28)
            )
        total_h += plans_section_h + timing_section_h + viewport_pad_y
        return (
            summary_box_h,
            timing_box_h,
            end_h,
            zero_h,
            criteria_h,
            ctx_h,
            measured_criteria,
            total_h,
            summary_md,
            end_md,
            zero_md,
            ctx_md,
            plans_measured,
        )

    end_editing_flag = active_field == 'spec_edit_end_state'
    ctx_editing_flag = active_field == 'spec_edit_context'
    quick_summary = _quick_summary_text() if selected.is_quick else ''
    diagram_cache_key = frozenset(diagram_source_keys) if diagram_source_keys else ()
    plans_cache_key = tuple(
        (
            plan.id,
            plan.name,
            plan.planned_state,
            plan.status.value,
            plan.verifying,
            plan.sentinel_summary,
            tuple(
                (
                    task.id,
                    task.instructions,
                    task.status.value,
                    task.scouting,
                    task.brief is not None,
                    len(task.deviations),
                    len(task.unacknowledged_deviations),
                )
                for task in plan.active_tasks
            ),
        )
        for plan in selected.active_plans
    )
    spec_content_key: tuple[object, ...] = (
        selected.id,
        selected.status.value,
        selected.classifying,
        selected.is_quick,
        selected.generating_plans,
        selected.completion_summary,
        has_plans_section,
        plans_expanded,
        plans_cache_key,
        has_timing_section,
        timing_expanded,
        tuple(timing_rows),
        selected.end_state,
        end_editing_flag,
        selected.context,
        ctx_editing_flag,
        has_context_section,
        quick_summary,
        selected.zero_state_working,
        tuple(selected.zero_state),
        tuple(selected.criteria),
        tuple(selected.image_paths),
        tuple(selected.file_paths),
        metrics.scale,
        diagram_cache_key,
    )

    def _measure_detail_cached(
        measure_width: int,
    ) -> tuple[
        int,
        int,
        int,
        int,
        int,
        int,
        list[tuple[int, list[str], int, int, MeasuredMarkdown | None]],
        int,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredMarkdown | None,
        MeasuredPlansSection | None,
    ]:
        if painter is None:
            return _measure_detail(measure_width)
        cache_key = (spec_content_key, measure_width)
        cached = painter._spec_layout_cache.get(cache_key)
        if cached is not None:
            painter._spec_layout_cache.move_to_end(cache_key)
            return cached  # type: ignore[return-value]
        computed = _measure_detail(measure_width)
        if len(painter._spec_layout_cache) >= _SPEC_LAYOUT_CACHE_LIMIT:
            painter._spec_layout_cache.popitem(last=False)
        painter._spec_layout_cache[cache_key] = computed
        return computed

    base_target_content_w = max(40, int(out.get('target_inner_width', inner_width)))
    scrolled_target_w = max(40, base_target_content_w - scrollbar_lane)
    (
        summary_box_h,
        timing_box_h,
        end_h,
        second_h,
        criteria_h,
        ctx_h,
        measured_criteria,
        detail_total,
        summary_md,
        end_md,
        zero_md,
        ctx_md,
        plans_measured,
    ) = _measure_detail_cached(scrolled_target_w)
    needs_detail_sb = detail_total > detail_viewport.height
    if needs_detail_sb:
        target_content_w = scrolled_target_w
    else:
        target_content_w = base_target_content_w
        (
            summary_box_h,
            timing_box_h,
            end_h,
            second_h,
            criteria_h,
            ctx_h,
            measured_criteria,
            detail_total,
            summary_md,
            end_md,
            zero_md,
            ctx_md,
            plans_measured,
        ) = _measure_detail_cached(target_content_w)
        needs_detail_sb = detail_total > detail_viewport.height
    content_width = max(40, inner_width - (scrollbar_lane if needs_detail_sb else 0))
    out['target_inner_width'] = target_content_w
    out['completion_summary_markdown'] = summary_md
    out['end_state_markdown'] = end_md
    out['zero_state_markdown'] = zero_md
    out['context_markdown'] = ctx_md
    out['plans_measured'] = plans_measured
    out['plan_deviation_buttons'] = []
    out['timing_rows'] = timing_rows
    out['link_buttons'] = []
    out['diagram_toggle_buttons'] = []
    out['diagram_expand_buttons'] = []

    max_detail_scroll = max(0, detail_total - detail_viewport.height)
    clamped_detail_scroll = max(0, min(detail_scroll, max_detail_scroll))
    out['detail_total'] = detail_total
    out['detail_capacity'] = detail_viewport.height
    out['detail_scroll'] = clamped_detail_scroll
    out['edit_end_state_span'] = None
    out['edit_context_span'] = None

    content_y = viewport_pad_y
    origin_y = detail_viewport.top - clamped_detail_scroll

    if has_completion_summary:
        out['completion_summary_header'] = pygame.Rect(
            inner_x, origin_y + content_y, content_width, section_header_height
        )
        summary_top_offset = content_y + section_header_height + section_label_gap
        out['completion_summary_box'] = pygame.Rect(
            inner_x, origin_y + summary_top_offset, content_width, summary_box_h
        )
        content_y = summary_top_offset + summary_box_h
        out['divider_summary_end_y'] = origin_y + content_y + section_gap // 2
        content_y += section_gap

    def _place_plans_section(current_y: int) -> int:
        if not has_plans_section:
            return current_y
        out['divider_plans_y'] = origin_y + current_y + section_gap // 2
        current_y += section_gap
        plans_header_rect = pygame.Rect(
            inner_x, origin_y + current_y, content_width, section_header_height
        )
        out['plans_header'] = plans_header_rect
        if selected.first_checkpoint_sha and not selected.archived:
            chk_btn_h = max(metrics.scaled_pixels(18), section_header_height)
            chk_btn_y = plans_header_rect.centery - chk_btn_h // 2
            chk_gap = metrics.scaled_pixels(4)
            rb_w = metrics.scaled_pixels(62)
            diff_w = metrics.scaled_pixels(44)
            chk_right = plans_header_rect.right
            if (
                chk_right - rb_w - diff_w - chk_gap
                >= plans_header_rect.left + metrics.scaled_pixels(140)
            ):
                rb_rect = pygame.Rect(chk_right - rb_w, chk_btn_y, rb_w, chk_btn_h)
                diff_rect = pygame.Rect(
                    rb_rect.left - chk_gap - diff_w, chk_btn_y, diff_w, chk_btn_h
                )
                out['checkpoint_rollback'] = rb_rect
                out['checkpoint_diff'] = diff_rect
        current_y += section_header_height
        if plans_expanded and plans_measured is not None:
            current_y += section_label_gap
            out['plans_box'] = pygame.Rect(
                inner_x, origin_y + current_y, content_width, plans_measured.box_height
            )
            current_y += plans_measured.box_height
        return current_y

    def _place_timing_section(current_y: int) -> int:
        if not has_timing_section:
            return current_y
        out['divider_timing_y'] = origin_y + current_y + section_gap // 2
        current_y += section_gap
        out['timing_header'] = pygame.Rect(
            inner_x, origin_y + current_y, content_width, section_header_height
        )
        current_y += section_header_height
        if timing_expanded:
            current_y += section_label_gap
            out['timing_box'] = pygame.Rect(
                inner_x, origin_y + current_y, content_width, timing_box_h
            )
            current_y += timing_box_h
        return current_y

    out['end_state_header'] = pygame.Rect(
        inner_x, origin_y + content_y, content_width, section_header_height
    )
    end_top_offset = content_y + section_header_height + section_label_gap
    end_box = pygame.Rect(inner_x, origin_y + end_top_offset, content_width, end_h)
    out['end_state_box'] = end_box
    out['edit_end_state_span'] = (content_y, end_top_offset + end_h)
    content_y = end_top_offset + end_h
    out['divider_end_zero_y'] = origin_y + content_y + section_gap // 2
    content_y += section_gap

    if selected.classifying:
        out['classifying_header'] = pygame.Rect(
            inner_x, origin_y + content_y, content_width, section_header_height
        )
        cls_top = content_y + section_header_height + section_label_gap
        out['classifying_box'] = pygame.Rect(inner_x, origin_y + cls_top, content_width, second_h)
        _place_timing_section(_place_plans_section(cls_top + second_h))
        return out

    if selected.is_quick:
        out['quick_summary_header'] = pygame.Rect(
            inner_x, origin_y + content_y, content_width, section_header_height
        )
        summary_top = content_y + section_header_height + section_label_gap
        out['quick_summary_box'] = pygame.Rect(
            inner_x, origin_y + summary_top, content_width, second_h
        )
        content_y = summary_top + second_h
        if has_context_section:
            out['divider_criteria_context_y'] = origin_y + content_y + section_gap // 2
            content_y += section_gap
            ctx_header_rect = pygame.Rect(
                inner_x, origin_y + content_y, content_width, section_header_height
            )
            out['context_header'] = ctx_header_rect
            _add_source_chat_button(ctx_header_rect, content_width)
            ctx_top = content_y + section_header_height + section_label_gap
            out['context_box'] = pygame.Rect(inner_x, origin_y + ctx_top, content_width, ctx_h)
            out['edit_context_span'] = (content_y, ctx_top + ctx_h)
            content_y = ctx_top + ctx_h
        if selected.image_paths or selected.file_paths:
            out['divider_spec_images_y'] = origin_y + content_y + section_gap // 2
            content_y += section_gap
            out['spec_images_header'] = pygame.Rect(
                inner_x, origin_y + content_y, content_width, section_header_height
            )
            images_top = content_y + section_header_height + section_label_gap
            out['spec_images_box'] = pygame.Rect(
                inner_x, origin_y + images_top, content_width, metrics.scaled_pixels(28)
            )
            content_y = images_top + metrics.scaled_pixels(28)
        _place_timing_section(_place_plans_section(content_y))
        return out

    zero_header_rect = pygame.Rect(
        inner_x, origin_y + content_y, content_width, section_header_height
    )
    out['zero_state_header'] = zero_header_rect
    if selected.can_revise:
        regen_width = (
            metrics.scaled_pixels(112)
            if content_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if regen_width <= content_width:
            out['regenerate_zero_state'] = pygame.Rect(
                zero_header_rect.right - regen_width,
                zero_header_rect.top,
                regen_width,
                section_header_height,
            )
    zero_top = content_y + section_header_height + section_label_gap
    out['zero_state_box'] = pygame.Rect(inner_x, origin_y + zero_top, content_width, second_h)
    content_y = zero_top + second_h
    out['divider_zero_criteria_y'] = origin_y + content_y + section_gap // 2
    content_y += section_gap

    criteria_header_rect = pygame.Rect(
        inner_x, origin_y + content_y, content_width, section_header_height
    )
    out['criteria_header'] = criteria_header_rect
    criteria_right = criteria_header_rect.right
    if selected.can_validate_criteria:
        validate_width = (
            metrics.scaled_pixels(92)
            if content_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if validate_width <= content_width:
            out['validate_criteria'] = pygame.Rect(
                criteria_right - validate_width,
                criteria_header_rect.top,
                validate_width,
                section_header_height,
            )
            criteria_right = out['validate_criteria'].left - metrics.scaled_pixels(6)
    elif (
        not selected.archived
        and not selected.is_quick
        and selected.can_revise
        and selected.zero_state_ready
        and not selected.classifying
        and not selected.zero_state_working
    ):
        suggest_width = (
            metrics.scaled_pixels(100 if selected.suggesting_criteria else 86)
            if content_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if criteria_right - suggest_width >= inner_x + metrics.scaled_pixels(120):
            out['suggest_criteria'] = pygame.Rect(
                criteria_right - suggest_width,
                criteria_header_rect.top,
                suggest_width,
                section_header_height,
            )

    criteria_top = content_y + section_header_height + section_label_gap
    criteria_box = pygame.Rect(inner_x, origin_y + criteria_top, content_width, criteria_h)
    out['criteria_box'] = criteria_box

    criteria_rows: list[tuple[int, pygame.Rect, pygame.Rect]] = []
    criteria_row_lines: dict[int, tuple[list[str], int, int]] = {}
    criteria_markdown: dict[int, MeasuredMarkdown] = {}
    criteria_y = criteria_box.top
    for criterion_index, lines, line_height, row_height, md_crit in measured_criteria:
        row_rect = pygame.Rect(criteria_box.left, criteria_y, content_width, row_height)
        if row_rect.bottom > detail_viewport.top and row_rect.top < detail_viewport.bottom:
            first_line_cy = row_rect.top + pad_y + line_height // 2
            remove_rect = pygame.Rect(
                row_rect.right - remove_width - remove_right_pad,
                first_line_cy - remove_height // 2,
                remove_width,
                remove_height,
            )
            criteria_rows.append((criterion_index, row_rect, remove_rect))
            criteria_row_lines[criterion_index] = (lines, line_height, pad_y)
            if md_crit is not None:
                criteria_markdown[criterion_index] = md_crit
        criteria_y += row_height + row_gap

    out['criteria_rows'] = criteria_rows
    out['criteria_row_lines'] = criteria_row_lines
    out['criteria_markdown'] = criteria_markdown
    content_y = criteria_top + criteria_h

    if has_context_section:
        out['divider_criteria_context_y'] = origin_y + content_y + section_gap // 2
        content_y += section_gap
        ctx_header_rect = pygame.Rect(
            inner_x, origin_y + content_y, content_width, section_header_height
        )
        out['context_header'] = ctx_header_rect
        _add_source_chat_button(ctx_header_rect, content_width)
        ctx_top = content_y + section_header_height + section_label_gap
        out['context_box'] = pygame.Rect(inner_x, origin_y + ctx_top, content_width, ctx_h)
        out['edit_context_span'] = (content_y, ctx_top + ctx_h)
        content_y = ctx_top + ctx_h

    if selected.image_paths or selected.file_paths:
        out['divider_spec_images_y'] = origin_y + content_y + section_gap // 2
        content_y += section_gap
        out['spec_images_header'] = pygame.Rect(
            inner_x, origin_y + content_y, content_width, section_header_height
        )
        images_top = content_y + section_header_height + section_label_gap
        out['spec_images_box'] = pygame.Rect(
            inner_x, origin_y + images_top, content_width, metrics.scaled_pixels(28)
        )
        content_y = images_top + metrics.scaled_pixels(28)

    _place_timing_section(_place_plans_section(content_y))
    return out
