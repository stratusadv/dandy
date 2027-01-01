import contextlib

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import DandyUsageError
from dandy_ide.domain.keymap import (
    DISCOVER_SCOPE,
    EXPLORE_IMAGE_SCOPE,
    EXPLORE_SCOPE,
    GIT_SCOPE,
    SPEC_SCOPE,
    KeyChord,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    BeginExploreEdit,
    ClearField,
    HandledClick,
    RemakeSpec,
    RoutingOutcome,
    ScrollActiveView,
    StartCreateSpec,
)
from dandy_ide.presentation.input_routing.text_entry import delete_previous_word_at_cursor


def handle_explore_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    animated = service.settings.animations
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)

    explore_command = service.keymap.command_for(chord, EXPLORE_SCOPE)

    if explore_command == 'explore_toggle_focus':
        if not is_repeat:
            explorer.focus_area = 'viewer' if explorer.focus_area == 'tree' else 'tree'
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_filter':
        if is_repeat:
            return HandledClick()
        explorer.focus_area = 'tree'
        return ActivateField('explore_search', explorer.active_search_query)
    if explore_command == 'explore_files_mode':
        if not is_repeat:
            if explorer.mode != 'files':
                service.explorer_set_mode('files')
            explorer.focus_area = 'tree'
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'git_history':
        if not is_repeat:
            service.explorer_toggle_history()
        return HandledClick()
    if explore_command == 'explore_refresh':
        if not is_repeat:
            service.explorer_refresh(notify=True)
        return HandledClick()
    if explore_command == 'explore_page_up':
        return ScrollActiveView('explore_viewer', page_delta=-1.0)
    if explore_command == 'explore_page_down':
        return ScrollActiveView('explore_viewer', page_delta=1.0)
    if explore_command == 'explore_scroll_top':
        if not is_repeat:
            service.emit(FeedbackEvent.NAVIGATE)
            return ScrollActiveView('explore_viewer', edge='top')
        return HandledClick()
    if explore_command == 'explore_scroll_bottom':
        if not is_repeat:
            service.emit(FeedbackEvent.NAVIGATE)
            return ScrollActiveView('explore_viewer', edge='bottom')
        return HandledClick()

    if explorer.focus_area == 'viewer':
        viewer_outcome = _handle_explore_viewer_keys(
            event,
            chord,
            explore_command,
            service,
            animated=animated,
            shift=shift,
            is_repeat=is_repeat,
        )
        if viewer_outcome is not None:
            return viewer_outcome
        return None

    tree_outcome = _handle_explore_tree_keys(
        event, chord, explore_command, service, is_repeat=is_repeat
    )
    if tree_outcome is not None:
        return tree_outcome

    if event.key == pygame.K_BACKSPACE and not alt and explorer.active_search_query:
        query = explorer.active_search_query
        if ctrl:
            new_query, _ = delete_previous_word_at_cursor(query, len(query))
        else:
            new_query = query[:-1]
        service.explorer.set_search(new_query)
        return ActivateField('explore_search', new_query)

    return None


