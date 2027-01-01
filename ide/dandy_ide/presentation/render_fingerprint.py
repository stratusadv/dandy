from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.presentation.workspace_app import WorkspaceApp


def compute_render_fingerprint(app: WorkspaceApp) -> tuple[object, ...]:
    """Compute a structural fingerprint of every visual input used to draw one IDE frame."""
    service = app.service
    settings = service.settings
    workspace = service.workspace
    explorer_state = service.explorer.explorer
    library = service.planning.library
    selected_spec = library.selected_spec
    selected_plan = library.selected_plan
    selected_task = library.selected_task
    console_state = service.console.console
    terminal_svc = service.terminal
    terminal_drawer = terminal_svc.drawer
    terminal_ws = terminal_svc.workspace
    terminal_tab = terminal_svc.active_tab
    palette_state = service.palette.palette
    connection = service.connection
    latest_console = console_state.latest_entry()

    return (
        app.screen.get_size(),
        app._is_maximized,
        app._is_fullscreen,
        settings.ui_scale,
        settings.theme_mode,
        settings.tube_tv,
        settings.rain_effect,
        settings.desk_moths,
        settings.caustics,
        settings.blueprint,
        settings.koi_pond,
        settings.retro_neon,
        settings.synapse,
        settings.terminal_climate,
        settings.data_goblin,
        settings.autumn_breeze,
        settings.animations,
        settings.sound,
        settings.interface_font,
        settings.interface_font_size,
        settings.code_font,
        settings.code_font_size,
        settings.terminal_shell_profile,
        settings.terminal_scrollback_lines,
        settings.terminal_cursor_style,
        settings.terminal_cursor_blink,
        settings.terminal_auto_activate_venv,
        settings.key_repeat,
        settings.key_repeat_speed,
        settings.open,
        settings.menu,
        settings.scroll_offset,
        settings.open_dropdown,
        settings.dropdown_scroll,
        settings.focus_area,
        settings.focused_key,
        settings.dropdown_highlight_index,
        workspace.active_panel,
        workspace.project_dropdown_open,
        service.recent_projects() if workspace.project_dropdown_open else (),
        workspace.project_reset_confirming,
        workspace.branch_dropdown_open,
        workspace.connection_dropdown_open,
        workspace.connection_editing,
        workspace.connection_role_picker,
        tuple(sorted(workspace.agent_config_overrides.items())),
        workspace.llm_draft_host,
        workspace.llm_draft_default_model,
        workspace.llm_draft_thinking_model,
        workspace.system_dropdown_open,
        workspace.inspected_deviation_id,
        (
            (
                dev_ctx[3].acknowledged,
                workspace.pending_deviation_advance is not None,
                service.planning.is_planning_deviation_fix(dev_ctx[3].id),
            )
            if (dev_ctx := service.inspected_deviation_context()) is not None
            else None
        ),
        workspace.deviation_inspector_scroll,
        (
            workspace.deviation_slide.outgoing_id,
            workspace.deviation_slide.direction,
            round(workspace.deviation_slide.progress, 3),
        )
        if workspace.deviation_slide.active
        else None,
        workspace.inspected_question_id,
        (
            (q_ctx[1].answered, q_ctx[1].answer, workspace.pending_question_advance is not None)
            if (q_ctx := service.inspected_question_context()) is not None
            else None
        ),
        workspace.question_inspector_scroll,
        workspace.inspected_tension_id,
        workspace.tension_counter_draft,
        (
            (
                t_ctx[1].resolution,
                t_ctx[1].counter_reason,
                workspace.pending_tension_advance is not None,
            )
            if (t_ctx := service.inspected_tension_context()) is not None
            else None
        ),
        workspace.tension_inspector_scroll,
        (
            workspace.tension_slide.outgoing_id,
            workspace.tension_slide.direction,
            round(workspace.tension_slide.progress, 3),
        )
        if workspace.tension_slide.active
        else None,
        (
            (
                workspace.inspected_diagram.source,
                workspace.inspected_diagram.block_index,
                len(workspace.inspected_diagram.blocks),
                round(workspace.inspected_diagram.scroll_x, 1),
                round(workspace.inspected_diagram.scroll_y, 1),
                round(workspace.inspected_diagram.zoom, 3),
                workspace.inspected_diagram.show_source,
            )
            if workspace.inspected_diagram is not None
            else None
        ),
        (
            (
                workspace.debug_inspector.version,
                workspace.debug_inspector.active_tab,
                workspace.debug_inspector.selected_index,
                round(workspace.debug_inspector.list_scroll, 1),
                round(workspace.debug_inspector.detail_scroll, 1),
                workspace.debug_inspector.paused,
                workspace.debug_inspector.live_debug_logging,
                workspace.debug_inspector.search_query,
                workspace.debug_inspector.status_notice,
            )
            if workspace.debug_inspector is not None
            else None
        ),
        (
            workspace.question_slide.outgoing_id,
            workspace.question_slide.direction,
            round(workspace.question_slide.progress, 3),
        )
        if workspace.question_slide.active
        else None,
        workspace.spec_list_scroll,
        workspace.spec_detail_scroll,
        workspace.spec_focus_area,
        workspace.spec_plans_expanded,
        workspace.spec_steering_open,
        workspace.spec_timing_expanded,
        round(workspace.spinner.angle_degrees, 1),
        round(service.stats.pressure * 200),
        (
            (
                round(service.stats.processor_percent, 1),
                round(service.stats.memory, 1),
                round(service.stats.network_down, 1),
                round(service.stats.network_up, 1),
                round(service.stats.load_average, 2),
                workspace.agent_metrics.total_turns,
                workspace.agent_metrics.total_input_tokens,
                workspace.agent_metrics.total_output_tokens,
                round(workspace.agent_metrics.turns_per_second, 2),
                round(workspace.agent_metrics.input_tokens_per_second, 1),
                round(workspace.agent_metrics.output_tokens_per_second, 1),
                service.planning.active_worker_count + service.discover.active_worker_count,
            )
            if workspace.system_dropdown_open
            else None
        ),
        connection.status,
        connection.label,
        connection.detail,
        len(connection.models),
        len(connection.skills),
        len(connection.mcp_servers),
        tuple((ep.provider, ep.status, ep.detail) for ep in connection.endpoints),
        explorer_state.selected_file,
        (
            service.discover.library.selected_chat_id,
            len(service.discover.library.chats),
            service.discover.library.search_query,
            service.discover.library.focus_area,
            service.discover.library.running_chat_count,
            (
                (
                    round(workspace.pulse_clock, 4)
                    if app.fps == 0
                    else int(workspace.pulse_clock * max(60, app.fps))
                )
                if (
                    workspace.active_panel == 'discover'
                    and service.discover.library.selected_chat is not None
                    and service.discover.library.selected_chat.running
                )
                else None
            ),
            workspace.show_archived_chats,
            tuple(
                (chat.title, chat.has_new_output, chat.running)
                for chat in service.discover.library.active_chats[:20]
            ),
            (
                (
                    len(service.discover.library.selected_chat.messages),
                    round(service.discover.library.selected_chat.scroll_offset, 1),
                    service.discover.library.selected_chat.follow_tail,
                )
                if service.discover.library.selected_chat is not None
                else None
            ),
            tuple(sorted(service.discover.library.diagram_source_keys)),
            service.discover.library.sidebar_scroll,
        ),
        (
            (
                round(selected_plan.approval_countdown, 1),
                len(selected_plan.steering_notes),
                selected_plan.verifying,
                selected_plan.sentinel_retries,
                tuple(
                    (task.id, task.scouting, task.brief is not None)
                    for task in selected_plan.active_tasks
                ),
            )
            if selected_plan is not None
            else None
        ),
        (
            (
                tuple(selected_spec.completed_criteria),
                selected_spec.validating_criteria,
                selected_spec.asking_questions,
                selected_spec.suggesting_criteria,
                selected_spec.pending_quick_approval,
                len(selected_spec.questions),
                selected_spec.unanswered_question_count,
                len(selected_spec.active_steering_notes),
                selected_spec.first_checkpoint_sha,
            )
            if selected_spec is not None
            else None
        ),
        service.planning.library.search_query,
        explorer_state.selected_path,
        explorer_state.focus_area,
        explorer_state.search_query,
        explorer_state.tree_width,
        explorer_state.tree_scroll,
        explorer_state.recent_files,
        explorer_state.recent_files_scroll,
        explorer_state.recent_changes_scroll,
        round(explorer_state.scroll_offset, 3),
        round(explorer_state.horizontal_scroll_offset, 3),
        len(explorer_state.lines),
        explorer_state.unavailable_file,
        (
            (
                explorer_state.image_preview.path,
                explorer_state.image_preview.zoom_mode,
                round(explorer_state.image_preview.zoom_level, 4),
                round(explorer_state.image_preview.pan_x, 2),
                round(explorer_state.image_preview.pan_y, 2),
                explorer_state.image_preview.backdrop,
                explorer_state.image_preview.show_source,
            )
            if explorer_state.image_preview is not None
            else None
        ),
        explorer_state.selected_line_range,
        explorer_state.browse_cursor,
        (
            explorer_state.markdown_reader.view_mode,
            round(explorer_state.markdown_reader.scroll_offset, 1),
            explorer_state.markdown_reader.top_visible_line,
            explorer_state.markdown_reader.outline_open,
            tuple(sorted(explorer_state.markdown_reader.diagram_source_keys)),
        )
        if explorer_state.is_markdown_file
        else None,
        explorer_state.file_action_mode,
        explorer_state.file_action_target_dir,
        explorer_state.file_action_source_path,
        explorer_state.pending_delete_path,
        explorer_state.pending_delete_child_count,
        (
            explorer_state.in_file_search.open,
            explorer_state.in_file_search.query,
            explorer_state.in_file_search.case_sensitive,
            explorer_state.in_file_search.current_index,
            len(explorer_state.in_file_search.matches),
        ),
        (explorer_state.goto_line.open, explorer_state.goto_line.query),
        (
            explorer_state.repo_search.open,
            explorer_state.repo_search.query,
            explorer_state.repo_search.case_sensitive,
            explorer_state.repo_search.selected_index,
            explorer_state.repo_search.scroll,
            len(explorer_state.repo_search.matches),
        ),
        explorer_state.reloaded_notice_remaining > 0.0,
        explorer_state.text_selection,
        explorer_state.diff_selection,
        explorer_state.is_editing,
        explorer_state.is_dirty,
        explorer_state.external_conflict,
        explorer_state.pending_unsaved_action,
        explorer_state.editor_cursor if explorer_state.is_editing else None,
        (
            (
                explorer_state.editor_cursor_visible,
                round(explorer_state.editor_caret_visual.head_line, 2),
                round(explorer_state.editor_caret_visual.head_col, 2),
                round(explorer_state.editor_caret_visual.trail_line, 2),
                round(explorer_state.editor_caret_visual.trail_col, 2),
            )
            if explorer_state.is_editing
            else None
        ),
        len(explorer_state.content),
        len(explorer_state.expanded),
        explorer_state.mode,
        (
            explorer_state.git_changes.is_git_repo,
            explorer_state.git_changes.selected_key,
            explorer_state.git_changes.show_diff,
            explorer_state.git_changes.diff_side_by_side,
            explorer_state.git_changes.search_query,
            explorer_state.git_changes.list_scroll,
            explorer_state.git_changes.items,
            explorer_state.git_changes.ignored_paths,
            round(explorer_state.git_changes.diff_scroll_offset, 3),
            round(explorer_state.git_changes.diff_horizontal_scroll_offset, 3),
            len(explorer_state.git_changes.active_diff.lines),
            explorer_state.git_changes.ahead_behind,
            explorer_state.git_changes.repo_state,
            explorer_state.git_changes.commit_message,
            explorer_state.git_changes.amend_mode,
            explorer_state.git_changes.generating_commit_message,
            explorer_state.git_changes.pending_discard_key,
            explorer_state.git_changes.pending_discard_hunk,
            explorer_state.git_changes.pending_undo_commit,
            explorer_state.git_changes.pending_stash_switch_branch,
            explorer_state.git_changes.pending_delete_branch,
            explorer_state.git_changes.pending_drop_stash,
            explorer_state.git_changes.previewed_stash_ref,
            explorer_state.git_changes.branch_filter,
            explorer_state.git_changes.branch_dropdown_tab,
            explorer_state.git_changes.branch_dropdown_selected_index,
            explorer_state.git_changes.branch_dropdown_scroll,
            len(explorer_state.git_changes.branches),
            len(explorer_state.git_changes.stashes),
            explorer_state.git_changes.git_busy,
            explorer_state.git_changes.git_busy_label,
            explorer_state.git_changes.selected_commit_sha,
            explorer_state.git_changes.selected_commit_file,
            explorer_state.git_changes.history_search_query,
            explorer_state.git_changes.history_has_more,
            explorer_state.git_changes.commit_list_scroll,
            len(explorer_state.git_changes.commits),
            len(explorer_state.git_changes.active_commit_diff.lines),
            len(explorer_state.git_changes.active_commit_files),
            explorer_state.git_changes.show_blame,
            len(explorer_state.git_changes.blame_lines),
            explorer_state.peeked_gutter_hunk_line,
            service.project.git_branch,
        ),
        workspace.show_archived_specs,
        workspace.pending_spec_rollback_id,
        workspace.spec_create_mode,
        tuple(workspace.pending_spec_images),
        tuple(workspace.pending_spec_files),
        tuple(service.discover.library.pending_images),
        tuple(service.discover.library.pending_files),
        (
            len(library.specifications),
            library.archived_spec_count,
            tuple(
                (
                    spec.id,
                    spec.status,
                    spec.archived,
                    spec.kind,
                    spec.classifying,
                    spec.zero_state_ready,
                    spec.zero_state_working,
                    len(spec.plans),
                )
                for spec in library.specifications
                if workspace.show_archived_specs or not spec.archived
            ),
        ),
        (
            (
                selected_spec.id,
                selected_spec.status,
                selected_spec.kind,
                selected_spec.classifying,
                selected_spec.classification_reason,
                selected_spec.name,
                selected_spec.name_customized,
                selected_spec.title,
                selected_spec.end_state,
                tuple(selected_spec.image_paths),
                tuple(selected_spec.file_paths),
                len(selected_spec.criteria),
                len(selected_spec.plans),
                len(selected_spec.zero_state),
                selected_spec.zero_state_ready,
                selected_spec.zero_state_working,
                selected_spec.checking_tensions,
                tuple((t.id, t.resolution) for t in selected_spec.tensions),
                selected_spec.generating_plans,
                tuple(
                    (
                        plan.id,
                        plan.name,
                        plan.status,
                        plan.archived,
                        plan.verifying,
                        plan.sentinel_summary,
                        round(plan.approval_countdown, 1),
                        plan.completed_task_count,
                        len(plan.active_tasks),
                        len(plan.unacknowledged_deviations),
                        tuple(
                            (
                                task.id,
                                task.status,
                                task.scouting,
                                task.brief is not None,
                                len(task.deviations),
                                len(task.unacknowledged_deviations),
                            )
                            for task in plan.active_tasks
                        ),
                    )
                    for plan in selected_spec.plans
                ),
            )
            if selected_spec is not None
            else None
        ),
        (
            (
                selected_plan.id,
                selected_plan.name,
                selected_plan.planned_state,
                selected_plan.status,
                len(selected_plan.tasks),
                selected_plan.completed_task_count,
                selected_plan.generating_tasks,
                tuple(
                    (
                        task.id,
                        task.status,
                        task.archived,
                        len(task.deviations),
                        len(task.unacknowledged_deviations),
                    )
                    for task in selected_plan.tasks
                ),
            )
            if selected_plan is not None
            else None
        ),
        (
            (
                selected_task.id,
                selected_task.instructions,
                selected_task.status,
                len(selected_task.output),
                len(selected_task.deviations),
                len(selected_task.unacknowledged_deviations),
            )
            if selected_task is not None
            else None
        ),
        service.planning.is_agent_running,
        service.planning.resumable_plan_id,
        service.planning.active_worker_count,
        len(service.activity),
        console_state.open,
        console_state.expanded_height,
        console_state.active_filter,
        console_state.follow_tail,
        console_state.entries_version,
        len(console_state.entries),
        latest_console,
        console_state.unread_count,
        console_state.unread_errors,
        console_state.unread_deviations,
        round(console_state.scroll_offset, 3),
        console_state.selected_entry_index,
        console_state.text_selection,
        terminal_drawer.open,
        terminal_drawer.maximized,
        terminal_drawer.focused,
        terminal_drawer.expanded_height,
        round(terminal_drawer.height_fraction(), 3),
        terminal_drawer.profile_menu_open,
        terminal_drawer.hovered_link,
        terminal_ws.active_tab_id,
        tuple(
            (
                tab.tab_id,
                tab.title,
                tab.status.value,
                len(tab.panes),
                tuple(round(ratio, 3) for ratio in tab.split_ratios),
            )
            for tab in terminal_ws.tabs
        ),
        (
            (
                terminal_tab.active_pane_id,
                tuple(
                    (
                        pane.pane_id,
                        pane.revision,
                        pane.scroll_offset,
                        pane.selection,
                        pane.exited,
                        pane.exit_code,
                        pane.foreground_busy,
                        pane.status.value,
                        pane.cursor_blink_visible,
                        pane.bell_pulse.active,
                    )
                    for pane in terminal_tab.panes
                ),
            )
            if terminal_tab is not None
            else None
        ),
        (
            terminal_ws.search.open,
            terminal_ws.search.query,
            terminal_ws.search.case_sensitive,
            terminal_ws.search.current_index,
            len(terminal_ws.search.matches),
        ),
        palette_state.open,
        palette_state.query,
        palette_state.cursor,
        palette_state.selection_anchor,
        palette_state.selected_index,
        palette_state.scroll_offset,
        palette_state.category_filter,
        service.keymap_open,
        service.keymap.capturing,
        service.keymap.capturing_mode,
        service.keymap.revision,
        service.notice,
        round(service.notice_alpha, 2),
        app.active_field,
        app.buffer,
        app.cursor,
        app.selection_anchor,
        (
            app.renderer.painter.laser_caret.context_key,
            app.renderer.painter.laser_caret.is_visible,
            round(app.renderer.painter.laser_caret.head_x, 1),
            round(app.renderer.painter.laser_caret.head_y, 1),
            round(app.renderer.painter.laser_caret.trail_x, 1),
            round(app.renderer.painter.laser_caret.trail_y, 1),
        ),
        app._ui_text_selection,
        app.creating_spec,
        app._spec_draft_name,
        app._spec_draft_end_state,
        app._current_discover_draft(),
        app._mouse_pos,
        app._dragging_splitter,
        app._dragging_console_splitter,
        app._dragging_horizontal_scroll,
        app._scrollbar_drag.target if app._scrollbar_drag is not None else None,
        app._dragging_image_pan,
    )
