from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning.status import WorkStatus
from dandy_ide.infrastructure.workspace_renderer.planning.rows import (
    ROW_CORNER_RADIUS,
    draw_theme_button,
)
from dandy_ide.infrastructure.workspace_renderer.planning.timing_ui import format_timing_pill_label

if TYPE_CHECKING:
    from dandy_ide.domain.planning.plan import Plan
    from dandy_ide.domain.planning.specification import Specification
    from dandy_ide.domain.planning.task import Task
    from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


@dataclass(frozen=True)
class MeasuredTaskRow:
    task: Task
    lines: tuple[str, ...]
    line_height: int
    scout_label: str
    scout_active: bool
    deviation_label: str
    deviation_id: str | None
    deviation_unacknowledged: bool
    height: int


@dataclass(frozen=True)
class MeasuredPlanEntry:
    plan: Plan
    index: int
    state_lines: tuple[str, ...]
    state_line_height: int
    sentinel_line: str
    tasks: tuple[MeasuredTaskRow, ...]
    header_height: int
    height: int


@dataclass(frozen=True)
class MeasuredPlansSection:
    entries: tuple[MeasuredPlanEntry, ...]
    box_height: int


def _wrap_small_lines(
    text: str,
    max_width: int,
    metrics: Metrics,
    painter: Painter | None,
    *,
    use_hint_font: bool = False,
    max_lines: int | None = None,
) -> tuple[list[str], int]:
    effective_width = max(24, max_width)
    if painter is not None:
        font = painter.hint_font if use_hint_font else painter.small_font
        line_height = font.get_height() + painter.scaled_pixels(3)
        wrapped = painter._wrap(text, effective_width, font, max_lines=max_lines)
        return wrapped or [''], line_height
    char_width = max(5, metrics.scaled_pixels(6 if use_hint_font else 7))
    line_height = max(13, metrics.scaled_pixels(16 if use_hint_font else 19))
    max_chars = max(1, effective_width // char_width)
    lines: list[str] = []
    for paragraph in text.splitlines() or ['']:
        current = ''
        for word in paragraph.split(' '):
            candidate = word if not current else f'{current} {word}'
            if len(candidate) <= max_chars or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        if lines[-1]:
            lines[-1] = lines[-1][:-1].rstrip() + '…'
    return lines or [''], line_height


def _task_scout_tag(task: Task) -> tuple[str, bool]:
    if task.archived or task.status in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS):
        return '', False
    if task.scouting:
        return 'Scouting…', True
    if task.brief is not None:
        return 'Scouted', False
    return '', False


def format_plans_header_label(spec: Specification) -> str:
    if spec.generating_plans:
        return 'PLANS & TASKS · Drafting…'
    active_plans = spec.active_plans
    plan_total = len(active_plans)
    if plan_total == 0:
        return 'PLANS & TASKS'
    plan_done = spec.completed_plan_count
    task_done = spec.completed_task_count
    task_total = spec.total_task_count
    plan_word = 'plan' if plan_total == 1 else 'plans'
    parts = [f'PLANS & TASKS · {plan_done}/{plan_total} {plan_word}']
    if task_total > 0:
        task_word = 'task' if task_total == 1 else 'tasks'
        parts.append(f'{task_done}/{task_total} {task_word}')
    if spec.is_verifying_plan:
        parts.append('Verifying…')
    unack = spec.unacknowledged_deviation_count
    if unack > 0:
        dev_word = 'deviation' if unack == 1 else 'deviations'
        parts.append(f'{unack} {dev_word}')
    return ' · '.join(parts)