def _handle_explore_git_viewer_command(
    git_command: str | None, service: IdeService, *, is_repeat: bool
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    if git_command is None:
        return None
    if explorer.is_history_mode:
        if git_command == 'git_toggle_side_by_side':
            if not is_repeat:
                service.explorer_toggle_diff_side_by_side()
            return HandledClick()
        if git_command == 'git_next_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(1)
            return HandledClick()
        if git_command == 'git_prev_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(-1)
            return HandledClick()
        return None
    if not explorer.is_changes_mode:
        return None
    if git_command == 'git_toggle_view':
        if not is_repeat:
            service.explorer_toggle_change_view()
        return HandledClick()
    if git_command == 'git_toggle_side_by_side':
        if not is_repeat:
            service.explorer_toggle_diff_side_by_side()
        return HandledClick()
    if git_command == 'git_ai_commit_message':
        if not is_repeat:
            service.git_draft_commit_message()
        return HandledClick()
    if git_command == 'git_open_in_files':
        if not is_repeat:
            service.explorer_open_selected_change_in_files()
        return HandledClick()
    if git_command == 'git_commit':
        if not is_repeat:
            return ActivateField('git_commit_message', explorer.git_changes.commit_message)
        return HandledClick()
    if git_command == 'git_stage_all':
        if not is_repeat:
            service.git_stage_all()
        return HandledClick()
    if git_command == 'git_unstage_all':
        if not is_repeat:
            service.git_unstage_all()
        return HandledClick()
    if git_command == 'git_toggle_stage':
        if not is_repeat:
            if explorer.is_showing_diff:
                if explorer.git_changes.has_stageable_line_selection():
                    service.git_toggle_stage_selected_lines()
                else:
                    service.git_toggle_stage_current_hunk()
            else:
                service.git_toggle_stage_selected()
        return HandledClick()
    if git_command == 'git_discard':
        if not is_repeat:
            if explorer.git_changes.pending_discard_hunk is not None or (
                explorer.git_changes.pending_discard_key is not None
            ):
                service.git_confirm_discard()
            elif explorer.is_showing_diff:
                service.git_arm_discard_current_hunk()
            else:
                service.git_arm_discard_selected()
        return HandledClick()
    if explorer.is_showing_diff and git_command == 'git_next_hunk':
        if not is_repeat:
            service.explorer_jump_hunk(1)
        return HandledClick()
    if explorer.is_showing_diff and git_command == 'git_prev_hunk':
        if not is_repeat:
            service.explorer_jump_hunk(-1)
        return HandledClick()
    if git_command == 'git_stash':
        if not is_repeat:
            service.git_stash()
        return HandledClick()
    return None


def _handle_explore_image_viewer_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    explore_command: str | None,
    service: IdeService,
    *,
    shift: bool,
    is_repeat: bool,
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    image_command = service.keymap.command_for(chord, EXPLORE_IMAGE_SCOPE)
    if (
        image_command == 'explore_image_source'
        and explorer.image_preview is not None
        and explorer.image_preview.has_source
        and not explorer.is_showing_diff
    ):
        if not is_repeat:
            service.explorer_toggle_image_source()
        return HandledClick()
    if not explorer.is_previewing_image:
        return None
    if image_command == 'explore_image_zoom_in':
        service.explorer_zoom_image(1)
        return HandledClick()
    if image_command == 'explore_image_zoom_out':
        service.explorer_zoom_image(-1)
        return HandledClick()
    if image_command == 'explore_image_fit':
        if not is_repeat:
            service.explorer_reset_image_zoom(fit=True)
        return HandledClick()
    if image_command == 'explore_image_actual':
        if not is_repeat:
            service.explorer_reset_image_zoom(fit=False)
        return HandledClick()
    if image_command == 'explore_image_backdrop':
        if not is_repeat:
            service.explorer_cycle_image_backdrop()
        return HandledClick()
    pan_step = 120.0 if shift else 48.0
    if explore_command == 'explore_nav_up' or (
        shift
        and not (event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT))
        and event.key in (pygame.K_UP, pygame.K_k)
    ):
        service.explorer_pan_image(0.0, pan_step)
        return HandledClick()
    if explore_command == 'explore_nav_down' or (
        shift
        and not (event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT))
        and event.key in (pygame.K_DOWN, pygame.K_j)
    ):
        service.explorer_pan_image(0.0, -pan_step)
        return HandledClick()
    if explore_command in ('explore_nav_right', 'explore_scroll_right_fast'):
        service.explorer_pan_image(-pan_step, 0.0)
        return HandledClick()
    if explore_command in ('explore_nav_left', 'explore_scroll_left_fast'):
        preview = explorer.image_preview
        if not shift and preview is not None and preview.zoom_mode == 'fit':
            if not is_repeat:
                explorer.focus_area = 'tree'
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        service.explorer_pan_image(pan_step, 0.0)
        return HandledClick()
    return None


