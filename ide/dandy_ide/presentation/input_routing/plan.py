import contextlib

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import DandyUsageError
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CommitField,
    HandledClick,
    RoutingOutcome,
    StartCreatePlan,
)


def handle_click(
    position: tuple[int, int], widgets: PanelWidgets, service: IdeService
) -> RoutingOutcome:
    view_state: PanelViewState = widgets['view_state']
    if view_state == PanelViewState.COMPACT:
        compact_rows = widgets.get('compact_rows', [])
        hit_compact = hovered_vertical_row_index(position, [r for _id, r in compact_rows])
        if hit_compact is not None:
            plan_id, _row_rect = compact_rows[hit_compact]
            with service.navigation_transaction():
                service.select_plan(plan_id)
                service.select_panel('plan')
            return ClearField(cancel_create='plan')
        service.select_panel('plan')
        return HandledClick()

    if view_state == PanelViewState.INFO:
        cards = widgets.get('cards', [])
        hit_card = hovered_vertical_row_index(position, [r for _id, r in cards])
        if hit_card is not None:
            plan_id, _card_rect = cards[hit_card]
            with service.navigation_transaction():
                service.select_plan(plan_id)
                service.select_panel('plan')
            return ClearField(cancel_create='plan')
        service.select_panel('plan')
        return HandledClick()

    if 'open_spec' in widgets and widgets['open_spec'].collidepoint(position):
        service.select_panel('spec')
        return HandledClick()

    if 'toggle_archived' in widgets and widgets['toggle_archived'].collidepoint(position):
        service.toggle_show_archived('plan')
        return HandledClick()

    if 'new_plan' in widgets and widgets['new_plan'].collidepoint(position):
        return StartCreatePlan()

    plan_rows = widgets.get('plan_rows', [])
    hit_plan = hovered_vertical_row_index(position, [r for _id, r, _p, _d in plan_rows])
    if hit_plan is not None:
        plan_id, _row_rect, promote_rect, demote_rect = plan_rows[hit_plan]
        selected_spec = service.planning.library.selected_spec
        open_plan_ids = (
            {p.id for p in selected_spec.open_plans} if selected_spec is not None else set()
        )
        can_reorder = len(open_plan_ids) > 1
        if can_reorder and plan_id in open_plan_ids:
            if promote_rect.collidepoint(position):
                service.set_plan_focus_area('plans')
                service.promote_plan(plan_id)
                return HandledClick()
            if demote_rect.collidepoint(position):
                service.set_plan_focus_area('plans')
                service.demote_plan(plan_id)
                return HandledClick()
        service.set_plan_focus_area('plans')
        service.select_plan(plan_id)
        return ClearField(cancel_create='plan')

    if 'new_plan_name' in widgets and widgets['new_plan_name'].collidepoint(position):
        return ActivateField('plan_new_name', '')
    if 'new_plan_state' in widgets and widgets['new_plan_state'].collidepoint(position):
        return ActivateField('plan_new_state', '')
    if 'submit_plan' in widgets and widgets['submit_plan'].collidepoint(position):
        return CommitField()

    if 'halt_agent' in widgets and widgets['halt_agent'].collidepoint(position):
        service.halt_agent()
        return HandledClick()

    if 'cancel_approval_btn' in widgets and widgets['cancel_approval_btn'].collidepoint(position):
        service.cancel_plan_approval()
        return HandledClick()

    if 'approve_btn' in widgets and widgets['approve_btn'].collidepoint(position):
        plan = service.planning.library.selected_plan
        if plan is not None and plan.status.value in ('halted', 'errored'):
            service.resume_agent(plan.id)
        elif (
            plan is not None
            and plan.status.value == 'attention'
            and plan.has_unacknowledged_deviations
        ):
            service.inspect_deviation()
        else:
            with contextlib.suppress(DandyUsageError):
                service.approve_plan()
        return HandledClick()

    if 'status_btn' in widgets and widgets['status_btn'].collidepoint(position):
        service.cycle_plan_status()
        return HandledClick()

    if 'archive_btn' in widgets and widgets['archive_btn'].collidepoint(position):
        plan = service.planning.library.selected_plan
        if plan is not None:
            with contextlib.suppress(DandyUsageError):
                service.set_plan_archived(not plan.archived, plan.id)
        return ClearField(cancel_create='plan')

    if 'generate_tasks' in widgets and widgets['generate_tasks'].collidepoint(position):
        plan = service.planning.library.selected_plan
        if plan is not None and plan.is_valid and not plan.archived and not plan.generating_tasks:
            service.generate_plan_tasks()
        return HandledClick()

    if 'steer_send' in widgets and widgets['steer_send'].collidepoint(position):
        return CommitField()

    if 'steer_input' in widgets and widgets['steer_input'].collidepoint(position):
        return ActivateField('plan_steer', '')

    if 'add_task' in widgets and widgets['add_task'].collidepoint(position):
        return CommitField()

    if 'new_task_input' in widgets and widgets['new_task_input'].collidepoint(position):
        service.set_plan_focus_area('tasks')
        return ActivateField('plan_task_input', '')

    if 'rollback_cancel' in widgets and widgets['rollback_cancel'].collidepoint(position):
        service.cancel_plan_rollback()
        return HandledClick()

    if 'rollback_confirm' in widgets and widgets['rollback_confirm'].collidepoint(position):
        service.confirm_plan_rollback()
        return ClearField(cancel_create='plan')

    plan = service.planning.library.selected_plan
    if (
        plan is not None
        and 'edit_plan_name' in widgets
        and widgets['edit_plan_name'].collidepoint(position)
    ):
        if not plan.archived:
            return ActivateField('plan_edit_name', plan.name)
        return HandledClick()

    in_viewport = (
        widgets['detail_viewport'].collidepoint(position) if 'detail_viewport' in widgets else True
    )
    if in_viewport:
        for diagram_key, toggle_rect in widgets.get('diagram_toggle_buttons', []):
            if toggle_rect.collidepoint(position):
                service.discover.toggle_diagram_source(diagram_key)
                return HandledClick()

        for link, link_rect in widgets.get('link_buttons', []):
            if link_rect.collidepoint(position):
                service.open_ide_link(link)
                return HandledClick()

        for source_text, title_text, expand_rect in widgets.get('diagram_expand_buttons', []):
            if expand_rect.collidepoint(position):
                service.open_diagram_inspector(source_text, title_text)
                return HandledClick()

        if 'timing_header' in widgets and widgets['timing_header'].collidepoint(position):
            service.workspace.plan_timing_expanded = not service.workspace.plan_timing_expanded
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()

        if 'toggle_steer' in widgets and widgets['toggle_steer'].collidepoint(position):
            opened = not service.workspace.plan_steering_open
            service.workspace.plan_steering_open = opened
            service.emit(FeedbackEvent.NAVIGATE)
            if opened:
                return ActivateField('plan_steer', '')
            return HandledClick()

        if 'toggle_archived_tasks' in widgets and widgets['toggle_archived_tasks'].collidepoint(
            position
        ):
            service.toggle_show_archived('task')
            return HandledClick()

        if 'checkpoint_diff' in widgets and widgets['checkpoint_diff'].collidepoint(position):
            service.view_plan_checkpoint_diff()
            return HandledClick()

        if 'checkpoint_rollback' in widgets and widgets['checkpoint_rollback'].collidepoint(
            position
        ):
            service.arm_plan_rollback()
            return HandledClick()

        for task_id, ack_rect in widgets.get('task_deviation_acks', {}).items():
            if ack_rect.collidepoint(position):
                service.select_task(task_id)
                clicked_task = (
                    next((t for t in plan.tasks if t.id == task_id), None)
                    if plan is not None
                    else None
                )
                if clicked_task is not None and clicked_task.unacknowledged_deviations:
                    service.acknowledge_deviation(clicked_task.unacknowledged_deviations[0].id)
                elif clicked_task is not None and clicked_task.deviations:
                    service.inspect_deviation(clicked_task.deviations[-1].id)
                return HandledClick()

        for task_id, dev_rect in widgets.get('task_deviation_banners', {}).items():
            if dev_rect.collidepoint(position):
                service.select_task(task_id)
                clicked_task = (
                    next((t for t in plan.tasks if t.id == task_id), None)
                    if plan is not None
                    else None
                )
                if clicked_task is not None and clicked_task.deviations:
                    target_dev = (
                        clicked_task.unacknowledged_deviations[0]
                        if clicked_task.unacknowledged_deviations
                        else clicked_task.deviations[-1]
                    )
                    service.inspect_deviation(target_dev.id)
                return HandledClick()

        task_rows = widgets.get('task_rows', [])
        hit_task = hovered_vertical_row_index(position, [r for _id, r, _s in task_rows])
        if hit_task is not None:
            task_id, _row_rect, status_rect = task_rows[hit_task]
            service.set_plan_focus_area('tasks')
            service.select_task(task_id)
            if status_rect.collidepoint(position):
                service.cycle_task_status()
            return HandledClick()

        if (
            plan is not None
            and 'edit_plan_state' in widgets
            and widgets['edit_plan_state'].collidepoint(position)
        ):
            if not plan.archived:
                return ActivateField('plan_edit_state', plan.planned_state)
            return HandledClick()

    if 'list_pane' in widgets and widgets['list_pane'].collidepoint(position):
        service.set_plan_focus_area('plans')
    elif 'detail_pane' in widgets and widgets['detail_pane'].collidepoint(position):
        service.set_plan_focus_area('tasks')

    return HandledClick()
