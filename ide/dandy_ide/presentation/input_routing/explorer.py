from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.explorer import CHANGE_SCOPE_STAGED, EXPLORE_MODE_CHANGES, EXPLORE_MODE_FILES
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.explore_image import compute_image_fit_scale
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CommitField,
    HandledClick,
    RoutingOutcome,
    StartHorizontalScrollDrag,
    StartImagePanDrag,
    StartSplitterDrag,
    StartTextSelectionDrag,
)


def handle_click(
    position: tuple[int, int], widgets: PanelWidgets, service: IdeService
) -> RoutingOutcome:
    if widgets['view_state'] != PanelViewState.FULL:
        for identifier, row_rect in widgets.get('compact_recent_rows', ()):
            if row_rect.collidepoint(position):
                if service.explorer.explorer.is_changes_mode:
                    service.explorer_open_recent_change(identifier)
                else:
                    service.explorer_open_recent_file(identifier)
                return HandledClick()
        changes_footer = widgets.get('compact_changes_footer')
        if changes_footer is not None and changes_footer.collidepoint(position):
            next_mode = (
                EXPLORE_MODE_FILES
                if service.explorer.explorer.is_changes_mode
                else EXPLORE_MODE_CHANGES
            )
            service.explorer_set_mode(next_mode)
            return HandledClick()
        service.select_panel('explore')
        return HandledClick()

    if widgets['splitter'].collidepoint(position):
        return StartSplitterDrag()

    explorer_state = service.explorer.explorer

    if 'mode_files' in widgets and widgets['mode_files'].collidepoint(position):
        service.explorer_set_mode(EXPLORE_MODE_FILES)
        explorer_state.focus_area = 'tree'
        return HandledClick()

    if 'mode_changes' in widgets and widgets['mode_changes'].collidepoint(position):
        service.explorer_set_mode(EXPLORE_MODE_CHANGES)
        explorer_state.focus_area = 'tree'
        return HandledClick()

    if widgets['search'].collidepoint(position):
        explorer_state.focus_area = 'tree'
        return ActivateField('explore_search', explorer_state.active_search_query)

    if explorer_state.is_history_mode:
        for sha, row_rect in widgets.get('commit_rows', ()):
            if row_rect.collidepoint(position):
                explorer_state.focus_area = 'tree'
                service.explorer_select_commit(sha)
                return HandledClick()
    elif explorer_state.is_changes_mode:
        discard_confirm = widgets.get('discard_confirm')
        if discard_confirm is not None and discard_confirm.collidepoint(position):
            service.git_confirm_discard()
            return HandledClick()
        discard_cancel = widgets.get('discard_cancel')
        if discard_cancel is not None and discard_cancel.collidepoint(position):
            service.git_cancel_discard()
            return HandledClick()
        commit_input = widgets.get('commit_input')
        if commit_input is not None and commit_input.collidepoint(position):
            explorer_state.focus_area = 'tree'
            return ActivateField('git_commit_message', explorer_state.git_changes.commit_message)
        commit_ai_btn = widgets.get('commit_ai_btn')
        if commit_ai_btn is not None and commit_ai_btn.collidepoint(position):
            service.git_draft_commit_message()
            return HandledClick()
        commit_submit_btn = widgets.get('commit_submit_btn')
        if commit_submit_btn is not None and commit_submit_btn.collidepoint(position):
            service.git_commit()
            return ClearField()
        commit_undo_btn = widgets.get('commit_undo_btn')
        if commit_undo_btn is not None and commit_undo_btn.collidepoint(position):
            service.git_undo_last_commit()
            return HandledClick()
        for scope, action_rect in widgets.get('section_actions', ()):
            if action_rect.collidepoint(position):
                if scope == CHANGE_SCOPE_STAGED:
                    service.git_unstage_all()
                else:
                    service.git_stage_all()
                return HandledClick()
        for row_kind, identifier, row_rect in widgets.get('change_rows', ()):
            if row_kind == 'item' and row_rect.collidepoint(position):
                explorer_state.focus_area = 'tree'
                service.explorer_select_change(identifier)
                return HandledClick()
    else:
        for path, is_dir, row_rect in widgets['tree_rows']:
            if row_rect.collidepoint(position):
                explorer_state.focus_area = 'tree'
                if is_dir:
                    service.explorer.toggle_dir(path)
                else:
                    service.explorer_open_file(path)
                return HandledClick()

    toggle_rect = widgets.get('diff_view_toggle')
    if toggle_rect is not None and toggle_rect.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_toggle_change_view()
        return HandledClick()

    prev_hunk = widgets.get('prev_hunk')
    if prev_hunk is not None and prev_hunk.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_jump_hunk(-1)
        return HandledClick()

    next_hunk = widgets.get('next_hunk')
    if next_hunk is not None and next_hunk.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_jump_hunk(1)
        return HandledClick()

    stage_hunk = widgets.get('stage_hunk')
    if stage_hunk is not None and stage_hunk.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.git_toggle_stage_current_hunk()
        return HandledClick()

    discard_hunk = widgets.get('discard_hunk')
    if discard_hunk is not None and discard_hunk.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.git_arm_discard_current_hunk()
        return HandledClick()

    selected_change = explorer_state.git_changes.selected_item()
    conflict_ours = widgets.get('conflict_ours')
    if (
        conflict_ours is not None
        and selected_change is not None
        and conflict_ours.collidepoint(position)
    ):
        service.git_resolve_conflict(selected_change.path, 'ours')
        return HandledClick()

    conflict_theirs = widgets.get('conflict_theirs')
    if (
        conflict_theirs is not None
        and selected_change is not None
        and conflict_theirs.collidepoint(position)
    ):
        service.git_resolve_conflict(selected_change.path, 'theirs')
        return HandledClick()

    conflict_resolved = widgets.get('conflict_resolved')
    if (
        conflict_resolved is not None
        and selected_change is not None
        and conflict_resolved.collidepoint(position)
    ):
        service.git_resolve_conflict(selected_change.path, 'mark_resolved')
        return HandledClick()

    image_preview = explorer_state.image_preview
    if image_preview is not None and not explorer_state.is_showing_diff:
        canvas_rect = widgets.get('image_canvas') or widgets['viewer_body']
        reference_scale = compute_image_fit_scale(
            image_preview, canvas_rect, service.settings.ui_scale
        )
        zoom_in_rect = widgets.get('image_zoom_in')
        if zoom_in_rect is not None and zoom_in_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.explorer_zoom_image(1, reference_scale=reference_scale)
            return HandledClick()

        zoom_out_rect = widgets.get('image_zoom_out')
        if zoom_out_rect is not None and zoom_out_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.explorer_zoom_image(-1, reference_scale=reference_scale)
            return HandledClick()

        zoom_reset_rect = widgets.get('image_zoom_reset')
        if zoom_reset_rect is not None and zoom_reset_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.explorer_toggle_image_fit()
            return HandledClick()

        backdrop_rect = widgets.get('image_backdrop')
        if backdrop_rect is not None and backdrop_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.explorer_cycle_image_backdrop()
            return HandledClick()

        source_toggle_rect = widgets.get('image_source_toggle')
        if source_toggle_rect is not None and source_toggle_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.explorer_toggle_image_source()
            return HandledClick()

    if (
        explorer_state.is_previewing_image
        and 'viewer_body' in widgets
        and widgets['viewer_body'].collidepoint(position)
    ):
        explorer_state.focus_area = 'viewer'
        return StartImagePanDrag()

    can_drag_horizontal = (
        explorer_state.is_showing_diff
        and explorer_state.git_changes.selected_item() is not None
        and explorer_state.git_changes.diff_unavailable_file is None
    ) or (
        not explorer_state.is_showing_diff
        and not explorer_state.is_previewing_image
        and explorer_state.selected_file is not None
        and explorer_state.unavailable_file is None
    )
    if (
        'h_scrollbar' in widgets
        and widgets['h_scrollbar'].collidepoint(position)
        and can_drag_horizontal
    ):
        explorer_state.focus_area = 'viewer'
        return StartHorizontalScrollDrag()

    edit_toggle = widgets.get('edit_toggle')
    if edit_toggle is not None and edit_toggle.collidepoint(position):
        service.explorer_begin_edit()
        return HandledClick()

    edit_save = widgets.get('edit_save')
    if edit_save is not None and edit_save.collidepoint(position):
        service.explorer_save_file()
        return HandledClick()

    edit_done = widgets.get('edit_done')
    if edit_done is not None and edit_done.collidepoint(position):
        service.explorer_request_exit_edit()
        return HandledClick()

    conflict_bar = widgets.get('conflict_bar')
    if conflict_bar is not None and conflict_bar.collidepoint(position):
        if widgets['conflict_reload'].collidepoint(position):
            service.explorer_resolve_disk_conflict('reload')
            return HandledClick()
        if widgets['conflict_keep'].collidepoint(position):
            service.explorer_resolve_disk_conflict('keep')
            return HandledClick()
        return HandledClick()

    unsaved_bar = widgets.get('unsaved_bar')
    if unsaved_bar is not None and unsaved_bar.collidepoint(position):
        if widgets['unsaved_save'].collidepoint(position):
            service.explorer_resolve_unsaved('save')
            return HandledClick()
        if widgets['unsaved_discard'].collidepoint(position):
            service.explorer_resolve_unsaved('discard')
            return HandledClick()
        if widgets['unsaved_cancel'].collidepoint(position):
            service.explorer_resolve_unsaved('cancel')
            return HandledClick()
        return HandledClick()

    find_bar = widgets.get('find_bar')
    if find_bar is not None and find_bar.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        if widgets['find_close'].collidepoint(position):
            service.explorer_close_find()
            return ClearField()
        if widgets['find_prev'].collidepoint(position):
            service.explorer_step_find(-1)
            return HandledClick()
        if widgets['find_next'].collidepoint(position):
            service.explorer_step_find(1)
            return HandledClick()
        if widgets['find_case'].collidepoint(position):
            service.explorer_toggle_find_case()
            return HandledClick()
        return ActivateField('explore_find', explorer_state.in_file_search.query)

    goto_bar = widgets.get('goto_bar')
    if goto_bar is not None and goto_bar.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        if widgets['goto_close'].collidepoint(position):
            service.explorer_close_goto_line()
            return ClearField()
        if widgets['goto_submit'].collidepoint(position):
            return CommitField()
        return ActivateField('explore_goto_line', explorer_state.goto_line.query)

    if widgets['viewer_pane'].collidepoint(position):
        explorer_state.focus_area = 'viewer'
        viewer_body = widgets.get('viewer_body')
        gutter = widgets.get('gutter')
        if (
            not explorer_state.is_previewing_image
            and viewer_body is not None
            and viewer_body.collidepoint(position)
        ):
            in_gutter = gutter is not None and gutter.collidepoint(position)
            if explorer_state.is_showing_diff:
                diff = (
                    explorer_state.git_changes.active_commit_diff
                    if explorer_state.is_history_mode
                    else explorer_state.git_changes.active_diff
                )
                if diff.lines:
                    return StartTextSelectionDrag(surface='diff', line_mode=in_gutter)
            elif explorer_state.selected_file is not None and explorer_state.lines:
                return StartTextSelectionDrag(surface='code', line_mode=in_gutter)
        return HandledClick()

    return HandledClick()
