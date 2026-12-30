from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SceneLayout,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CommitField,
    HandledClick,
    RoutingOutcome,
)


def handle_click(
    position: tuple[int, int],
    rects: SceneLayout,
    service: IdeService,
    *,
    active_field: str | None = None,
) -> RoutingOutcome:
    project_dropdown = rects['project_dropdown']
    if project_dropdown is not None:
        for project_path, remove_rect in project_dropdown['recent_remove_buttons']:
            if remove_rect.collidepoint(position):
                service.remove_recent_project(project_path)
                return HandledClick()
        recent_rows = project_dropdown['recent_rows']
        hit_recent = hovered_vertical_row_index(position, [r for _p, r in recent_rows])
        if hit_recent is not None:
            project_path, _row_rect = recent_rows[hit_recent]
            service.switch_project(project_path)
            return ClearField()
        open_input = project_dropdown['open_path_input']
        if open_input is not None and open_input.collidepoint(position):
            return ActivateField('project_open_path', '')
        open_btn = project_dropdown['open_path_btn']
        if open_btn is not None and open_btn.collidepoint(position):
            if active_field == 'project_open_path':
                return CommitField()
            return ActivateField('project_open_path', '')
        reset_rect = project_dropdown['reset']
        if reset_rect is not None and reset_rect.collidepoint(position):
            service.arm_workspace_reset()
            return HandledClick()
        cancel_rect = project_dropdown['cancel_reset']
        if cancel_rect is not None and cancel_rect.collidepoint(position):
            service.cancel_workspace_reset()
            return HandledClick()
        confirm_rect = project_dropdown['confirm_reset']
        if confirm_rect is not None and confirm_rect.collidepoint(position):
            service.reset_workspace()
            return ClearField()
        if project_dropdown['rect'].collidepoint(position):
            return HandledClick()
        if not rects['project_button'].collidepoint(position):
            service.close_project_dropdown()

    branch_dropdown = rects['branch_dropdown']
    if branch_dropdown is not None:
        if branch_dropdown['refresh'].collidepoint(position):
            if not service.explorer.explorer.git_changes.git_busy:
                service.git_refresh_status(notify=True)
            return HandledClick()
        init_repo = branch_dropdown.get('init_repo')
        if init_repo is not None and init_repo.collidepoint(position):
            if not service.explorer.explorer.git_changes.git_busy:
                service.git_init_repo()
                service.close_branch_dropdown()
            return ClearField()
        tab_branches = branch_dropdown.get('tab_branches')
        if tab_branches is not None and tab_branches.collidepoint(position):
            service.git_set_branch_dropdown_tab('branches')
            return ClearField()
        tab_stashes = branch_dropdown.get('tab_stashes')
        if tab_stashes is not None and tab_stashes.collidepoint(position):
            service.git_set_branch_dropdown_tab('stashes')
            return ClearField()
        fetch_rect = branch_dropdown['fetch']
        if fetch_rect is not None and fetch_rect.collidepoint(position):
            service.git_fetch()
            return HandledClick()
        pull_rect = branch_dropdown['pull']
        if pull_rect is not None and pull_rect.collidepoint(position):
            service.git_pull()
            return HandledClick()
        pull_rebase = branch_dropdown.get('pull_rebase')
        if pull_rebase is not None and pull_rebase.collidepoint(position):
            service.git_pull(rebase=True)
            return HandledClick()
        push_rect = branch_dropdown['push']
        if push_rect is not None and push_rect.collidepoint(position):
            service.git_push()
            return HandledClick()
        stash_confirm = branch_dropdown['stash_confirm']
        if stash_confirm is not None and stash_confirm.collidepoint(position):
            target = service.explorer.explorer.git_changes.pending_stash_switch_branch
            if target:
                service.git_checkout_branch(target, stash_first=True)
            return ClearField()
        stash_cancel = branch_dropdown['stash_cancel']
        if stash_cancel is not None and stash_cancel.collidepoint(position):
            service.git_cancel_stash_switch()
            return HandledClick()
        stash_rows = branch_dropdown.get('stash_rows', ())
        if stash_rows:
            stash_actions = branch_dropdown.get('stash_row_actions', {})
            hit_stash = hovered_vertical_row_index(position, [r for _ref, r in stash_rows])
            if hit_stash is not None:
                stash_ref, _row_rect = stash_rows[hit_stash]
                actions = stash_actions.get(stash_ref)
                if actions is not None:
                    apply_rect, pop_rect, drop_rect = actions
                    if apply_rect.collidepoint(position):
                        service.git_stash_apply(stash_ref)
                        return HandledClick()
                    if pop_rect.collidepoint(position):
                        service.git_stash_pop(stash_ref)
                        return HandledClick()
                    if drop_rect.collidepoint(position):
                        service.git_arm_drop_stash(stash_ref)
                        return HandledClick()
                service.git_preview_stash(stash_ref)
                return ClearField()
        filter_rect = branch_dropdown['filter_input']
        if filter_rect is not None and filter_rect.collidepoint(position):
            return ActivateField(
                'git_branch_filter', service.explorer.explorer.git_changes.branch_filter
            )
        branch_rows = branch_dropdown['branch_rows']
        branch_actions = branch_dropdown.get('branch_row_actions', {})
        hit_branch = hovered_vertical_row_index(position, [r for _b, r in branch_rows])
        if hit_branch is not None:
            branch_name, _row_rect = branch_rows[hit_branch]
            actions = branch_actions.get(branch_name)
            if actions is not None:
                merge_rect, del_rect = actions
                if merge_rect.collidepoint(position):
                    service.git_merge_branch(branch_name)
                    return ClearField()
                if del_rect.collidepoint(position):
                    service.git_arm_delete_branch(branch_name)
                    return HandledClick()
            service.git_checkout_branch(branch_name)
            return ClearField()
        new_input = branch_dropdown['new_branch_input']
        if new_input is not None and new_input.collidepoint(position):
            return ActivateField('git_new_branch', '')
        create_btn = branch_dropdown['create_branch']
        if create_btn is not None and create_btn.collidepoint(position):
            if active_field == 'git_new_branch':
                return CommitField()
            return ActivateField('git_new_branch', '')
        stash_btn = branch_dropdown['stash']
        if stash_btn is not None and stash_btn.collidepoint(position):
            service.git_stash()
            return HandledClick()
        stash_pop_btn = branch_dropdown['stash_pop']
        if stash_pop_btn is not None and stash_pop_btn.collidepoint(position):
            service.git_stash_pop()
            return HandledClick()
        if branch_dropdown['rect'].collidepoint(position):
            return HandledClick()
        branch_button = rects['branch_button']
        if branch_button is None or not branch_button.collidepoint(position):
            service.close_branch_dropdown()

    dropdown = rects['connection_dropdown']
    if dropdown is not None:
        if dropdown['editing']:
            ws = service.workspace
            host_rect = dropdown['host_input']
            if host_rect is not None and host_rect.collidepoint(position):
                return ActivateField('llm_host', ws.llm_draft_host)
            key_rect = dropdown['api_key_input']
            if key_rect is not None and key_rect.collidepoint(position):
                return ActivateField('llm_api_key', ws.llm_draft_api_key)
            def_rect = dropdown['default_model_input']
            if def_rect is not None and def_rect.collidepoint(position):
                return ActivateField('llm_default_model', ws.llm_draft_default_model)
            think_rect = dropdown['thinking_model_input']
            if think_rect is not None and think_rect.collidepoint(position):
                return ActivateField('llm_thinking_model', ws.llm_draft_thinking_model)
            if dropdown['edit_toggle'].collidepoint(position):
                service.toggle_connection_editing(False)
                return ClearField()
            save_rect = dropdown['save']
            if save_rect is not None and save_rect.collidepoint(position):
                service.save_llm_config()
                return ClearField()
        else:
            role_options = dropdown['role_options']
            hit_opt = hovered_vertical_row_index(position, [r for _rl, _v, _d, r in role_options])
            if hit_opt is not None:
                opt_role, opt_val, is_default_reset, _opt_rect = role_options[hit_opt]
                if is_default_reset:
                    service.clear_workspace_role_config(opt_role)
                else:
                    service.set_workspace_role_config(opt_role, opt_val)
                return HandledClick()
            role_rows = dropdown['role_rows']
            hit_role = hovered_vertical_row_index(position, [r for _rl, r in role_rows])
            if hit_role is not None:
                role, _role_rect = role_rows[hit_role]
                service.toggle_connection_role_picker(role)
                return HandledClick()
            reset_roles = dropdown['reset_roles']
            if reset_roles is not None and reset_roles.collidepoint(position):
                service.reset_workspace_role_configs()
                return HandledClick()
            open_cfg = dropdown['open_config']
            if open_cfg is not None and open_cfg.collidepoint(position):
                service.open_global_dandy_config()
                return HandledClick()
            if dropdown['edit_toggle'].collidepoint(position):
                service.toggle_connection_editing(True)
                return ActivateField('llm_host', service.workspace.llm_draft_host)
            if dropdown['refresh'].collidepoint(position):
                service.reload_llm_config()
                return HandledClick()
        if dropdown['rect'].collidepoint(position):
            service.workspace.connection_role_picker = None
            return HandledClick()
        if not rects['connection_button'].collidepoint(position):
            service.workspace.connection_editing = False
            service.workspace_service.close_connection_dropdown()

    system_dropdown = rects['system_dropdown']
    if system_dropdown is not None:
        if system_dropdown['refresh'].collidepoint(position):
            service.refresh_stats()
            return HandledClick()
        if system_dropdown['rect'].collidepoint(position):
            return HandledClick()
        if not rects['activity_icon'].collidepoint(position):
            service.workspace_service.close_system_dropdown()

    if rects['project_button'].collidepoint(position):
        service.toggle_project_dropdown()
        return HandledClick()
    branch_button = rects['branch_button']
    if branch_button is not None and branch_button.collidepoint(position):
        service.toggle_branch_dropdown()
        return HandledClick()
    if rects['connection_button'].collidepoint(position):
        service.toggle_connection_dropdown()
        return HandledClick()
    if rects['activity_icon'].collidepoint(position):
        service.toggle_system_dropdown()
        return HandledClick()
    if rects['settings_button'].collidepoint(position):
        service.toggle_settings()
        return HandledClick()
    if rects['top_bar'].collidepoint(position):
        return HandledClick()
    return None