def measure_plans_section(
    spec: Specification,
    width: int,
    metrics: Metrics,
    *,
    expanded: bool,
    painter: Painter | None = None,
) -> MeasuredPlansSection:
    if not expanded:
        return MeasuredPlansSection(entries=(), box_height=0)

    plan_header_height = metrics.scaled_pixels(22)
    plan_gap = metrics.scaled_pixels(12)
    task_indent = metrics.scaled_pixels(14)
    task_marker_width = metrics.scaled_pixels(18)
    task_gap = metrics.scaled_pixels(4)
    meta_row_height = metrics.scaled_pixels(18)

    inner_width = max(40, width)
    task_text_width = max(40, inner_width - task_indent - task_marker_width)

    active_plans = spec.active_plans
    if not active_plans:
        return MeasuredPlansSection(entries=(), box_height=metrics.scaled_pixels(20))

    measured_plans: list[MeasuredPlanEntry] = []
    content_height = 0
    for plan_index, plan in enumerate(active_plans, start=1):
        plan_height = plan_header_height

        state_lines: list[str] = []
        state_line_height = metrics.scaled_pixels(16)
        cleaned_state = ' '.join(plan.planned_state.split())
        if cleaned_state and (
            not spec.is_quick or cleaned_state != ' '.join(spec.end_state.split())
        ):
            state_lines, state_line_height = _wrap_small_lines(
                cleaned_state,
                inner_width - metrics.scaled_pixels(12),
                metrics,
                painter,
                use_hint_font=True,
                max_lines=2,
            )
            plan_height += len(state_lines) * state_line_height + metrics.scaled_pixels(3)

        sentinel_line = ''
        if plan.sentinel_summary.strip():
            sentinel_line = f'Sentinel: {" ".join(plan.sentinel_summary.split())}'
            plan_height += metrics.scaled_pixels(16) + metrics.scaled_pixels(2)

        measured_tasks: list[MeasuredTaskRow] = []
        active_tasks = plan.active_tasks
        if active_tasks:
            plan_height += metrics.scaled_pixels(4)
        for task_idx, task in enumerate(active_tasks):
            lines, line_height = _wrap_small_lines(
                task.instructions, task_text_width, metrics, painter, use_hint_font=False
            )
            scout_label, scout_active = _task_scout_tag(task)
            unack_devs = task.unacknowledged_deviations
            deviation_id: str | None = None
            deviation_label = ''
            deviation_unack = False
            if unack_devs:
                deviation_id = unack_devs[0].id
                count = len(unack_devs)
                deviation_label = f'{count} deviation{"s" if count != 1 else ""}'
                deviation_unack = True
            elif task.deviations:
                deviation_id = task.deviations[-1].id
                count = len(task.deviations)
                deviation_label = f'✓ {count} deviation{"s" if count != 1 else ""}'
                deviation_unack = False

            has_meta = bool(scout_label or deviation_label)
            task_height = len(lines) * line_height + (
                meta_row_height + metrics.scaled_pixels(2) if has_meta else 0
            )
            measured_tasks.append(
                MeasuredTaskRow(
                    task=task,
                    lines=tuple(lines),
                    line_height=line_height,
                    scout_label=scout_label,
                    scout_active=scout_active,
                    deviation_label=deviation_label,
                    deviation_id=deviation_id,
                    deviation_unacknowledged=deviation_unack,
                    height=task_height,
                )
            )
            plan_height += task_height
            if task_idx > 0:
                plan_height += task_gap

        measured_plans.append(
            MeasuredPlanEntry(
                plan=plan,
                index=plan_index,
                state_lines=tuple(state_lines),
                state_line_height=state_line_height,
                sentinel_line=sentinel_line,
                tasks=tuple(measured_tasks),
                header_height=plan_header_height,
                height=plan_height,
            )
        )
        content_height += plan_height
        if plan_index > 1:
            content_height += plan_gap

    return MeasuredPlansSection(entries=tuple(measured_plans), box_height=content_height)


def _task_status_glyph(status: WorkStatus) -> str:
    if status == WorkStatus.COMPLETE:
        return '✓'
    if status == WorkStatus.IN_PROGRESS:
        return '●'
    if status in (WorkStatus.ATTENTION, WorkStatus.ERRORED):
        return '!'
    if status == WorkStatus.HALTED:
        return '‖'
    return '○'