def _handle_explore_viewer_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    explore_command: str | None,
    service: IdeService,
    *,
    animated: bool,
    shift: bool,
    is_repeat: bool,
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    git_outcome = _handle_explore_git_viewer_command(
        service.keymap.command_for(chord, GIT_SCOPE), service, is_repeat=is_repeat
    )
    if git_outcome is not None:
        return git_outcome

    image_outcome = _handle_explore_image_viewer_keys(
        event, chord, explore_command, service, shift=shift, is_repeat=is_repeat
    )
    if image_outcome is not None or explorer.is_previewing_image:
        return image_outcome

    if explorer.is_markdown_file and explore_command == 'explore_markdown_mode':
        if not is_repeat:
            service.explorer_toggle_markdown_view_mode()
        return HandledClick()
    if explorer.is_reading_markdown and explore_command == 'explore_markdown_outline':
        if not is_repeat:
            service.explorer_toggle_markdown_outline()
        return HandledClick()
    if explorer.is_reading_markdown and explore_command == 'explore_save_file':
        if not is_repeat and explorer.is_dirty:
            service.explorer_save_file()
        return HandledClick()
    if explorer.is_reading_markdown and explore_command == 'explore_open':
        if not is_repeat:
            return BeginExploreEdit()
        return HandledClick()
    if not explorer.is_changes_mode and not explorer.is_history_mode:
        if explore_command == 'git_toggle_blame':
            if not is_repeat:
                service.explorer_toggle_blame()
            return HandledClick()
        if explore_command == 'git_next_gutter_hunk':
            if not is_repeat:
                service.explorer_jump_gutter_hunk(1)
            return HandledClick()
        if explore_command == 'git_prev_gutter_hunk':
            if not is_repeat:
                service.explorer_jump_gutter_hunk(-1)
            return HandledClick()
    if explore_command == 'explore_edit':
        if not is_repeat:
            return BeginExploreEdit()
        return HandledClick()
    if explore_command == 'explore_nav_up':
        return ScrollActiveView('explore_viewer', delta_steps=-1.0)
    if explore_command == 'explore_nav_down':
        return ScrollActiveView('explore_viewer', delta_steps=1.0)
    if explore_command == 'explore_scroll_right_fast':
        service.explorer.scroll_horizontal(16.0, animated=animated)
        return HandledClick()
    if explore_command == 'explore_nav_right':
        service.explorer.scroll_horizontal(8.0, animated=animated)
        return HandledClick()
    if explore_command == 'explore_scroll_left_fast':
        service.explorer.scroll_horizontal(-16.0, animated=animated)
        return HandledClick()
    if explore_command == 'explore_nav_left':
        if (
            explorer.active_horizontal_scroll_offset > 0.0
            or explorer.active_target_horizontal_scroll_offset > 0.0
        ):
            service.explorer.scroll_horizontal(-8.0, animated=animated)
            return HandledClick()
        if not is_repeat:
            explorer.focus_area = 'tree'
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_scroll_left_edge':
        if not is_repeat:
            service.explorer.jump_horizontal(0, animated=animated)
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    return None


