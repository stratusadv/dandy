import contextlib

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import DandyUsageError
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    BeginExploreEdit,
    ClearField,
    HandledClick,
    RemakeSpec,
    RoutingOutcome,
    ScrollActiveView,
    StartCreatePlan,
    StartCreateSpec,
)
from dandy_ide.presentation.input_routing.text_entry import delete_previous_word_at_cursor


def handle_explore_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    explorer = service.explorer.explorer
    animated = service.settings.animations
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)

    if event.key == pygame.K_TAB and not ctrl and not alt:
        if is_repeat:
            return HandledClick()
        explorer.focus_area = 'viewer' if explorer.focus_area == 'tree' else 'tree'
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_SLASH and not ctrl and not alt:
        if is_repeat:
            return HandledClick()
        explorer.focus_area = 'tree'
        return ActivateField('explore_search', explorer.active_search_query)
    if event.key == pygame.K_f and not ctrl and not alt and not shift:
        if not is_repeat:
            if explorer.mode != 'files':
                service.explorer_set_mode('files')
            explorer.focus_area = 'tree'
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_h and shift and not ctrl and not alt:
        if not is_repeat:
            service.explorer_toggle_history()
        return HandledClick()
    if ctrl and not alt and event.key == pygame.K_r:
        if is_repeat:
            return HandledClick()
        service.explorer_refresh(notify=True)
        return HandledClick()
    if (event.key == pygame.K_PAGEUP and not ctrl and not alt) or (
        ctrl and not alt and event.key == pygame.K_u
    ):
        return ScrollActiveView('explore_viewer', page_delta=-1.0)
    if (event.key == pygame.K_PAGEDOWN and not ctrl and not alt) or (
        ctrl and not alt and event.key == pygame.K_d
    ):
        return ScrollActiveView('explore_viewer', page_delta=1.0)
    if event.key == pygame.K_HOME and not ctrl and not alt:
        if is_repeat:
            return HandledClick()
        if shift:
            service.explorer.jump_horizontal(0, animated=animated)
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ScrollActiveView('explore_viewer', edge='top')
    if event.key == pygame.K_END and not ctrl and not alt:
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ScrollActiveView('explore_viewer', edge='bottom')

    if explorer.focus_area == 'viewer':
        if explorer.is_changes_mode and not ctrl and not alt:
            if event.key == pygame.K_v and not shift:
                if not is_repeat:
                    service.explorer_toggle_change_view()
                return HandledClick()
            if event.key == pygame.K_s and not shift:
                if not is_repeat:
                    service.explorer_toggle_diff_side_by_side()
                return HandledClick()
            if event.key == pygame.K_g and shift:
                if not is_repeat:
                    service.git_draft_commit_message()
                return HandledClick()
            if event.key == pygame.K_r:
                if not is_repeat:
                    service.explorer_refresh(notify=True)
                return HandledClick()
            if event.key == pygame.K_o:
                if not is_repeat:
                    service.explorer_open_selected_change_in_files()
                return HandledClick()
            if event.key == pygame.K_c:
                if not is_repeat:
                    return ActivateField('git_commit_message', explorer.git_changes.commit_message)
                return HandledClick()
            if event.key == pygame.K_s and shift:
                if not is_repeat:
                    service.git_stage_all()
                return HandledClick()
            if event.key == pygame.K_u and shift:
                if not is_repeat:
                    service.git_unstage_all()
                return HandledClick()
            if event.key == pygame.K_SPACE and not shift:
                if not is_repeat:
                    if explorer.is_showing_diff:
                        if explorer.git_changes.has_stageable_line_selection():
                            service.git_toggle_stage_selected_lines()
                        else:
                            service.git_toggle_stage_current_hunk()
                    else:
                        service.git_toggle_stage_selected()
                return HandledClick()
            if event.key == pygame.K_x and not shift:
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
            if explorer.is_showing_diff and event.key == pygame.K_n:
                if not is_repeat:
                    service.explorer_jump_hunk(-1 if shift else 1)
                return HandledClick()
        elif explorer.is_history_mode and not ctrl and not alt:
            if event.key == pygame.K_s and not shift:
                if not is_repeat:
                    service.explorer_toggle_diff_side_by_side()
                return HandledClick()
            if event.key == pygame.K_n:
                if not is_repeat:
                    service.explorer_jump_hunk(-1 if shift else 1)
                return HandledClick()
        if (
            explorer.image_preview is not None
            and explorer.image_preview.has_source
            and not explorer.is_showing_diff
            and event.key == pygame.K_v
            and not ctrl
            and not alt
            and not shift
        ):
            if not is_repeat:
                service.explorer_toggle_image_source()
            return HandledClick()
        if explorer.is_previewing_image:
            if not ctrl and not alt:
                if event.key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
                    service.explorer_zoom_image(1)
                    return HandledClick()
                if event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    service.explorer_zoom_image(-1)
                    return HandledClick()
                if event.key in (pygame.K_0, pygame.K_KP0):
                    if not is_repeat:
                        service.explorer_reset_image_zoom(fit=True)
                    return HandledClick()
                if event.key in (pygame.K_1, pygame.K_KP1):
                    if not is_repeat:
                        service.explorer_reset_image_zoom(fit=False)
                    return HandledClick()
                if event.key == pygame.K_b and shift:
                    if not is_repeat:
                        service.explorer_cycle_image_backdrop()
                    return HandledClick()
                pan_step = 120.0 if shift else 48.0
                if event.key in (pygame.K_UP, pygame.K_k):
                    service.explorer_pan_image(0.0, pan_step)
                    return HandledClick()
                if event.key in (pygame.K_DOWN, pygame.K_j):
                    service.explorer_pan_image(0.0, -pan_step)
                    return HandledClick()
                if event.key in (pygame.K_RIGHT, pygame.K_l):
                    service.explorer_pan_image(-pan_step, 0.0)
                    return HandledClick()
                if event.key in (pygame.K_LEFT, pygame.K_h):
                    preview = explorer.image_preview
                    if not shift and preview is not None and preview.zoom_mode == 'fit':
                        if not is_repeat:
                            explorer.focus_area = 'tree'
                            service.emit(FeedbackEvent.NAVIGATE)
                        return HandledClick()
                    service.explorer_pan_image(pan_step, 0.0)
                    return HandledClick()
            return None
        if (
            explorer.is_markdown_file
            and event.key == pygame.K_m
            and not ctrl
            and not alt
            and not shift
        ):
            if not is_repeat:
                service.explorer_toggle_markdown_view_mode()
            return HandledClick()
        if (
            explorer.is_reading_markdown
            and event.key == pygame.K_o
            and not ctrl
            and not alt
            and not shift
        ):
            if not is_repeat:
                service.explorer_toggle_markdown_outline()
            return HandledClick()
        if (
            explorer.is_reading_markdown
            and ctrl
            and not alt
            and not shift
            and event.key == pygame.K_s
        ):
            if not is_repeat and explorer.is_dirty:
                service.explorer_save_file()
            return HandledClick()
        if (
            explorer.is_reading_markdown
            and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
            and not ctrl
            and not alt
            and not shift
        ):
            if not is_repeat:
                return BeginExploreEdit()
            return HandledClick()
        if not explorer.is_changes_mode and not explorer.is_history_mode and not ctrl and not alt:
            if event.key == pygame.K_r and not shift:
                if not is_repeat:
                    service.explorer_refresh(notify=True)
                return HandledClick()
            if event.key == pygame.K_b and shift:
                if not is_repeat:
                    service.explorer_toggle_blame()
                return HandledClick()
            if event.key == pygame.K_RIGHTBRACKET and not shift:
                if not is_repeat:
                    service.explorer_jump_gutter_hunk(1)
                return HandledClick()
            if event.key == pygame.K_LEFTBRACKET and not shift:
                if not is_repeat:
                    service.explorer_jump_gutter_hunk(-1)
                return HandledClick()
        if (event.key == pygame.K_i and not ctrl and not alt and not shift) or (
            event.key == pygame.K_e and ctrl and not alt and not shift
        ):
            if not is_repeat:
                return BeginExploreEdit()
            return HandledClick()
        if event.key in (pygame.K_UP, pygame.K_k) and not ctrl and not alt:
            return ScrollActiveView('explore_viewer', delta_steps=-1.0)
        if event.key in (pygame.K_DOWN, pygame.K_j) and not ctrl and not alt:
            return ScrollActiveView('explore_viewer', delta_steps=1.0)
        if event.key in (pygame.K_RIGHT, pygame.K_l) and not ctrl and not alt:
            step = 16.0 if shift else 8.0
            service.explorer.scroll_horizontal(step, animated=animated)
            return HandledClick()
        if event.key in (pygame.K_LEFT, pygame.K_h) and not ctrl and not alt:
            if shift:
                service.explorer.scroll_horizontal(-16.0, animated=animated)
                return HandledClick()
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
        if event.key == pygame.K_0 and not ctrl and not alt:
            if not is_repeat:
                service.explorer.jump_horizontal(0, animated=animated)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        if event.key == pygame.K_g and not ctrl and not alt:
            if not is_repeat:
                service.emit(FeedbackEvent.NAVIGATE)
                return ScrollActiveView('explore_viewer', edge='bottom' if shift else 'top')
            return HandledClick()
        return None

    if ctrl and not alt and not shift and event.key == pygame.K_e:
        if not is_repeat:
            return BeginExploreEdit()
        return HandledClick()

    if not ctrl and not alt:
        if explorer.is_history_mode:
            if event.key in (pygame.K_UP, pygame.K_k):
                service.explorer_move_commit(-1)
                return HandledClick()
            if event.key in (pygame.K_DOWN, pygame.K_j):
                service.explorer_move_commit(1)
                return HandledClick()
            if event.key in (pygame.K_RIGHT, pygame.K_RETURN, pygame.K_KP_ENTER):
                if not is_repeat:
                    explorer.focus_area = 'viewer'
                    service.emit(FeedbackEvent.SELECT)
                return HandledClick()
            if event.key == pygame.K_n:
                if not is_repeat:
                    service.explorer_jump_hunk(-1 if shift else 1)
                return HandledClick()
        elif explorer.is_changes_mode:
            if event.key == pygame.K_i and not shift:
                if not is_repeat:
                    return BeginExploreEdit()
                return HandledClick()
            if event.key in (pygame.K_UP, pygame.K_k):
                service.explorer_move_change(-1)
                return HandledClick()
            if event.key in (pygame.K_DOWN, pygame.K_j):
                service.explorer_move_change(1)
                return HandledClick()
            if event.key in (pygame.K_RIGHT, pygame.K_RETURN, pygame.K_KP_ENTER):
                if is_repeat:
                    return HandledClick()
                kind = service.explorer_activate_selected()
                if kind == 'change':
                    explorer.focus_area = 'viewer'
                    service.emit(FeedbackEvent.SELECT)
                return HandledClick()
            if event.key == pygame.K_s and shift:
                if not is_repeat:
                    service.git_stage_all()
                return HandledClick()
            if event.key == pygame.K_u and shift:
                if not is_repeat:
                    service.git_unstage_all()
                return HandledClick()
            if event.key == pygame.K_SPACE and not shift:
                if not is_repeat:
                    service.git_toggle_stage_selected()
                return HandledClick()
            if event.key == pygame.K_x and not shift:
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
            if event.key == pygame.K_c and not shift:
                if not is_repeat:
                    return ActivateField('git_commit_message', explorer.git_changes.commit_message)
                return HandledClick()
            if event.key == pygame.K_g and shift:
                if not is_repeat:
                    service.git_draft_commit_message()
                return HandledClick()
            if event.key == pygame.K_z and not shift:
                if not is_repeat:
                    service.git_stash()
                return HandledClick()
            if event.key == pygame.K_v and not shift:
                if not is_repeat:
                    service.explorer_toggle_change_view()
                return HandledClick()
            if event.key == pygame.K_r and not shift:
                if not is_repeat:
                    service.explorer_refresh(notify=True)
                return HandledClick()
            if event.key == pygame.K_n:
                if not is_repeat:
                    service.explorer_jump_hunk(-1 if shift else 1)
                return HandledClick()
        else:
            if event.key == pygame.K_UP:
                service.explorer.move_selection(-1)
                service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()
            if event.key == pygame.K_DOWN:
                service.explorer.move_selection(1)
                service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()
            if event.key == pygame.K_RIGHT:
                if is_repeat:
                    return HandledClick()
                kind = service.explorer_expand_selected()
                if kind == 'file':
                    explorer.focus_area = 'viewer'
                if kind:
                    service.emit(FeedbackEvent.SELECT if kind == 'file' else FeedbackEvent.NAVIGATE)
                return HandledClick()
            if event.key == pygame.K_LEFT:
                if is_repeat:
                    return HandledClick()
                if service.explorer.collapse_or_parent():
                    service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()
            if event.key == pygame.K_r and not shift and not ctrl and not alt:
                if not is_repeat:
                    service.explorer_refresh(notify=True)
                return HandledClick()
            if event.key == pygame.K_n and not shift and not ctrl and not alt:
                if not is_repeat and service.explorer_start_create_entry():
                    return ActivateField('explore_new_file', '')
                return HandledClick()
            if event.key == pygame.K_F2 and not shift and not ctrl and not alt:
                if not is_repeat:
                    ok, initial_name = service.explorer_start_rename_entry()
                    if ok:
                        return ActivateField('explore_rename', initial_name)
                return HandledClick()
            if event.key in (pygame.K_x, pygame.K_DELETE) and not shift and not ctrl and not alt:
                if not is_repeat:
                    selected = explorer.selected_node()
                    if selected is not None and explorer.pending_delete_path == selected.path:
                        service.explorer_confirm_delete_entry()
                    else:
                        service.explorer_arm_delete_entry()
                return HandledClick()
            if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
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

    if event.key == pygame.K_BACKSPACE and not alt and explorer.active_search_query:
        query = explorer.active_search_query
        if ctrl:
            new_query, _ = delete_previous_word_at_cursor(query, len(query))
        else:
            new_query = query[:-1]
        service.explorer.set_search(new_query)
        return ActivateField('explore_search', new_query)

    return None