def draw_plans_section(
    painter: Painter,
    header_rect: pygame.Rect,
    box_rect: pygame.Rect | None,
    *,
    spec: Specification,
    measured: MeasuredPlansSection | None,
    expanded: bool,
    mouse_pos: tuple[int, int] | None,
    accent: tuple[int, int, int],
    in_viewport: bool,
    clip_rect: pygame.Rect,
    checkpoint_diff_rect: pygame.Rect | None = None,
    checkpoint_rollback_rect: pygame.Rect | None = None,
    deviation_buttons: list[tuple[str, pygame.Rect]] | None = None,
) -> None:
    theme = painter.theme
    header_right = header_rect.right

    if checkpoint_rollback_rect is not None:
        rb_hovered = (
            in_viewport
            and mouse_pos is not None
            and checkpoint_rollback_rect.collidepoint(mouse_pos)
        )
        draw_theme_button(
            painter, checkpoint_rollback_rect, 'Rollback', solid=False, hovered=rb_hovered
        )
        header_right = min(header_right, checkpoint_rollback_rect.left - painter.scaled_pixels(4))

    if checkpoint_diff_rect is not None:
        diff_hovered = (
            in_viewport and mouse_pos is not None and checkpoint_diff_rect.collidepoint(mouse_pos)
        )
        draw_theme_button(painter, checkpoint_diff_rect, 'Diff', solid=False, hovered=diff_hovered)
        header_right = min(header_right, checkpoint_diff_rect.left - painter.scaled_pixels(6))

    toggle_rect = pygame.Rect(
        header_rect.left,
        header_rect.top,
        max(20, header_right - header_rect.left),
        header_rect.height,
    )
    header_hovered = in_viewport and mouse_pos is not None and toggle_rect.collidepoint(mouse_pos)
    header_label = format_plans_header_label(spec)
    has_unack = spec.unacknowledged_deviation_count > 0
    if header_hovered:
        label_color = accent
        pygame.draw.rect(
            painter.surface,
            theme.surface,
            toggle_rect.inflate(painter.scaled_pixels(6), painter.scaled_pixels(2)),
            border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
        )
    elif has_unack:
        label_color = theme.warning
    elif spec.generating_plans or spec.is_verifying_plan:
        label_color = accent
    else:
        label_color = theme.muted

    chevron_size = painter.scaled_pixels(11)
    chevron_icon = 'ui/chevron_down' if expanded else 'ui/chevron_right'
    chevron_center = (toggle_rect.left + chevron_size // 2, toggle_rect.centery)
    painter.icon(chevron_icon, chevron_center, chevron_size, label_color)
    text_left = toggle_rect.left + chevron_size + painter.scaled_pixels(4)
    painter.clipped(
        header_label,
        pygame.Rect(
            text_left, toggle_rect.top, max(10, toggle_rect.right - text_left), toggle_rect.height
        ),
        label_color,
        small=True,
        pad=0,
        font=painter.hint_font,
    )

    if not expanded or box_rect is None:
        return
    if box_rect.bottom < clip_rect.top or box_rect.top > clip_rect.bottom:
        return

    plan_gap = painter.scaled_pixels(12)
    task_indent = painter.scaled_pixels(14)
    task_marker_width = painter.scaled_pixels(18)
    task_gap = painter.scaled_pixels(4)
    meta_row_height = painter.scaled_pixels(18)

    if measured is None or not measured.entries:
        empty_text = (
            'Generating plans and tasks…' if spec.generating_plans else 'No execution plans yet'
        )
        painter.clipped(
            empty_text,
            pygame.Rect(
                box_rect.left, box_rect.top, max(20, box_rect.width), painter.scaled_pixels(20)
            ),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        return

    cursor_y = box_rect.top
    inner_left = box_rect.left
    inner_right = box_rect.right
    inner_width = max(20, inner_right - inner_left)

    for entry_idx, entry in enumerate(measured.entries):
        if entry_idx > 0:
            divider_y = cursor_y - plan_gap // 2
            if clip_rect.top <= divider_y <= clip_rect.bottom:
                pygame.draw.line(
                    painter.surface,
                    theme.border,
                    (inner_left, divider_y),
                    (inner_right, divider_y),
                    1,
                )

        plan = entry.plan
        plan_status_color = theme.status(plan.status.value)
        plan_header_rect = pygame.Rect(inner_left, cursor_y, inner_width, entry.header_height)

        if plan_header_rect.bottom >= clip_rect.top and plan_header_rect.top <= clip_rect.bottom:
            dot_radius = painter.indicator_dot_radius
            dot_x = inner_left + dot_radius + painter.scaled_pixels(1)
            painter.indicator_dot((dot_x, plan_header_rect.centery), plan_status_color)

            status_text = 'Verifying…' if plan.verifying else plan.status.label
            timing_pill = format_timing_pill_label(plan.timing)
            right_label = f'{status_text} · {timing_pill}' if timing_pill else status_text
            right_width = painter._measure_text(
                painter.hint_font, right_label
            ) + painter.scaled_pixels(2)
            right_x = max(inner_left + painter.scaled_pixels(80), inner_right - right_width)
            painter.clipped(
                right_label,
                pygame.Rect(
                    right_x,
                    plan_header_rect.top,
                    max(10, inner_right - right_x),
                    plan_header_rect.height,
                ),
                accent if plan.verifying else plan_status_color,
                small=True,
                pad=0,
                font=painter.hint_font,
            )

            name_left = dot_x + dot_radius + painter.scaled_pixels(6)
            name_label = f'{entry.index}. {plan.name}'
            name_color = (
                theme.muted if (spec.archived or plan.status == WorkStatus.COMPLETE) else theme.text
            )
            painter.clipped(
                name_label,
                pygame.Rect(
                    name_left,
                    plan_header_rect.top,
                    max(20, right_x - name_left - painter.scaled_pixels(6)),
                    plan_header_rect.height,
                ),
                name_color,
                small=True,
                pad=0,
                font=painter.small_bold_font,
            )

        cursor_y += entry.header_height

        if entry.state_lines:
            state_left = inner_left + painter.scaled_pixels(12)
            state_width = max(20, inner_right - state_left)
            for state_line in entry.state_lines:
                line_rect = pygame.Rect(state_left, cursor_y, state_width, entry.state_line_height)
                if line_rect.bottom >= clip_rect.top and line_rect.top <= clip_rect.bottom:
                    painter.clipped(
                        state_line,
                        line_rect,
                        theme.muted,
                        small=True,
                        pad=0,
                        font=painter.hint_font,
                    )
                cursor_y += entry.state_line_height
            cursor_y += painter.scaled_pixels(3)

        if entry.sentinel_line:
            sentinel_h = painter.scaled_pixels(16)
            sentinel_rect = pygame.Rect(
                inner_left + painter.scaled_pixels(12),
                cursor_y,
                max(20, inner_width - painter.scaled_pixels(12)),
                sentinel_h,
            )
            if sentinel_rect.bottom >= clip_rect.top and sentinel_rect.top <= clip_rect.bottom:
                painter.clipped(
                    entry.sentinel_line,
                    sentinel_rect,
                    theme.color('status_complete'),
                    small=True,
                    pad=0,
                    font=painter.hint_font,
                )
            cursor_y += sentinel_h + painter.scaled_pixels(2)

        if entry.tasks:
            cursor_y += painter.scaled_pixels(4)

        for task_idx, task_row in enumerate(entry.tasks):
            if task_idx > 0:
                cursor_y += task_gap
            task = task_row.task
            task_top = cursor_y
            task_bottom = task_top + task_row.height
            if task_bottom >= clip_rect.top and task_top <= clip_rect.bottom:
                task_status_color = theme.status(task.status.value)
                marker_x = inner_left + task_indent
                marker_rect = pygame.Rect(
                    marker_x, task_top, task_marker_width, task_row.line_height
                )
                if task.status in (
                    WorkStatus.COMPLETE,
                    WorkStatus.ATTENTION,
                    WorkStatus.ERRORED,
                    WorkStatus.HALTED,
                ):
                    painter.clipped(
                        _task_status_glyph(task.status),
                        marker_rect,
                        task_status_color,
                        small=True,
                        pad=0,
                        font=painter.hint_font,
                    )
                else:
                    dot_cx = (
                        marker_rect.left + painter.indicator_dot_radius + painter.scaled_pixels(1)
                    )
                    painter.indicator_dot(
                        (dot_cx, marker_rect.centery),
                        task_status_color,
                        hollow=(task.status != WorkStatus.IN_PROGRESS),
                    )

                text_x = marker_x + task_marker_width
                text_color = (
                    theme.muted
                    if (spec.archived or task.status == WorkStatus.COMPLETE)
                    else theme.text
                )
                line_y = task_top
                for line_text in task_row.lines:
                    if line_text:
                        surf = painter.glyphs(painter.small_font, line_text, text_color)
                        painter.surface.blit(
                            surf, (text_x, line_y + (task_row.line_height - surf.get_height()) // 2)
                        )
                    line_y += task_row.line_height

                if task_row.scout_label or task_row.deviation_label:
                    meta_y = line_y + painter.scaled_pixels(2)
                    meta_x = text_x
                    if task_row.deviation_label and task_row.deviation_id is not None:
                        dev_color = (
                            theme.warning
                            if task_row.deviation_unacknowledged
                            else theme.color('status_complete')
                        )
                        badge_w = painter._measure_text(
                            painter.hint_font, task_row.deviation_label
                        ) + painter.scaled_pixels(12)
                        badge_rect = pygame.Rect(meta_x, meta_y, badge_w, meta_row_height)
                        badge_hovered = (
                            in_viewport
                            and mouse_pos is not None
                            and badge_rect.collidepoint(mouse_pos)
                        )
                        painter.box(
                            badge_rect,
                            border=dev_color if badge_hovered else theme.border_strong,
                            fill=theme.selected_row if badge_hovered else theme.box,
                            radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
                        )
                        badge_surface = painter.glyphs(
                            painter.hint_font, task_row.deviation_label, dev_color
                        )
                        painter.surface.blit(
                            badge_surface, badge_surface.get_rect(center=badge_rect.center)
                        )
                        if deviation_buttons is not None:
                            deviation_buttons.append((task_row.deviation_id, badge_rect))
                        meta_x = badge_rect.right + painter.scaled_pixels(6)

                    if task_row.scout_label:
                        scout_w = painter._measure_text(
                            painter.hint_font, task_row.scout_label
                        ) + painter.scaled_pixels(6)
                        painter.clipped(
                            task_row.scout_label,
                            pygame.Rect(meta_x, meta_y, scout_w, meta_row_height),
                            accent if task_row.scout_active else theme.muted,
                            small=True,
                            pad=0,
                            font=painter.hint_font,
                        )

            cursor_y = task_bottom

        cursor_y += plan_gap


def draw_deviation_banner(
    painter: Painter,
    banner_rect: pygame.Rect,
    action_rect: pygame.Rect,
    spec: Specification,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    unack_count = spec.unacknowledged_deviation_count
    total_count = len(spec.all_deviations)
    banner_hovered = mouse_pos is not None and banner_rect.collidepoint(mouse_pos)
    action_hovered = mouse_pos is not None and action_rect.collidepoint(mouse_pos)
    tone = theme.warning if unack_count > 0 else theme.color('status_complete')
    painter.box(
        banner_rect,
        border=tone if (unack_count > 0 or banner_hovered) else theme.border_strong,
        fill=theme.box if banner_hovered else theme.surface,
        radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
    )
    icon_size = painter.scaled_pixels(14)
    icon_cx = banner_rect.left + painter.scaled_pixels(10) + icon_size // 2
    painter.icon(
        'ui/warning' if unack_count > 0 else 'ui/check',
        (icon_cx, banner_rect.centery),
        icon_size,
        tone,
    )
    text_left = icon_cx + icon_size // 2 + painter.scaled_pixels(8)
    text_rect = pygame.Rect(
        text_left,
        banner_rect.top,
        max(20, action_rect.left - text_left - painter.scaled_pixels(6)),
        banner_rect.height,
    )
    dev_key = painter.hint_key('spec_inspect_deviations')
    dev_suffix = f' ({dev_key})' if dev_key else ''
    if unack_count > 0:
        verb = 'requires' if unack_count == 1 else 'require'
        label = (
            f'{unack_count} unacknowledged deviation{"s" if unack_count != 1 else ""} '
            f'{verb} review{dev_suffix}'
        )
    else:
        label = f'{total_count} deviation{"s" if total_count != 1 else ""} acknowledged{dev_suffix}'
    painter.clipped(
        label, text_rect, theme.text if unack_count > 0 else theme.muted, small=True, pad=0
    )
    draw_theme_button(
        painter,
        action_rect,
        'Review' if unack_count > 0 else 'Inspect',
        solid=unack_count > 0,
        hovered=action_hovered,
    )


def draw_rollback_banner(
    painter: Painter,
    banner_rect: pygame.Rect,
    cancel_rect: pygame.Rect,
    confirm_rect: pygame.Rect,
    checkpoint_sha: str,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    painter.box(
        banner_rect,
        border=theme.warning,
        fill=theme.surface,
        radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
    )
    short_sha = checkpoint_sha[:7]
    text_left = banner_rect.left + painter.scaled_pixels(10)
    text_rect = pygame.Rect(
        text_left,
        banner_rect.top,
        max(20, cancel_rect.left - text_left - painter.scaled_pixels(8)),
        banner_rect.height,
    )
    painter.clipped(
        f'Rollback working tree to checkpoint {short_sha}? Uncommitted edits will be reset.',
        text_rect,
        theme.text,
        small=True,
        pad=0,
    )
    draw_theme_button(
        painter,
        cancel_rect,
        'Cancel',
        solid=False,
        hovered=mouse_pos is not None and cancel_rect.collidepoint(mouse_pos),
    )
    draw_theme_button(
        painter,
        confirm_rect,
        'Confirm Rollback',
        solid=True,
        hovered=mouse_pos is not None and confirm_rect.collidepoint(mouse_pos),
    )


def draw_steering_bar(
    painter: Painter,
    steer_input_rect: pygame.Rect,
    steer_send_rect: pygame.Rect,
    notes_rect: pygame.Rect | None,
    spec: Specification,
    *,
    active: bool,
    buffer: str,
    cursor: int | None,
    is_running: bool,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    notes = spec.active_steering_notes
    if notes_rect is not None and notes:
        latest = notes[-1]
        prefix = f'Queued guidance ({len(notes)}): ' if len(notes) > 1 else 'Queued guidance: '
        painter.clipped(
            f'{prefix}{latest}', notes_rect, theme.accent, small=True, pad=0, font=painter.hint_font
        )
    placeholder = (
        'Steer running agent live... (i)' if is_running else 'Queue steering guidance... (i)'
    )
    painter.field(
        steer_input_rect,
        buffer if active else '',
        active=active,
        placeholder=placeholder,
        cursor=cursor if active else None,
    )
    draw_theme_button(
        painter,
        steer_send_rect,
        'Send',
        solid=False,
        hovered=mouse_pos is not None and steer_send_rect.collidepoint(mouse_pos),
        active=active,
    )
