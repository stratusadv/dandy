from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    MARKDOWN_VIEW_READ,
    MARKDOWN_VIEW_SOURCE,
)
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.explore_image import compute_image_fit_scale
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    BeginExploreEdit,
    ClearField,
    ClickMarkdownLine,
    CommitField,
    HandledClick,
    QuitRequested,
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
        compact_rows = widgets.get('compact_recent_rows', ())
        hit_compact = hovered_vertical_row_index(position, [r for _id, r in compact_rows])
        if hit_compact is not None:
            identifier, _row_rect = compact_rows[hit_compact]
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

    if explorer_state.is_history_mode:
        load_more = widgets.get('history_load_more')
        if load_more is not None and load_more.collidepoint(position):
            service.explorer_load_more_history()
            return HandledClick()
        commit_rows = widgets.get('commit_rows', ())
        hit_commit = hovered_vertical_row_index(position, [r for _sha, r in commit_rows])
        if hit_commit is not None:
            sha, _row_rect = commit_rows[hit_commit]
            explorer_state.focus_area = 'tree'
            service.explorer_select_commit(sha)
            return HandledClick()
    elif explorer_state.is_changes_mode:
        repo_op_continue = widgets.get('repo_op_continue')
        if repo_op_continue is not None and repo_op_continue.collidepoint(position):
            service.git_continue_operation()
            return HandledClick()
        repo_op_abort = widgets.get('repo_op_abort')
        if repo_op_abort is not None and repo_op_abort.collidepoint(position):
            service.git_abort_operation()
            return HandledClick()
        git_init_btn = widgets.get('git_init_btn')
        if git_init_btn is not None and git_init_btn.collidepoint(position):
            service.git_init_repo()
            return HandledClick()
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
        commit_amend_btn = widgets.get('commit_amend_btn')
        if commit_amend_btn is not None and commit_amend_btn.collidepoint(position):
            service.git_toggle_amend()
            return HandledClick()
        commit_submit_btn = widgets.get('commit_submit_btn')
        if commit_submit_btn is not None and commit_submit_btn.collidepoint(position):
            service.git_commit()
            return ClearField()
        commit_undo_btn = widgets.get('commit_undo_btn')
        if commit_undo_btn is not None and commit_undo_btn.collidepoint(position):
            service.git_arm_undo_last_commit()
            return HandledClick()
        for action_kind, action_rect in widgets.get('section_actions', ()):
            if action_rect.collidepoint(position):
                if action_kind in ('unstage_all', CHANGE_SCOPE_STAGED):
                    service.git_unstage_all()
                else:
                    service.git_stage_all()
                return HandledClick()
        change_row_actions = widgets.get('change_row_actions', {})
        change_rows = widgets.get('change_rows', ())
        hit_change = hovered_vertical_row_index(position, [r for _k, _id, r in change_rows])
        if hit_change is not None:
            row_kind, identifier, _row_rect = change_rows[hit_change]
            if row_kind == 'item':
                explorer_state.focus_area = 'tree'
                actions = change_row_actions.get(identifier)
                if actions is not None:
                    stage_rect, discard_rect, open_rect = actions
                    item = next(
                        (
                            entry
                            for entry in explorer_state.git_changes.items
                            if entry.key == identifier
                        ),
                        None,
                    )
                    if item is not None:
                        if stage_rect.collidepoint(position):
                            if item.scope == CHANGE_SCOPE_STAGED:
                                service.git_unstage_path(item.path)
                            else:
                                service.git_stage_path(item.path)
                            return HandledClick()
                        if discard_rect is not None and discard_rect.collidepoint(position):
                            service.git_arm_discard_key(item.key)
                            return HandledClick()
                        if open_rect.collidepoint(position):
                            service.explorer_open_change_path_in_files(item.path)
                            return HandledClick()
                service.explorer_select_change(identifier)
                return HandledClick()
    else:
        file_action_input = widgets.get('file_action_input')
        if file_action_input is not None and file_action_input.collidepoint(position):
            field_name = (
                'explore_rename'
                if explorer_state.file_action_mode == 'rename'
                else 'explore_new_file'
            )
            return ActivateField(field_name, '')
        delete_confirm = widgets.get('delete_confirm')
        if delete_confirm is not None and delete_confirm.collidepoint(position):
            service.explorer_confirm_delete_entry()
            return HandledClick()
        delete_cancel = widgets.get('delete_cancel')
        if delete_cancel is not None and delete_cancel.collidepoint(position):
            service.explorer_cancel_delete_entry()
            return HandledClick()
        row_actions = widgets.get('tree_row_actions', {})
        tree_rows = widgets['tree_rows']
        hit_tree = hovered_vertical_row_index(position, [r for _p, _d, r in tree_rows])
        if hit_tree is not None:
            path, is_dir, _row_rect = tree_rows[hit_tree]
            explorer_state.focus_area = 'tree'
            actions = row_actions.get(path)
            if actions is not None:
                rename_rect, delete_rect = actions
                if rename_rect.collidepoint(position):
                    service.explorer.explorer.select_path(path)
                    ok, initial_name = service.explorer_start_rename_entry(path)
                    if ok:
                        return ActivateField('explore_rename', initial_name)
                    return HandledClick()
                if delete_rect.collidepoint(position):
                    service.explorer.explorer.select_path(path)
                    service.explorer_arm_delete_entry(path)
                    return HandledClick()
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

    split_rect = widgets.get('diff_split_toggle')
    if split_rect is not None and split_rect.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_toggle_diff_side_by_side()
        return HandledClick()

    stage_lines_btn = widgets.get('stage_lines_btn')
    if stage_lines_btn is not None and stage_lines_btn.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.git_toggle_stage_selected_lines()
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

    for hunk_ordinal, hunk_stage_rect, hunk_discard_rect in widgets.get('inline_hunk_buttons', ()):
        if hunk_stage_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.git_toggle_stage_hunk(hunk_ordinal)
            return HandledClick()
        if hunk_discard_rect is not None and hunk_discard_rect.collidepoint(position):
            explorer_state.focus_area = 'viewer'
            service.git_arm_discard_hunk(hunk_ordinal)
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

    selected_commit = (
        explorer_state.git_changes.selected_commit() if explorer_state.is_history_mode else None
    )
    if selected_commit is not None:
        branch_btn = widgets.get('commit_action_branch')
        if branch_btn is not None and branch_btn.collidepoint(position):
            service.git_create_branch_at_commit(selected_commit.sha)
            return HandledClick()
        cherry_btn = widgets.get('commit_action_cherry')
        if cherry_btn is not None and cherry_btn.collidepoint(position):
            service.git_cherry_pick(selected_commit.sha)
            return HandledClick()
        revert_btn = widgets.get('commit_action_revert')
        if revert_btn is not None and revert_btn.collidepoint(position):
            service.git_revert_commit(selected_commit.sha)
            return HandledClick()
        for chip_path, chip_rect in widgets.get('commit_file_chips', ()):
            if chip_rect.collidepoint(position):
                explorer_state.focus_area = 'viewer'
                service.explorer_select_commit_file(chip_path)
                return HandledClick()

    gutter_peek_bar = widgets.get('gutter_peek_bar')
    if gutter_peek_bar is not None and gutter_peek_bar.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        if widgets['gutter_peek_close'].collidepoint(position):
            service.explorer_close_gutter_peek()
            return HandledClick()
        if widgets['gutter_peek_prev'].collidepoint(position):
            service.explorer_jump_gutter_hunk(-1)
            return HandledClick()
        if widgets['gutter_peek_next'].collidepoint(position):
            service.explorer_jump_gutter_hunk(1)
            return HandledClick()
        if widgets['gutter_peek_revert'].collidepoint(position):
            service.explorer_revert_peeked_gutter_hunk()
            return HandledClick()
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
        service.git_resolve_conflict(selected_change.path, 'resolved')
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

    md_mode_read = widgets.get('md_mode_read')
    if md_mode_read is not None and md_mode_read.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_set_markdown_view_mode(MARKDOWN_VIEW_READ)
        return HandledClick()

    md_mode_source = widgets.get('md_mode_source')
    if md_mode_source is not None and md_mode_source.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_set_markdown_view_mode(MARKDOWN_VIEW_SOURCE)
        return HandledClick()

    md_outline_toggle = widgets.get('md_outline_toggle')
    if md_outline_toggle is not None and md_outline_toggle.collidepoint(position):
        explorer_state.focus_area = 'viewer'
        service.explorer_toggle_markdown_outline()
        return HandledClick()

    edit_toggle = widgets.get('edit_toggle')
    if edit_toggle is not None and edit_toggle.collidepoint(position):
        return BeginExploreEdit()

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
            return QuitRequested() if service.consume_quit_requested() else HandledClick()
        if widgets['unsaved_discard'].collidepoint(position):
            service.explorer_resolve_unsaved('discard')
            return QuitRequested() if service.consume_quit_requested() else HandledClick()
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
            explorer_state.is_reading_markdown
            and viewer_body is not None
            and viewer_body.collidepoint(position)
        ):
            outline_rows = widgets.get('markdown_outline_rows', ())
            hit_outline = hovered_vertical_row_index(position, [r for _ln, r in outline_rows])
            if hit_outline is not None:
                source_line, _outline_rect = outline_rows[hit_outline]
                service.explorer_jump_markdown_line(source_line)
                return HandledClick()
            for diagram_key, toggle_rect in widgets.get('diagram_toggle_buttons', ()):
                if toggle_rect.collidepoint(position):
                    service.explorer_toggle_markdown_diagram_source(diagram_key)
                    return HandledClick()
            for link, link_rect in widgets.get('link_buttons', ()):
                if link_rect.collidepoint(position):
                    service.open_ide_link(link)
                    return HandledClick()
            for source_text, title_text, expand_rect in widgets.get('diagram_expand_buttons', ()):
                if expand_rect.collidepoint(position):
                    service.open_diagram_inspector(source_text, title_text)
                    return HandledClick()
            for source_line, box_rect in widgets.get('markdown_checkboxes', ()):
                if box_rect.collidepoint(position):
                    service.explorer_toggle_markdown_checkbox(source_line)
                    return HandledClick()
            for source_line, block_rect in widgets.get('markdown_blocks', ()):
                if block_rect.collidepoint(position):
                    return ClickMarkdownLine(source_line)
            return HandledClick()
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
