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
    PickImageAttachment,
    RemakeSpec,
    RoutingOutcome,
    StartCreateSpec,
)


def handle_click(
    position: tuple[int, int], widgets: PanelWidgets, service: IdeService
) -> RoutingOutcome:
    view_state: PanelViewState = widgets['view_state']
    if view_state == PanelViewState.COMPACT:
        compact_rows = widgets.get('compact_rows', [])
        hit_compact = hovered_vertical_row_index(position, [r for _id, r in compact_rows])
        if hit_compact is not None:
            spec_id, _row_rect = compact_rows[hit_compact]
            with service.navigation_transaction():
                service.select_spec(spec_id)
                service.select_panel('build')
            return ClearField(cancel_create='spec')
        service.select_panel('build')
        return HandledClick()

    if view_state == PanelViewState.INFO:
        cards = widgets.get('cards', [])
        hit_card = hovered_vertical_row_index(position, [r for _id, r in cards])
        if hit_card is not None:
            spec_id, _card_rect = cards[hit_card]
            with service.navigation_transaction():
                service.select_spec(spec_id)
                service.select_panel('build')
            return ClearField(cancel_create='spec')
        service.select_panel('build')
        return HandledClick()

    if 'toggle_archived' in widgets and widgets['toggle_archived'].collidepoint(position):
        service.toggle_show_archived('build')
        return HandledClick()

    if 'new_spec' in widgets and widgets['new_spec'].collidepoint(position):
        return StartCreateSpec()

    spec_rows = widgets.get('spec_rows')
    if spec_rows is not None:
        open_spec_ids = {spec.id for spec in service.planning.library.open_specs}
        can_reorder = len(open_spec_ids) > 1
        hit_spec = hovered_vertical_row_index(position, [r for _id, r, _p, _d in spec_rows])
        if hit_spec is not None:
            spec_id, _card_rect, promote_rect, demote_rect = spec_rows[hit_spec]
            if can_reorder and spec_id in open_spec_ids:
                if promote_rect.collidepoint(position):
                    service.set_spec_focus_area('list')
                    service.promote_spec(spec_id)
                    return HandledClick()
                if demote_rect.collidepoint(position):
                    service.set_spec_focus_area('list')
                    service.demote_spec(spec_id)
                    return HandledClick()
            service.set_spec_focus_area('list')
            service.select_spec(spec_id)
            return ClearField(cancel_create='spec')
    else:
        cards = widgets.get('cards', [])
        hit_card = hovered_vertical_row_index(position, [r for _id, r in cards])
        if hit_card is not None:
            spec_id, _card_rect = cards[hit_card]
            service.set_spec_focus_area('list')
            service.select_spec(spec_id)
            return ClearField(cancel_create='spec')

    if 'end_state_field' in widgets and widgets['end_state_field'].collidepoint(position):
        return ActivateField('spec_end_state', '')

    if 'spec_name_field' in widgets and widgets['spec_name_field'].collidepoint(position):
        return ActivateField('spec_new_name', '')

    for img_index, remove_rect in widgets.get('remove_spec_image_buttons', []):
        if remove_rect.collidepoint(position):
            service.remove_spec_pending_image(img_index)
            return HandledClick()

    for file_index, remove_rect in widgets.get('remove_spec_file_buttons', []):
        if remove_rect.collidepoint(position):
            service.remove_spec_pending_file(file_index)
            return HandledClick()

    if 'attach_spec_image' in widgets and widgets['attach_spec_image'].collidepoint(position):
        return PickImageAttachment('spec')

    for mode_key in ('auto', 'quick', 'full'):
        widget_key = f'spec_mode_{mode_key}'
        if widget_key in widgets and widgets[widget_key].collidepoint(position):
            service.set_spec_create_mode(mode_key)
            return HandledClick()

    if 'submit_spec' in widgets and widgets['submit_spec'].collidepoint(position):
        return CommitField()

    if 'status_btn' in widgets and widgets['status_btn'].collidepoint(position):
        service.set_spec_focus_area('detail')
        service.cycle_spec_status()
        return HandledClick()

    if 'halt_agent' in widgets and widgets['halt_agent'].collidepoint(position):
        service.halt_agent()
        return HandledClick()

    if 'cancel_approval_btn' in widgets and widgets['cancel_approval_btn'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None:
            service.cancel_spec_approval(spec.id)
        return HandledClick()

    if 'approve_btn' in widgets and widgets['approve_btn'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None:
            if spec.status.value in ('halted', 'errored'):
                service.resume_spec(spec.id)
            else:
                with contextlib.suppress(DandyUsageError):
                    service.approve_spec(spec.id)
        return HandledClick()

    if 'archive_btn' in widgets and widgets['archive_btn'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None:
            with contextlib.suppress(DandyUsageError):
                service.set_spec_archived(not spec.archived, spec.id)
        return ClearField(cancel_create='spec')

    if 'convert_to_full' in widgets and widgets['convert_to_full'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None and spec.is_quick and not spec.archived:
            with contextlib.suppress(DandyUsageError):
                service.convert_spec_to_full(spec.id)
        return ClearField(cancel_create='spec')

    if 'ask_questions' in widgets and widgets['ask_questions'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None and spec.can_revise:
            with contextlib.suppress(DandyUsageError):
                service.ask_spec_questions(spec.id)
        return HandledClick()

    if 'remake_btn' in widgets and widgets['remake_btn'].collidepoint(position):
        spec = service.planning.library.selected_spec
        if spec is not None and spec.can_revise:
            return RemakeSpec()
        return HandledClick()

    if 'detail_viewport' in widgets:
        in_viewport = widgets['detail_viewport'].collidepoint(position)
    else:
        in_viewport = True

    spec = service.planning.library.selected_spec
    if spec is not None:
        if (
            'edit_spec_name' in widgets
            and widgets['edit_spec_name'].collidepoint(position)
            and not spec.archived
        ):
            service.set_spec_focus_area('detail')
            return ActivateField('spec_edit_name', spec.name or spec.default_name)

        if ('tension_action' in widgets and widgets['tension_action'].collidepoint(position)) or (
            'tension_banner' in widgets and widgets['tension_banner'].collidepoint(position)
        ):
            if spec.tensions:
                service.inspect_spec_tension(spec_id=spec.id)
            return HandledClick()

        if ('question_action' in widgets and widgets['question_action'].collidepoint(position)) or (
            'question_banner' in widgets and widgets['question_banner'].collidepoint(position)
        ):
            service.inspect_spec_question(spec_id=spec.id)
            return HandledClick()

        if (
            'deviation_action' in widgets and widgets['deviation_action'].collidepoint(position)
        ) or ('deviation_banner' in widgets and widgets['deviation_banner'].collidepoint(position)):
            service.inspect_deviation()
            return HandledClick()

        if 'rollback_cancel' in widgets and widgets['rollback_cancel'].collidepoint(position):
            service.cancel_spec_rollback()
            return HandledClick()

        if 'rollback_confirm' in widgets and widgets['rollback_confirm'].collidepoint(position):
            service.confirm_spec_rollback(spec.id)
            return ClearField(cancel_create='spec')

        if 'steer_send' in widgets and widgets['steer_send'].collidepoint(position):
            return CommitField()

        if 'steer_input' in widgets and widgets['steer_input'].collidepoint(position):
            service.set_spec_focus_area('detail')
            return ActivateField('spec_steer', '')

        if 'criterion_field' in widgets and widgets['criterion_field'].collidepoint(position):
            service.set_spec_focus_area('detail')
            return ActivateField('spec_criterion', '')

        if 'add_criterion' in widgets and widgets['add_criterion'].collidepoint(position):
            return CommitField()

        if in_viewport:
            for diagram_key, toggle_rect in widgets.get('diagram_toggle_buttons', []):
                if toggle_rect.collidepoint(position):
                    service.chat.toggle_diagram_source(diagram_key)
                    return HandledClick()

            for link, link_rect in widgets.get('link_buttons', []):
                if link_rect.collidepoint(position):
                    service.open_ide_link(link)
                    return HandledClick()

            for source_text, title_text, expand_rect in widgets.get('diagram_expand_buttons', []):
                if expand_rect.collidepoint(position):
                    service.open_diagram_inspector(source_text, title_text)
                    return HandledClick()

            if 'checkpoint_diff' in widgets and widgets['checkpoint_diff'].collidepoint(position):
                service.view_spec_checkpoint_diff(spec.id)
                return HandledClick()

            if 'checkpoint_rollback' in widgets and widgets['checkpoint_rollback'].collidepoint(
                position
            ):
                service.arm_spec_rollback(spec.id)
                return HandledClick()

            for dev_id, dev_rect in widgets.get('plan_deviation_buttons', []):
                if dev_rect.collidepoint(position):
                    service.inspect_deviation(dev_id)
                    return HandledClick()

            if 'plans_header' in widgets and widgets['plans_header'].collidepoint(position):
                service.workspace.spec_plans_expanded = not service.workspace.spec_plans_expanded
                service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()

            if 'timing_header' in widgets and widgets['timing_header'].collidepoint(position):
                service.workspace.spec_timing_expanded = not service.workspace.spec_timing_expanded
                service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()

            if (
                'end_state_box' in widgets
                and widgets['end_state_box'].collidepoint(position)
                and spec.can_revise
            ):
                service.set_spec_focus_area('detail')
                return ActivateField('spec_edit_end_state', spec.end_state)

            if (
                'source_chat_btn' in widgets
                and widgets['source_chat_btn'].collidepoint(position)
                and spec.source_chat_id
            ):
                service.open_spec_source_chat(spec.id)
                return HandledClick()

            if (
                'context_box' in widgets
                and widgets['context_box'].collidepoint(position)
                and not spec.archived
            ):
                service.set_spec_focus_area('detail')
                return ActivateField('spec_edit_context', spec.context)

            if (
                'regenerate_zero_state' in widgets
                and widgets['regenerate_zero_state'].collidepoint(position)
                and spec.can_revise
            ):
                with contextlib.suppress(DandyUsageError):
                    service.regenerate_spec_zero_state(spec.id)
                return HandledClick()

            if (
                'validate_criteria' in widgets
                and widgets['validate_criteria'].collidepoint(position)
                and spec.can_validate_criteria
            ):
                service.validate_spec_criteria(spec.id)
                return HandledClick()

            if (
                'suggest_criteria' in widgets
                and widgets['suggest_criteria'].collidepoint(position)
                and spec.can_suggest_criteria
            ):
                service.suggest_spec_criteria(spec.id)
                return HandledClick()

    if in_viewport:
        for criterion_index, _row_rect, remove_rect in widgets.get('criteria_rows', []):
            if remove_rect.collidepoint(position):
                service.set_spec_focus_area('detail')
                service.remove_criterion(criterion_index)
                return HandledClick()

    if 'detail_pane' in widgets and widgets['detail_pane'].collidepoint(position):
        service.set_spec_focus_area('detail')
    elif 'list_pane' in widgets and widgets['list_pane'].collidepoint(position):
        service.set_spec_focus_area('list')

    return HandledClick()