def _handle_explore_tree_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    explore_command: str | None,
    service: IdeService,
    *,
    is_repeat: bool,
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    if explore_command == 'explore_edit':
        if not is_repeat and (explorer.is_changes_mode or bool(event.mod & pygame.KMOD_CTRL)):
            return BeginExploreEdit()
        if not explorer.is_changes_mode and not explorer.is_history_mode:
            if not is_repeat:
                return BeginExploreEdit()
            return HandledClick()

    git_command = service.keymap.command_for(chord, GIT_SCOPE)
    if explorer.is_history_mode:
        if explore_command == 'explore_nav_up':
            service.explorer_move_commit(-1)
            return HandledClick()
        if explore_command == 'explore_nav_down':
            service.explorer_move_commit(1)
            return HandledClick()
        if explore_command in ('explore_nav_right', 'explore_open'):
            if not is_repeat:
                explorer.focus_area = 'viewer'
                service.emit(FeedbackEvent.SELECT)
            return HandledClick()
        if git_command == 'git_toggle_side_by_side':
            if not is_repeat:
                service.explorer_toggle_diff_side_by_side()
            return HandledClick()
        if git_command == 'git_next_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(1)
            return HandledClick()
        if git_command == 'git_prev_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(-1)
            return HandledClick()
        return None

    if explorer.is_changes_mode:
        if explore_command == 'explore_nav_up':
            service.explorer_move_change(-1)
            return HandledClick()
        if explore_command == 'explore_nav_down':
            service.explorer_move_change(1)
            return HandledClick()
        if explore_command in ('explore_nav_right', 'explore_open'):
            if is_repeat:
                return HandledClick()
            kind = service.explorer_activate_selected()
            if kind == 'change':
                explorer.focus_area = 'viewer'
                service.emit(FeedbackEvent.SELECT)
            return HandledClick()
        if git_command == 'git_stage_all':
            if not is_repeat:
                service.git_stage_all()
            return HandledClick()
        if git_command == 'git_unstage_all':
            if not is_repeat:
                service.git_unstage_all()
            return HandledClick()
        if git_command == 'git_toggle_stage':
            if not is_repeat:
                service.git_toggle_stage_selected()
            return HandledClick()
        if git_command == 'git_discard':
            if not is_repeat:
                selected = explorer.git_changes.selected_item()
                if (
                    selected is not None
                    and explorer.git_changes.pending_discard_key == selected.key
                ):
                    service.git_confirm_discard()
                else:
                    service.git_arm_discard_selected()
            return HandledClick()
        if git_command == 'git_commit':
            if not is_repeat:
                return ActivateField('git_commit_message', explorer.git_changes.commit_message)
            return HandledClick()
        if git_command == 'git_ai_commit_message':
            if not is_repeat:
                service.git_draft_commit_message()
            return HandledClick()
        if git_command == 'git_stash':
            if not is_repeat:
                service.git_stash()
            return HandledClick()
        if git_command == 'git_toggle_view':
            if not is_repeat:
                service.explorer_toggle_change_view()
            return HandledClick()
        if git_command == 'git_toggle_side_by_side':
            if not is_repeat:
                service.explorer_toggle_diff_side_by_side()
            return HandledClick()
        if git_command == 'git_next_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(1)
            return HandledClick()
        if git_command == 'git_prev_hunk':
            if not is_repeat:
                service.explorer_jump_hunk(-1)
            return HandledClick()
        return None

    if explore_command == 'explore_nav_up':
        service.explorer.move_selection(-1)
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_nav_down':
        service.explorer.move_selection(1)
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_nav_right':
        if is_repeat:
            return HandledClick()
        kind = service.explorer_expand_selected()
        if kind == 'file':
            explorer.focus_area = 'viewer'
        if kind:
            service.emit(FeedbackEvent.SELECT if kind == 'file' else FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_nav_left':
        if is_repeat:
            return HandledClick()
        if service.explorer.collapse_or_parent():
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if explore_command == 'explore_new_file':
        if not is_repeat and service.explorer_start_create_entry():
            return ActivateField('explore_new_file', '')
        return HandledClick()
    if explore_command == 'explore_rename':
        if not is_repeat:
            ok, initial_name = service.explorer_start_rename_entry()
            if ok:
                return ActivateField('explore_rename', initial_name)
        return HandledClick()
    if explore_command == 'explore_delete':
        if not is_repeat:
            selected = explorer.selected_node()
            if selected is not None and explorer.pending_delete_path == selected.path:
                service.explorer_confirm_delete_entry()
            else:
                service.explorer_arm_delete_entry()
        return HandledClick()
    if explore_command == 'explore_open':
        if is_repeat:
            return HandledClick()
        if explorer.pending_delete_path is not None:
            service.explorer_confirm_delete_entry()
            return HandledClick()
        kind = service.explorer_activate_selected()
        if kind == 'file':
            explorer.focus_area = 'viewer'
        if kind:
            service.emit(FeedbackEvent.SELECT if kind == 'file' else FeedbackEvent.NAVIGATE)
        return HandledClick()
    return None


def handle_spec_keys(
    _event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, SPEC_SCOPE)
    if command is None:
        return None
    detail_focused = service.workspace.spec_focus_area == 'detail'
    if detail_focused:
        if command == 'spec_nav_up':
            return ScrollActiveView('spec_detail', delta_steps=-1.0)
        if command == 'spec_nav_down':
            return ScrollActiveView('spec_detail', delta_steps=1.0)
        if command == 'spec_page_up':
            return ScrollActiveView('spec_detail', page_delta=-1.0)
        if command == 'spec_page_down':
            return ScrollActiveView('spec_detail', page_delta=1.0)
        if command == 'spec_scroll_top':
            return ScrollActiveView('spec_detail', edge='top')
        if command == 'spec_scroll_bottom':
            return ScrollActiveView('spec_detail', edge='bottom')
    else:
        if command == 'spec_nav_up':
            service.step_spec(-1)
            return ClearField(cancel_create='spec')
        if command == 'spec_nav_down':
            service.step_spec(1)
            return ClearField(cancel_create='spec')
    if is_repeat:
        return None
    if command == 'spec_toggle_focus':
        service.toggle_spec_focus_area()
        return HandledClick()
    if command == 'spec_focus_detail' and not detail_focused:
        service.set_spec_focus_area('detail')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'spec_focus_list' and detail_focused:
        service.set_spec_focus_area('list')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'spec_filter':
        service.set_spec_focus_area('list')
        return ActivateField('spec_search', service.planning.library.search_query)
    if command == 'spec_new':
        return StartCreateSpec()
    spec = service.planning.library.selected_spec
    if spec is None:
        return None
    if command == 'spec_open_detail':
        if detail_focused and (spec.active_plans or spec.generating_plans):
            service.workspace.spec_plans_expanded = not service.workspace.spec_plans_expanded
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        service.set_spec_focus_area('detail')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'spec_approve':
        if spec.has_approval_countdown:
            service.cancel_spec_approval(spec.id)
        elif not spec.archived and spec.status.value in ('halted', 'errored'):
            service.resume_spec(spec.id)
        elif spec.can_approve:
            with contextlib.suppress(DandyUsageError):
                service.approve_spec(spec.id)
        return HandledClick()
    if command == 'spec_halt':
        if spec.has_approval_countdown:
            service.cancel_spec_approval(spec.id)
        else:
            service.halt_agent()
        return HandledClick()
    if command == 'spec_steer':
        if not spec.archived and (spec.active_plans or spec.is_executing):
            service.workspace.spec_steering_open = True
            service.set_spec_focus_area('detail')
            return ActivateField('spec_steer', '')
        return HandledClick()
    if command == 'spec_inspect_deviations':
        service.inspect_deviation()
        return HandledClick()
    if command == 'spec_ack_deviation':
        service.acknowledge_next_deviation()
        return HandledClick()
    if command == 'spec_regenerate_zero_state':
        if spec.archived:
            service.show_notice('Restore spec before regenerating zero state')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('Cannot regenerate zero state once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        with contextlib.suppress(DandyUsageError):
            service.regenerate_spec_zero_state(spec.id)
        return HandledClick()
    if command == 'spec_rename':
        if spec.archived:
            service.show_notice('Restore spec before renaming')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('spec_edit_name', spec.name or spec.default_name)
    if command == 'spec_edit_end_state':
        if spec.archived:
            service.show_notice('Restore spec before editing end state')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('End state is locked once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('spec_edit_end_state', spec.end_state)
    if command == 'spec_remake':
        if spec.archived:
            service.show_notice('Restore spec before remaking')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('Cannot remake spec once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return RemakeSpec()
    if command == 'spec_add_criterion':
        if spec.can_revise and not spec.is_quick:
            return ActivateField('spec_criterion', '')
        return HandledClick()
    if command == 'spec_validate':
        service.validate_spec_criteria(spec.id)
        return HandledClick()
    if command == 'spec_cycle_status':
        service.cycle_spec_status()
        return HandledClick()
    if command == 'spec_ask_questions':
        if spec.archived:
            service.show_notice('Restore spec before asking clarifying questions')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('Cannot ask clarifying questions once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        with contextlib.suppress(DandyUsageError):
            service.ask_spec_questions(spec.id)
        return HandledClick()
    if command == 'spec_questions':
        if spec.questions and (spec.has_unanswered_questions or not spec.unacknowledged_deviations):
            service.inspect_spec_question(spec_id=spec.id)
        elif spec.all_deviations:
            service.inspect_deviation()
        elif spec.questions:
            service.inspect_spec_question(spec_id=spec.id)
        elif spec.can_revise:
            ask_key = service.chord_hint('spec_ask_questions')
            suffix = f' — press {ask_key} to ask' if ask_key else ''
            service.show_notice(f'No spec questions yet{suffix}')
        else:
            service.show_notice('No spec questions recorded')
        return HandledClick()
    if command == 'spec_generate_plans':
        if spec.archived:
            service.show_notice('Restore spec before generating plans')
            service.emit(FeedbackEvent.ERROR)
        elif spec.has_unanswered_questions:
            count = spec.unanswered_question_count
            q_key = service.chord_hint('spec_questions')
            key_suffix = f' ({q_key})' if q_key else ''
            service.show_notice(
                f'Answer {count} spec question{"s" if count != 1 else ""} first{key_suffix}'
            )
            service.emit(FeedbackEvent.ERROR)
        elif spec.asking_questions:
            service.show_notice('Checking answers for follow-up questions — wait a moment')
            service.emit(FeedbackEvent.ERROR)
        elif spec.is_valid and not spec.generating_plans:
            service.generate_plans_and_tasks(spec.id)
        else:
            service.show_notice('Spec needs end state, criteria, and zero state first')
            service.emit(FeedbackEvent.ERROR)
        return HandledClick()
    return None


def handle_discover_keys(
    _event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, DISCOVER_SCOPE)
    if command is None:
        return None
    chat_focused = service.discover.library.focus_area == 'chat'
    if chat_focused:
        if command == 'discover_nav_up':
            return ScrollActiveView('discover_chat', delta_steps=-1.0)
        if command == 'discover_nav_down':
            return ScrollActiveView('discover_chat', delta_steps=1.0)
        if command == 'discover_page_up':
            return ScrollActiveView('discover_chat', page_delta=-1.0)
        if command == 'discover_page_down':
            return ScrollActiveView('discover_chat', page_delta=1.0)
        if command == 'discover_scroll_top':
            return ScrollActiveView('discover_chat', edge='top')
        if command == 'discover_scroll_bottom':
            return ScrollActiveView('discover_chat', edge='bottom')
    else:
        if command == 'discover_nav_up':
            service.step_discover_chat(-1)
            return HandledClick()
        if command == 'discover_nav_down':
            service.step_discover_chat(1)
            return HandledClick()
    if is_repeat:
        return None
    if command == 'discover_toggle_focus':
        service.discover.toggle_focus_area()
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'discover_focus_chat' and not chat_focused:
        service.discover.set_focus_area('chat')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'discover_focus_sidebar' and chat_focused:
        service.discover.set_focus_area('sidebar')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'discover_filter':
        service.discover.set_focus_area('sidebar')
        return ActivateField('discover_search', service.discover.library.search_query)
    if command == 'discover_new_chat':
        service.create_discover_chat()
        return ActivateField('discover_input', '')
    if command == 'discover_compose':
        service.discover.set_focus_area('chat')
        return ActivateField('discover_input', '')
    if command == 'discover_open_block':
        service.open_latest_discover_block()
        return HandledClick()
    return None