def handle_spec_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    detail_focused = service.workspace.spec_focus_area == 'detail'
    if detail_focused:
        if event.key in (pygame.K_UP, pygame.K_k):
            return ScrollActiveView('spec_detail', delta_steps=-1.0)
        if event.key in (pygame.K_DOWN, pygame.K_j):
            return ScrollActiveView('spec_detail', delta_steps=1.0)
        if event.key == pygame.K_PAGEUP:
            return ScrollActiveView('spec_detail', page_delta=-1.0)
        if event.key == pygame.K_PAGEDOWN:
            return ScrollActiveView('spec_detail', page_delta=1.0)
        if event.key == pygame.K_HOME:
            return ScrollActiveView('spec_detail', edge='top')
        if event.key == pygame.K_END:
            return ScrollActiveView('spec_detail', edge='bottom')
    else:
        if event.key in (pygame.K_UP, pygame.K_k):
            service.step_spec(-1)
            return ClearField(cancel_create='spec')
        if event.key in (pygame.K_DOWN, pygame.K_j):
            service.step_spec(1)
            return ClearField(cancel_create='spec')
    if is_repeat:
        return None
    if event.key == pygame.K_TAB:
        service.toggle_spec_focus_area()
        return HandledClick()
    if event.key == pygame.K_RIGHT and service.workspace.spec_focus_area == 'list':
        service.set_spec_focus_area('detail')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_LEFT and service.workspace.spec_focus_area == 'detail':
        service.set_spec_focus_area('list')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_SLASH:
        service.set_spec_focus_area('list')
        return ActivateField('spec_search', service.planning.library.search_query)
    if event.key == pygame.K_n:
        return StartCreateSpec()
    if event.key == pygame.K_h:
        service.toggle_show_archived('spec')
        return HandledClick()
    spec = service.planning.library.selected_spec
    if spec is None:
        return None
    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
        if service.workspace.spec_focus_area == 'detail' and spec.active_plans:
            service.select_panel('plan')
            return HandledClick()
        service.set_spec_focus_area('detail')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_a and shift:
        with contextlib.suppress(DandyUsageError):
            service.set_spec_archived(not spec.archived, spec.id)
        return ClearField(cancel_create='spec')
    if event.key == pygame.K_r:
        if shift:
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
        if spec.archived:
            service.show_notice('Restore spec before renaming')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('spec_edit_name', spec.name or spec.default_name)
    if event.key == pygame.K_u:
        if spec.archived:
            service.show_notice('Restore spec before editing end state')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('End state is locked once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('spec_edit_end_state', spec.end_state)
    if event.key == pygame.K_x and shift:
        if spec.archived:
            service.show_notice('Restore spec before remaking')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        if not spec.can_revise:
            service.show_notice('Cannot remake spec once plans exist')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return RemakeSpec()
    if event.key == pygame.K_c:
        return ActivateField('spec_criterion', '')
    if event.key == pygame.K_v and not shift:
        service.validate_spec_criteria(spec.id)
        return HandledClick()
    if event.key == pygame.K_m:
        service.cycle_spec_status()
        return HandledClick()
    if event.key == pygame.K_q:
        if shift:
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
        if spec.questions:
            service.inspect_spec_question(spec_id=spec.id)
        elif spec.can_revise:
            service.show_notice('No spec questions yet — press Shift+Q to ask')
        else:
            service.show_notice('No spec questions recorded')
        return HandledClick()
    if event.key == pygame.K_g and shift:
        if spec.archived:
            service.show_notice('Restore spec before generating plans')
            service.emit(FeedbackEvent.ERROR)
        elif spec.has_unanswered_questions:
            count = spec.unanswered_question_count
            service.show_notice(
                f'Answer {count} spec question{"s" if count != 1 else ""} first (q)'
            )
            service.emit(FeedbackEvent.ERROR)
        elif spec.asking_questions:
            service.show_notice('Checking answers for follow-up questions — wait a moment')
            service.emit(FeedbackEvent.ERROR)
        elif spec.is_valid and not spec.generating_plans:
            with contextlib.suppress(DandyUsageError):
                service.generate_plans_and_tasks(spec.id)
        else:
            service.show_notice('Spec needs criteria and completed zero state first')
            service.emit(FeedbackEvent.ERROR)
        return HandledClick()
    return None


def handle_discover_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    chat_focused = service.discover.library.focus_area == 'chat'
    if chat_focused:
        if event.key in (pygame.K_UP, pygame.K_k):
            return ScrollActiveView('discover_chat', delta_steps=-1.0)
        if event.key in (pygame.K_DOWN, pygame.K_j):
            return ScrollActiveView('discover_chat', delta_steps=1.0)
        if event.key == pygame.K_PAGEUP:
            return ScrollActiveView('discover_chat', page_delta=-1.0)
        if event.key == pygame.K_PAGEDOWN:
            return ScrollActiveView('discover_chat', page_delta=1.0)
        if event.key == pygame.K_HOME:
            return ScrollActiveView('discover_chat', edge='top')
        if event.key == pygame.K_END:
            return ScrollActiveView('discover_chat', edge='bottom')
    else:
        if event.key in (pygame.K_UP, pygame.K_k):
            service.step_discover_chat(-1)
            return HandledClick()
        if event.key in (pygame.K_DOWN, pygame.K_j):
            service.step_discover_chat(1)
            return HandledClick()
    if is_repeat:
        return None
    if event.key == pygame.K_TAB:
        service.discover.toggle_focus_area()
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_RIGHT and not chat_focused:
        service.discover.set_focus_area('chat')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_LEFT and chat_focused:
        service.discover.set_focus_area('sidebar')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_SLASH:
        service.discover.set_focus_area('sidebar')
        return ActivateField('discover_search', service.discover.library.search_query)
    if event.key == pygame.K_n:
        service.create_discover_chat()
        return ActivateField('discover_input', '')
    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_i):
        service.discover.set_focus_area('chat')
        return ActivateField('discover_input', '')
    if event.key == pygame.K_h:
        service.toggle_show_archived('discover')
        return HandledClick()
    if event.key == pygame.K_o and not shift:
        service.open_latest_discover_block()
        return HandledClick()
    if event.key == pygame.K_a and shift:
        service.toggle_archive_selected()
        return HandledClick()
    return None


