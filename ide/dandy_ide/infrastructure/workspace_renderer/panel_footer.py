from dataclasses import dataclass, replace

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


@dataclass(frozen=True)
class SideFooterSummary:
    label: str
    value: str
    tone_role: str | None = None
    dot_role: str | None = None
    centered: bool = False


def summarize_side_footer(panel_id: str, ide: IdeService) -> SideFooterSummary:
    if panel_id == 'discover':
        return _summarize_discover(ide)
    if panel_id == 'spec':
        return replace(_summarize_spec(ide), tone_role=None, dot_role=None)
    if panel_id == 'plan':
        return replace(_summarize_plan(ide), tone_role=None, dot_role=None)
    return SideFooterSummary(label='', value='')


def _summarize_discover(ide: IdeService) -> SideFooterSummary:
    library = ide.discover.library
    active_chats = library.active_chats
    running = library.running_chat_count
    if running > 0:
        return SideFooterSummary(
            label='Thinking',
            value=str(running),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    unread = sum(1 for chat in active_chats if chat.has_new_output)
    if unread > 0:
        return SideFooterSummary(
            label='New reply' if unread == 1 else 'New replies',
            value=str(unread),
            tone_role='accent',
            dot_role='accent',
        )
    return SideFooterSummary(label='Chats', value='', centered=True)


def _summarize_spec(ide: IdeService) -> SideFooterSummary:
    library = ide.planning.library
    active_specs = library.active_specs
    archived = library.archived_spec_count

    classifying = sum(1 for spec in active_specs if spec.classifying)
    if classifying > 0:
        return SideFooterSummary(
            label='Classifying',
            value=str(classifying),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    zero_working = sum(1 for spec in active_specs if spec.zero_state_working)
    if zero_working > 0:
        return SideFooterSummary(
            label='Zero state',
            value=str(zero_working),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    asking = sum(1 for spec in active_specs if spec.asking_questions)
    if asking > 0:
        return SideFooterSummary(
            label='Questions',
            value=str(asking),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    suggesting = sum(1 for spec in active_specs if spec.suggesting_criteria)
    if suggesting > 0:
        return SideFooterSummary(
            label='Criteria',
            value=str(suggesting),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    generating = sum(1 for spec in active_specs if spec.generating_plans)
    if generating > 0:
        return SideFooterSummary(
            label='Drafting',
            value=str(generating),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )
    validating = sum(1 for spec in active_specs if spec.validating_criteria)
    if validating > 0:
        return SideFooterSummary(
            label='Validating',
            value=str(validating),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )

    if not active_specs:
        if archived > 0:
            return SideFooterSummary(label='Archived', value=str(archived))
        return SideFooterSummary(label='No specs', value='0')

    unanswered_q = sum(spec.unanswered_question_count for spec in active_specs)
    if unanswered_q > 0:
        return SideFooterSummary(
            label='Questions',
            value=str(unanswered_q),
            tone_role='status_attention',
            dot_role='status_attention',
        )

    attention_specs = sum(
        1
        for spec in active_specs
        if spec.status == WorkStatus.ATTENTION or spec.unacknowledged_deviation_count > 0
    )
    if attention_specs > 0:
        return SideFooterSummary(
            label='Attention',
            value=str(attention_specs),
            tone_role='status_attention',
            dot_role='status_attention',
        )

    errored = sum(1 for spec in active_specs if spec.status == WorkStatus.ERRORED)
    if errored > 0:
        return SideFooterSummary(
            label='Errored',
            value=str(errored),
            tone_role='status_errored',
            dot_role='status_errored',
        )
    halted = sum(1 for spec in active_specs if spec.status == WorkStatus.HALTED)
    if halted > 0:
        return SideFooterSummary(
            label='Halted', value=str(halted), tone_role='status_halted', dot_role='status_halted'
        )
    reviewing = sum(1 for spec in active_specs if spec.status == WorkStatus.REVIEWING)
    if reviewing > 0:
        return SideFooterSummary(
            label='Reviewing',
            value=str(reviewing),
            tone_role='status_reviewing',
            dot_role='status_reviewing',
        )

    total_specs = len(active_specs)
    complete_specs = sum(1 for spec in active_specs if spec.status == WorkStatus.COMPLETE)
    in_progress = sum(1 for spec in active_specs if spec.status == WorkStatus.IN_PROGRESS)
    if in_progress > 0:
        return SideFooterSummary(
            label='In Progress',
            value=f'{complete_specs}/{total_specs}',
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )

    selected = library.selected_spec
    if selected is not None and not selected.archived:
        if selected.is_quick:
            tone = (
                f'status_{selected.status.value}'
                if selected.status != WorkStatus.PLANNING
                else None
            )
            return SideFooterSummary(
                label='Quick spec', value=selected.status.label, tone_role=tone
            )
        if selected.criteria:
            done_c = len(selected.completed_criteria)
            total_c = len(selected.criteria)
            return SideFooterSummary(
                label='Criteria',
                value=f'{done_c}/{total_c}',
                tone_role='status_complete' if done_c >= total_c else None,
            )
        return SideFooterSummary(label='Add criteria', value=str(total_specs), tone_role='warning')

    return SideFooterSummary(
        label='Specs',
        value=f'{complete_specs}/{total_specs}',
        tone_role='status_complete' if complete_specs == total_specs else None,
    )


def _summarize_plan(ide: IdeService) -> SideFooterSummary:
    spec = ide.planning.library.selected_spec
    if spec is None or not spec.is_valid:
        return SideFooterSummary(label='Locked', value='0')

    if spec.generating_plans:
        return SideFooterSummary(
            label='Drafting',
            value='…',
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )

    active_plans = spec.active_plans
    if not active_plans:
        archived_plans = spec.archived_plan_count
        if archived_plans > 0:
            return SideFooterSummary(label='Archived', value=str(archived_plans))
        return SideFooterSummary(label='No plans', value='0')

    generating = sum(1 for plan in active_plans if plan.generating_tasks)
    if generating > 0:
        return SideFooterSummary(
            label='Drafting',
            value=str(generating),
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )

    total_tasks = sum(len(plan.active_tasks) for plan in active_plans)
    done_tasks = sum(plan.completed_task_count for plan in active_plans)
    task_ratio = f'{done_tasks}/{total_tasks}' if total_tasks > 0 else str(len(active_plans))

    running_plans = [plan for plan in active_plans if plan.status == WorkStatus.IN_PROGRESS]
    if ide.planning.is_agent_running or running_plans:
        return SideFooterSummary(
            label='Running',
            value=task_ratio,
            tone_role='status_in_progress',
            dot_role='status_in_progress',
        )

    countdown_plans = [
        plan
        for plan in active_plans
        if plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0
    ]
    if countdown_plans:
        soonest = min(plan.approval_countdown for plan in countdown_plans)
        seconds = max(1, round(soonest))
        return SideFooterSummary(
            label='Starting',
            value=f'{seconds}s',
            tone_role='status_approved',
            dot_role='status_approved',
        )

    unack_deviations = sum(len(plan.unacknowledged_deviations) for plan in active_plans)
    if unack_deviations > 0:
        return SideFooterSummary(
            label='Deviations',
            value=str(unack_deviations),
            tone_role='status_attention',
            dot_role='status_attention',
        )

    attention_plans = sum(1 for plan in active_plans if plan.status == WorkStatus.ATTENTION)
    if attention_plans > 0:
        return SideFooterSummary(
            label='Attention',
            value=str(attention_plans),
            tone_role='status_attention',
            dot_role='status_attention',
        )

    errored = sum(1 for plan in active_plans if plan.status == WorkStatus.ERRORED)
    if errored > 0:
        return SideFooterSummary(
            label='Errored', value=task_ratio, tone_role='status_errored', dot_role='status_errored'
        )
    halted = sum(1 for plan in active_plans if plan.status == WorkStatus.HALTED)
    if halted > 0:
        return SideFooterSummary(
            label='Halted', value=task_ratio, tone_role='status_halted', dot_role='status_halted'
        )
    approved = sum(1 for plan in active_plans if plan.status == WorkStatus.APPROVED)
    if approved > 0:
        return SideFooterSummary(
            label='Approved',
            value=task_ratio,
            tone_role='status_approved',
            dot_role='status_approved',
        )
    if all(plan.status == WorkStatus.COMPLETE for plan in active_plans):
        return SideFooterSummary(
            label='Complete',
            value=f'{len(active_plans)}/{len(active_plans)}',
            tone_role='status_complete',
        )

    if total_tasks > 0:
        return SideFooterSummary(label='Tasks', value=task_ratio)
    return SideFooterSummary(label='Plans', value=str(len(active_plans)))


def draw_side_footer(
    painter: Painter,
    footer_rect: pygame.Rect,
    summary: SideFooterSummary,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if footer_rect.height <= 0 or footer_rect.width <= 0:
        return
    theme = painter.theme
    hovered = mouse_pos is not None and footer_rect.collidepoint(mouse_pos)
    pygame.draw.rect(painter.surface, theme.box if hovered else theme.surface, footer_rect)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (footer_rect.left, footer_rect.top - 1),
        (footer_rect.right, footer_rect.top - 1),
        1,
    )

    if summary.tone_role is not None:
        text_color = theme.color(summary.tone_role)
    elif hovered:
        text_color = theme.text
    else:
        text_color = painter.hint_color()

    value_color = (
        theme.text
        if hovered
        else (
            theme.color(summary.tone_role)
            if summary.tone_role is not None
            else painter.hint_color()
        )
    )

    pad_x = painter.scaled_pixels(8)
    if summary.centered and not summary.value and summary.dot_role is None and summary.label:
        label_surface = painter.glyphs(painter.hint_font, summary.label, text_color)
        if label_surface.get_width() <= max(0, footer_rect.width - 2 * pad_x):
            painter.surface.blit(label_surface, label_surface.get_rect(center=footer_rect.center))
        else:
            painter.clipped(
                summary.label,
                pygame.Rect(
                    footer_rect.left + pad_x,
                    footer_rect.top,
                    max(0, footer_rect.width - 2 * pad_x),
                    footer_rect.height,
                ),
                text_color,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
        return

    label_left = footer_rect.left + pad_x

    if summary.dot_role is not None and footer_rect.width >= painter.scaled_pixels(48):
        dot_radius = max(2, painter.scaled_pixels(2))
        dot_center_x = label_left + dot_radius
        pygame.draw.circle(
            painter.surface,
            theme.color(summary.dot_role),
            (dot_center_x, footer_rect.centery),
            dot_radius,
        )
        label_left = dot_center_x + dot_radius + painter.scaled_pixels(5)

    right_limit = footer_rect.right - pad_x
    if summary.value:
        value_surface = painter.glyphs(painter.hint_font, summary.value, value_color)
        value_rect = value_surface.get_rect(midright=(right_limit, footer_rect.centery))
        if value_rect.left >= footer_rect.left + pad_x:
            painter.surface.blit(value_surface, value_rect)
            right_limit = value_rect.left - painter.scaled_pixels(4)

    label_width = max(0, right_limit - label_left)
    if label_width > 0 and summary.label:
        painter.clipped(
            summary.label,
            pygame.Rect(label_left, footer_rect.top, label_width, footer_rect.height),
            text_color,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
