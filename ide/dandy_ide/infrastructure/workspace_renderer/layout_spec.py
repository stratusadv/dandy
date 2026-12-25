from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning import Specification, SpecificationLibrary, WorkStatus
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
    EXPLORE_ROW_GAP,
    EXPLORE_ROW_HEIGHT,
    PANEL_LIST_PADDING,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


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
    if list_area.height < row_height:
        capacity = 0
    elif has_completed:
        effective_height = max(0, list_area.height - (divider_h_mid + row_gap))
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
    show_archived: bool = False,
    target_panel_width: int | None = None,
    list_scroll: int = 0,
    criteria_scroll: int = 0,
    painter: 'Painter | None' = None,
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
        submit_width = metrics.scaled_pixels(132)
        submit_y = spec_name_field.bottom + metrics.section_gap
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

    has_plans = bool(selected.active_plans)
    if selected.is_quick:
        if not selected.archived and not any(
            task.status.value == 'in_progress' for plan in selected.plans for task in plan.tasks
        ):
            available_conv = right_cursor - (title_left + title_min_width)
            if available_conv >= metrics.scaled_pixels(68):
                conv_width = min(metrics.scaled_pixels(118), available_conv)
                conv_rect = pygame.Rect(right_cursor - conv_width, ctrl_y, conv_width, ctrl_h)
                out['convert_to_full'] = conv_rect
                right_cursor = conv_rect.left - ctrl_gap
    elif selected.is_valid and not selected.archived and not selected.classifying:
        if has_plans:
            regen_width = metrics.scaled_pixels(26)
            if right_cursor - regen_width >= title_left + title_min_width:
                out['generate_plans'] = pygame.Rect(
                    right_cursor - regen_width, ctrl_y, regen_width, ctrl_h
                )
                right_cursor = out['generate_plans'].left - ctrl_gap
        else:
            available_gen = right_cursor - (title_left + title_min_width)
            if available_gen >= metrics.scaled_pixels(82):
                gen_width = min(metrics.scaled_pixels(124), available_gen)
                out['generate_plans'] = pygame.Rect(
                    right_cursor - gen_width, ctrl_y, gen_width, ctrl_h
                )
                right_cursor = out['generate_plans'].left - ctrl_gap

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
    has_context_section = bool(selected.context.strip()) or selected.source_chat_id is not None

    def _add_source_chat_button(header_rect_for_ctx: pygame.Rect) -> None:
        if not selected.source_chat_id:
            return
        btn_width = (
            metrics.scaled_pixels(104)
            if inner_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if btn_width <= inner_width:
            out['source_chat_btn'] = pygame.Rect(
                header_rect_for_ctx.right - btn_width,
                header_rect_for_ctx.top,
                btn_width,
                header_rect_for_ctx.height,
            )

    if selected.classifying or selected.is_quick:
        body_top = detail_header.bottom + section_gap
        body_bottom = detail_pane.bottom - padding
        total_body = max(120, body_bottom - body_top)

        if selected.classifying:
            end_height = max(
                metrics.scaled_pixels(64), min(metrics.scaled_pixels(220), int(total_body * 0.42))
            )
            out['end_state_header'] = pygame.Rect(
                inner_x, body_top, inner_width, section_header_height
            )
            end_y = body_top + section_header_height + section_label_gap
            end_box = pygame.Rect(inner_x, end_y, inner_width, end_height)
            out['end_state_box'] = end_box
            out['divider_end_zero_y'] = end_box.bottom + section_gap // 2
            info_top = end_box.bottom + section_gap
            out['classifying_header'] = pygame.Rect(
                inner_x, info_top, inner_width, section_header_height
            )
            out['classifying_box'] = pygame.Rect(
                inner_x,
                info_top + section_header_height + section_label_gap,
                inner_width,
                max(36, metrics.scaled_pixels(84)),
            )
            return out

        banner_h = metrics.scaled_pixels(34)
        has_questions = bool(selected.questions)
        summary_bottom = body_bottom
        if has_questions:
            banner_top = body_bottom - banner_h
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
            summary_bottom = banner_top - gap

        if has_context_section:
            quick_usable = max(120, summary_bottom - body_top)
            fixed_chrome = 3 * (section_header_height + section_label_gap) + 2 * section_gap
            flex = max(90, quick_usable - fixed_chrome)
            end_height = max(
                metrics.scaled_pixels(54), min(metrics.scaled_pixels(140), int(flex * 0.28))
            )
            ctx_height = max(
                metrics.scaled_pixels(72), min(metrics.scaled_pixels(260), int(flex * 0.44))
            )
            summary_height = max(metrics.scaled_pixels(48), flex - end_height - ctx_height)
            if end_height + ctx_height + summary_height > flex:
                overflow = end_height + ctx_height + summary_height - flex
                ctx_height = max(metrics.scaled_pixels(44), ctx_height - overflow)

            out['end_state_header'] = pygame.Rect(
                inner_x, body_top, inner_width, section_header_height
            )
            end_y = body_top + section_header_height + section_label_gap
            end_box = pygame.Rect(inner_x, end_y, inner_width, end_height)
            out['end_state_box'] = end_box
            out['divider_end_zero_y'] = end_box.bottom + section_gap // 2

            ctx_header_top = end_box.bottom + section_gap
            ctx_header_rect = pygame.Rect(
                inner_x, ctx_header_top, inner_width, section_header_height
            )
            out['context_header'] = ctx_header_rect
            _add_source_chat_button(ctx_header_rect)
            ctx_y = ctx_header_top + section_header_height + section_label_gap
            ctx_box = pygame.Rect(inner_x, ctx_y, inner_width, ctx_height)
            out['context_box'] = ctx_box
            out['divider_context_next_y'] = ctx_box.bottom + section_gap // 2

            info_top = ctx_box.bottom + section_gap
            out['quick_summary_header'] = pygame.Rect(
                inner_x, info_top, inner_width, section_header_height
            )
            out['quick_summary_box'] = pygame.Rect(
                inner_x,
                info_top + section_header_height + section_label_gap,
                inner_width,
                max(36, summary_bottom - info_top - section_header_height - section_label_gap),
            )
            return out

        end_height = max(
            metrics.scaled_pixels(64), min(metrics.scaled_pixels(220), int(total_body * 0.42))
        )
        out['end_state_header'] = pygame.Rect(inner_x, body_top, inner_width, section_header_height)
        end_y = body_top + section_header_height + section_label_gap
        end_box = pygame.Rect(inner_x, end_y, inner_width, end_height)
        out['end_state_box'] = end_box
        out['divider_end_zero_y'] = end_box.bottom + section_gap // 2
        info_top = end_box.bottom + section_gap
        out['quick_summary_header'] = pygame.Rect(
            inner_x, info_top, inner_width, section_header_height
        )
        out['quick_summary_box'] = pygame.Rect(
            inner_x,
            info_top + section_header_height + section_label_gap,
            inner_width,
            max(40, summary_bottom - info_top - section_header_height - section_label_gap),
        )
        return out

    criteria_input_height = metrics.input_height
    criteria_input_top = detail_pane.bottom - padding - criteria_input_height

    banner_bottom_edge = criteria_input_top
    if selected.questions:
        banner_h = metrics.scaled_pixels(34)
        banner_top = criteria_input_top - gap - banner_h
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
        banner_bottom_edge = banner_top

    body_top = detail_header.bottom + section_gap
    body_bottom = banner_bottom_edge - gap
    total_body = max(120, body_bottom - body_top)

    if has_context_section:
        fixed_chrome = 4 * (section_header_height + section_label_gap) + 3 * section_gap
        flex = max(100, total_body - fixed_chrome)
        min_end = metrics.scaled_pixels(46)
        min_ctx = metrics.scaled_pixels(54)
        min_zero = metrics.scaled_pixels(48)
        min_criteria = metrics.scaled_pixels(48)
        if flex < min_end + min_ctx + min_zero + min_criteria:
            end_height = max(24, flex // 4)
            ctx_height = max(24, flex // 4)
            zero_height = max(24, flex // 4)
            criteria_height = max(24, flex - end_height - ctx_height - zero_height)
        else:
            end_height = max(min_end, min(metrics.scaled_pixels(108), int(flex * 0.21)))
            ctx_height = max(min_ctx, min(metrics.scaled_pixels(170), int(flex * 0.26)))
            zero_height = max(min_zero, min(metrics.scaled_pixels(160), int(flex * 0.25)))
            criteria_height = flex - end_height - ctx_height - zero_height
            if criteria_height < min_criteria:
                deficit = min_criteria - criteria_height
                trim_zero = min(deficit, zero_height - min_zero)
                zero_height -= trim_zero
                deficit -= trim_zero
                trim_ctx = min(deficit, ctx_height - min_ctx)
                ctx_height -= trim_ctx
                deficit -= trim_ctx
                end_height = max(min_end, end_height - deficit)
                criteria_height = flex - end_height - ctx_height - zero_height

        end_header_top = body_top
        out['end_state_header'] = pygame.Rect(
            inner_x, end_header_top, inner_width, section_header_height
        )
        end_y = end_header_top + section_header_height + section_label_gap
        end_box = pygame.Rect(inner_x, end_y, inner_width, end_height)
        out['end_state_box'] = end_box

        out['divider_end_zero_y'] = end_box.bottom + section_gap // 2
        ctx_header_top = end_box.bottom + section_gap
        ctx_header_rect = pygame.Rect(inner_x, ctx_header_top, inner_width, section_header_height)
        out['context_header'] = ctx_header_rect
        _add_source_chat_button(ctx_header_rect)
        ctx_y = ctx_header_top + section_header_height + section_label_gap
        ctx_box = pygame.Rect(inner_x, ctx_y, inner_width, ctx_height)
        out['context_box'] = ctx_box

        out['divider_context_next_y'] = ctx_box.bottom + section_gap // 2
        zero_header_top = ctx_box.bottom + section_gap
    else:
        fixed_chrome = 3 * (section_header_height + section_label_gap) + 2 * section_gap
        flex = max(90, total_body - fixed_chrome)

        min_end = metrics.scaled_pixels(62)
        min_zero = metrics.scaled_pixels(62)
        min_criteria = metrics.scaled_pixels(56)
        if flex < min_end + min_zero + min_criteria:
            end_height = max(28, flex // 3)
            zero_height = max(28, flex // 3)
            criteria_height = max(28, flex - end_height - zero_height)
        else:
            end_height = max(min_end, min(metrics.scaled_pixels(132), int(flex * 0.27)))
            zero_height = max(min_zero, min(metrics.scaled_pixels(220), int(flex * 0.34)))
            criteria_height = flex - end_height - zero_height
            if criteria_height < min_criteria:
                deficit = min_criteria - criteria_height
                trim_zero = min(deficit, zero_height - min_zero)
                zero_height -= trim_zero
                deficit -= trim_zero
                end_height = max(min_end, end_height - deficit)
                criteria_height = flex - end_height - zero_height

        end_header_top = body_top
        out['end_state_header'] = pygame.Rect(
            inner_x, end_header_top, inner_width, section_header_height
        )
        end_y = end_header_top + section_header_height + section_label_gap
        end_box = pygame.Rect(inner_x, end_y, inner_width, end_height)
        out['end_state_box'] = end_box

        out['divider_end_zero_y'] = end_box.bottom + section_gap // 2
        zero_header_top = end_box.bottom + section_gap
    out['zero_state_header'] = pygame.Rect(
        inner_x, zero_header_top, inner_width, section_header_height
    )
    if selected.can_revise:
        regen_width = (
            metrics.scaled_pixels(112)
            if inner_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if regen_width <= inner_width:
            out['regenerate_zero_state'] = pygame.Rect(
                inner_x + inner_width - regen_width,
                zero_header_top,
                regen_width,
                section_header_height,
            )

    zero_y = zero_header_top + section_header_height + section_label_gap
    zero_box = pygame.Rect(inner_x, zero_y, inner_width, zero_height)
    out['zero_state_box'] = zero_box

    out['divider_zero_criteria_y'] = zero_box.bottom + section_gap // 2
    criteria_header_top = zero_box.bottom + section_gap
    out['criteria_header'] = pygame.Rect(
        inner_x, criteria_header_top, inner_width, section_header_height
    )
    criteria_right = inner_x + inner_width
    if selected.can_validate_criteria:
        validate_width = (
            metrics.scaled_pixels(92)
            if inner_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if validate_width <= inner_width:
            out['validate_criteria'] = pygame.Rect(
                criteria_right - validate_width,
                criteria_header_top,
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
            if inner_width >= metrics.scaled_pixels(260)
            else metrics.scaled_pixels(26)
        )
        if criteria_right - suggest_width >= inner_x + metrics.scaled_pixels(120):
            out['suggest_criteria'] = pygame.Rect(
                criteria_right - suggest_width,
                criteria_header_top,
                suggest_width,
                section_header_height,
            )
    criteria_top = criteria_header_top + section_header_height + section_label_gap
    criteria_list_rect = pygame.Rect(
        inner_x, criteria_top, inner_width, max(28, banner_bottom_edge - gap - criteria_top)
    )
    out['criteria_box'] = criteria_list_rect

    min_row_height = metrics.scaled_pixels(28)
    pad_y = metrics.scaled_pixels(4)
    row_gap = metrics.scaled_pixels(4)
    remove_width = metrics.scaled_pixels(22)
    remove_height = metrics.scaled_pixels(24)
    remove_right_pad = metrics.scaled_pixels(2)
    text_left_offset = metrics.scaled_pixels(20)
    text_right_gap = metrics.scaled_pixels(4)

    def _measure_criteria(row_width: int) -> tuple[list[tuple[int, list[str], int, int]], int]:
        measured: list[tuple[int, list[str], int, int]] = []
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
            lines, line_height = wrap_criterion_text(
                criterion_text, text_width, metrics, painter=painter
            )
            row_height = max(min_row_height, 2 * pad_y + len(lines) * line_height)
            measured.append((index, lines, line_height, row_height))
            total_h += row_height
            if index > 0:
                total_h += row_gap
        return measured, total_h

    target_list_width = max(40, int(out.get('target_inner_width', criteria_list_rect.width)))
    measured_criteria, total_height = _measure_criteria(target_list_width)
    needs_criteria_sb = total_height > criteria_list_rect.height
    if needs_criteria_sb:
        target_list_width = max(40, target_list_width - metrics.scaled_pixels(10))
        measured_criteria, total_height = _measure_criteria(target_list_width)
    criteria_row_w = max(
        40, criteria_list_rect.width - (metrics.scaled_pixels(10) if needs_criteria_sb else 0)
    )

    max_scroll = max(0, total_height - criteria_list_rect.height)
    clamped_criteria_scroll = max(0, min(criteria_scroll, max_scroll))

    criteria_rows: list[tuple[int, pygame.Rect, pygame.Rect]] = []
    criteria_row_lines: dict[int, tuple[list[str], int, int]] = {}
    criteria_y = criteria_list_rect.top - clamped_criteria_scroll
    for criterion_index, lines, line_height, row_height in measured_criteria:
        row_rect = pygame.Rect(criteria_list_rect.left, criteria_y, criteria_row_w, row_height)
        if row_rect.bottom > criteria_list_rect.top and row_rect.top < criteria_list_rect.bottom:
            first_line_cy = row_rect.top + pad_y + line_height // 2
            remove_rect = pygame.Rect(
                row_rect.right - remove_width - remove_right_pad,
                first_line_cy - remove_height // 2,
                remove_width,
                remove_height,
            )
            criteria_rows.append((criterion_index, row_rect, remove_rect))
            criteria_row_lines[criterion_index] = (lines, line_height, pad_y)
        criteria_y += row_height + row_gap

    out['criteria_rows'] = criteria_rows
    out['criteria_row_lines'] = criteria_row_lines
    out['criteria_total'] = total_height
    out['criteria_capacity'] = criteria_list_rect.height
    out['criteria_scroll'] = clamped_criteria_scroll

    add_width = metrics.scaled_pixels(58)
    criteria_input = pygame.Rect(
        inner_x, criteria_input_top, max(40, inner_width - add_width - gap), criteria_input_height
    )
    criteria_add_button = pygame.Rect(
        criteria_input.right + gap, criteria_input.top, add_width, criteria_input_height
    )
    out['criterion_field'] = criteria_input
    out['add_criterion'] = criteria_add_button
    return out