def handle_plan_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    meta = bool(event.mod & (pygame.KMOD_META | getattr(pygame, 'KMOD_GUI', 0)))
    if alt and not ctrl and not shift and not meta:
        if event.key == pygame.K_UP:
            service.step_spec(-1)
            return ClearField(cancel_create='plan')
        if event.key == pygame.K_DOWN:
            service.step_spec(1)
            return ClearField(cancel_create='plan')
    if ctrl or alt:
        return None
    spec = service.planning.library.selected_spec
    if spec is None or not spec.is_valid:
        return None
    tasks_focused = service.workspace.plan_focus_area == 'tasks'
    if event.key in (pygame.K_UP, pygame.K_k):
        if tasks_focused:
            service.step_task(-1)
        else:
            service.step_plan(-1)
        return ClearField(cancel_create='plan')
    if event.key in (pygame.K_DOWN, pygame.K_j):
        if tasks_focused:
            service.step_task(1)
        else:
            service.step_plan(1)
        return ClearField(cancel_create='plan')
    if tasks_focused:
        if event.key == pygame.K_PAGEUP:
            return ScrollActiveView('plan_detail', page_delta=-1.0)
        if event.key == pygame.K_PAGEDOWN:
            return ScrollActiveView('plan_detail', page_delta=1.0)
        if event.key == pygame.K_HOME:
            return ScrollActiveView('plan_detail', edge='top')
        if event.key == pygame.K_END:
            return ScrollActiveView('plan_detail', edge='bottom')
    if is_repeat:
        return None
    if event.key == pygame.K_TAB:
        service.toggle_plan_focus_area()
        return HandledClick()
    if event.key == pygame.K_RIGHT and not tasks_focused:
        service.set_plan_focus_area('tasks')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_LEFT and tasks_focused:
        service.set_plan_focus_area('plans')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if event.key == pygame.K_SLASH:
        service.set_plan_focus_area('plans')
        return ActivateField('plan_search', spec.plan_search_query)
    if event.key == pygame.K_n:
        return StartCreatePlan()
    if event.key == pygame.K_h:
        service.toggle_show_archived('task' if tasks_focused else 'plan')
        return HandledClick()
    plan = spec.selected_plan
    if plan is None:
        return None
    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
        if not tasks_focused:
            service.set_plan_focus_area('tasks')
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        task = plan.selected_task
        if task is not None:
            if task.deviations:
                service.inspect_deviation()
                return HandledClick()
            if not task.archived:
                return ActivateField('plan_edit_task', task.instructions)
        return HandledClick()
    if event.key == pygame.K_SPACE:
        if plan.status.value == 'approved' and plan.approval_countdown > 0.0:
            service.cancel_plan_approval(plan.id)
        elif not plan.archived and plan.status.value in ('halted', 'errored'):
            service.resume_agent(plan.id)
        elif not plan.archived and plan.status.value not in ('in_progress', 'complete'):
            with contextlib.suppress(DandyUsageError):
                service.approve_plan(plan.id)
        return HandledClick()
    if event.key == pygame.K_x:
        if plan.status.value == 'approved' and plan.approval_countdown > 0.0:
            service.cancel_plan_approval(plan.id)
        else:
            service.halt_agent()
        return HandledClick()
    if event.key == pygame.K_t:
        service.set_plan_focus_area('tasks')
        return ActivateField('plan_task_input', '')
    if event.key == pygame.K_i:
        service.workspace.plan_steering_open = True
        return ActivateField('plan_steer', '')
    if event.key == pygame.K_g and shift:
        if plan.archived:
            service.show_notice('Restore plan before generating tasks')
            service.emit(FeedbackEvent.ERROR)
        elif plan.is_valid and not plan.generating_tasks:
            service.generate_plan_tasks(plan.id)
        else:
            service.show_notice('Plan needs Name and Planned State before generating tasks')
            service.emit(FeedbackEvent.ERROR)
        return HandledClick()
    if event.key == pygame.K_q:
        service.inspect_deviation()
        return HandledClick()
    if event.key == pygame.K_y:
        service.acknowledge_next_deviation()
        return HandledClick()
    if event.key == pygame.K_a and shift:
        if tasks_focused:
            task = plan.selected_task
            if task is not None:
                with contextlib.suppress(DandyUsageError):
                    service.set_task_archived(not task.archived, task.id)
            return ClearField(cancel_create='plan')
        with contextlib.suppress(DandyUsageError):
            service.set_plan_archived(not plan.archived, plan.id)
        return ClearField(cancel_create='plan')
    if event.key == pygame.K_r and not tasks_focused:
        if plan.archived:
            service.show_notice('Restore plan before renaming')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('plan_edit_name', plan.name)
    if event.key == pygame.K_u:
        if tasks_focused:
            task = plan.selected_task
            if task is not None and not task.archived:
                return ActivateField('plan_edit_task', task.instructions)
            return HandledClick()
        if plan.archived:
            service.show_notice('Restore plan before editing planned state')
            service.emit(FeedbackEvent.ERROR)
            return HandledClick()
        return ActivateField('plan_edit_state', plan.planned_state)
    if event.key == pygame.K_m:
        if tasks_focused:
            service.cycle_task_status()
        else:
            service.cycle_plan_status()
        return HandledClick()
    return None
