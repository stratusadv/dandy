from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import Keymap, hint_group, hint_item, hint_key, hint_keys, join_hints
from dandy_ide.domain.planning import WorkStatus


def panel_footer_hint(panel_id: str, ide: IdeService, *, creating_spec: bool = False) -> str:
    keymap = ide.keymap.keymap
    if panel_id == 'explore':
        return _explore_footer_hint(ide, keymap)
    if panel_id == 'discover':
        return _discover_footer_hint(ide, keymap)
    if panel_id == 'spec':
        return _spec_footer_hint(ide, keymap, creating_spec=creating_spec)
    return ''


def _panels_hint(keymap: Keymap) -> str:
    return hint_group(keymap, ('panel_explore', 'panel_discover', 'panel_spec'), 'panels')


def _explore_footer_hint(ide: IdeService, keymap: Keymap) -> str:
    explorer = ide.explorer.explorer
    if explorer.is_previewing_image:
        preview = explorer.image_preview
        source_part = (
            hint_item(keymap, 'explore_image_source', 'source')
            if preview is not None and preview.has_source
            else ''
        )
        return join_hints(
            'drag/arrows pan',
            hint_group(keymap, ('explore_image_zoom_in', 'explore_image_zoom_out'), 'zoom'),
            hint_item(keymap, 'explore_image_fit', 'fit'),
            hint_item(keymap, 'explore_image_actual', '100%'),
            hint_item(keymap, 'explore_image_backdrop', 'backdrop'),
            source_part,
            hint_item(keymap, 'navigate_back', 'back'),
            hint_item(keymap, 'explore_toggle_focus', 'tree/viewer'),
        )
    if explorer.is_editing:
        if explorer.is_markdown_file:
            return join_hints(
                hint_item(keymap, 'editor_save', 'save'),
                hint_group(
                    keymap,
                    ('editor_md_bold', 'editor_md_italic', 'editor_md_code', 'editor_md_link'),
                    'format',
                ),
                hint_item(keymap, 'editor_indent', 'indent'),
                hint_item(keymap, 'find_in_file', 'find'),
                hint_item(keymap, 'editor_exit', 'read'),
            )
        return join_hints(
            hint_item(keymap, 'editor_save', 'save'),
            hint_group(keymap, ('editor_undo', 'editor_redo'), 'undo'),
            hint_item(keymap, 'editor_indent', 'indent'),
            hint_item(keymap, 'find_in_file', 'find'),
            hint_item(keymap, 'goto_line', 'line'),
            hint_item(keymap, 'editor_exit', 'done'),
        )
    if explorer.is_reading_markdown:
        scroll_keys = '/'.join(
            part
            for part in (
                hint_keys(keymap, ('explore_nav_up', 'explore_nav_down')),
                hint_key(keymap, 'explore_page_up'),
                hint_key(keymap, 'explore_page_down'),
            )
            if part
        )
        edit_key = hint_key(keymap, 'explore_edit')
        edit_part = f'{edit_key}/2×click edit' if edit_key else '2×click edit'
        return join_hints(
            f'{scroll_keys} scroll' if scroll_keys else '',
            edit_part,
            hint_item(keymap, 'explore_markdown_mode', 'source'),
            hint_item(keymap, 'explore_markdown_outline', 'outline'),
            hint_item(keymap, 'explore_toggle_focus', 'tree/viewer'),
        )
    if explorer.is_history_mode:
        return join_hints(
            hint_group(keymap, ('explore_nav_up', 'explore_nav_down'), 'commits'),
            hint_item(keymap, 'git_toggle_side_by_side', 'split'),
            hint_item(keymap, 'explore_toggle_focus', 'list/diff'),
            hint_item(keymap, 'explore_filter', 'filter'),
            hint_item(keymap, 'explore_files_mode', 'files'),
            hint_item(keymap, 'explore_changes', 'changes'),
            hint_item(keymap, 'git_history', 'back'),
            _panels_hint(keymap),
        )
    if explorer.is_changes_mode:
        return join_hints(
            hint_item(keymap, 'git_toggle_stage', 'stage'),
            hint_group(keymap, ('git_stage_all', 'git_unstage_all'), 'all'),
            hint_item(keymap, 'git_discard', 'discard'),
            hint_item(keymap, 'git_commit', 'commit'),
            hint_item(keymap, 'git_ai_commit_message', 'AI msg'),
            hint_item(keymap, 'git_toggle_side_by_side', 'split'),
            hint_group(keymap, ('git_next_hunk', 'git_prev_hunk'), 'hunks'),
            hint_item(keymap, 'git_toggle_view', 'view'),
            hint_item(keymap, 'git_history', 'history'),
        )
    return join_hints(
        hint_group(keymap, ('explore_nav_up', 'explore_nav_down'), 'navigate'),
        hint_item(keymap, 'explore_new_file', 'new'),
        hint_item(keymap, 'explore_rename', 'rename'),
        hint_item(keymap, 'explore_delete', 'del'),
        hint_item(keymap, 'explore_toggle_focus', 'tree/viewer'),
        hint_item(keymap, 'explore_edit', 'edit'),
        hint_item(keymap, 'explore_filter', 'filter'),
        hint_item(keymap, 'explore_changes', 'changes'),
        hint_item(keymap, 'git_history', 'history'),
        _panels_hint(keymap),
    )


def _discover_footer_hint(ide: IdeService, keymap: Keymap) -> str:
    if ide.discover.library.focus_area == 'chat':
        scroll_keys = '/'.join(
            part
            for part in (
                hint_keys(keymap, ('discover_nav_up', 'discover_nav_down')),
                hint_key(keymap, 'discover_page_up'),
                hint_key(keymap, 'discover_page_down'),
            )
            if part
        )
        return join_hints(
            f'{scroll_keys} scroll' if scroll_keys else '',
            hint_item(keymap, 'discover_open_block', 'block'),
            hint_item(keymap, 'discover_compose', 'compose'),
            hint_group(keymap, ('discover_focus_sidebar', 'discover_toggle_focus'), 'chats'),
            hint_item(keymap, 'discover_new_chat', 'new'),
            _panels_hint(keymap),
        )
    return join_hints(
        hint_group(keymap, ('discover_nav_up', 'discover_nav_down'), 'chats'),
        hint_group(keymap, ('discover_focus_chat', 'discover_toggle_focus'), 'scroll chat'),
        hint_item(keymap, 'discover_compose', 'compose'),
        hint_item(keymap, 'discover_new_chat', 'new'),
        hint_item(keymap, 'discover_filter', 'filter'),
        hint_item(keymap, 'archive_item', 'archive'),
        hint_item(keymap, 'navigate_back', 'back'),
        _panels_hint(keymap),
    )


def _spec_footer_hint(ide: IdeService, keymap: Keymap, *, creating_spec: bool) -> str:
    selected_spec = ide.planning.library.selected_spec
    if creating_spec or (selected_spec is None and ide.planning.library.archived_spec_count == 0):
        return join_hints(
            hint_item(keymap, 'field_commit', 'create'),
            hint_item(keymap, 'field_newline', 'newline'),
            hint_item(keymap, 'field_next_field', 'name'),
            hint_item(keymap, 'field_cancel', 'cancel'),
        )
    if selected_spec is None:
        return join_hints(
            hint_item(keymap, 'spec_new', 'new'),
            hint_item(keymap, 'toggle_archived', 'show archived'),
            _panels_hint(keymap),
        )
    is_executing = selected_spec.is_executing or (
        ide.planning.is_agent_running and selected_spec.status == WorkStatus.IN_PROGRESS
    )
    if ide.workspace.spec_focus_area == 'detail':
        scroll_keys = '/'.join(
            part
            for part in (
                hint_keys(keymap, ('spec_nav_up', 'spec_nav_down')),
                hint_key(keymap, 'spec_page_up'),
                hint_key(keymap, 'spec_page_down'),
            )
            if part
        )
        exec_parts: list[str] = []
        if is_executing:
            exec_parts.append(hint_item(keymap, 'spec_halt', 'halt'))
            exec_parts.append(hint_item(keymap, 'spec_steer', 'steer'))
        elif selected_spec.has_approval_countdown:
            exec_parts.append(hint_item(keymap, 'spec_approve', 'cancel'))
        elif selected_spec.status in (WorkStatus.HALTED, WorkStatus.ERRORED):
            exec_parts.append(hint_item(keymap, 'spec_approve', 'resume'))
        elif selected_spec.can_approve:
            exec_parts.append(hint_item(keymap, 'spec_approve', 'approve'))
        return join_hints(
            f'{scroll_keys} scroll' if scroll_keys else '',
            hint_group(keymap, ('spec_focus_list', 'spec_toggle_focus'), 'specs'),
            *exec_parts,
            hint_item(keymap, 'spec_inspect_deviations', 'dev')
            if selected_spec.all_deviations
            else '',
            hint_item(keymap, 'spec_validate', 'validate')
            if selected_spec.can_validate_criteria
            else '',
            hint_item(keymap, 'spec_questions', 'questions') if selected_spec.questions else '',
            hint_item(keymap, 'spec_add_criterion', 'criterion')
            if selected_spec.can_revise
            else '',
            _panels_hint(keymap),
        )
    nav_part = hint_group(keymap, ('spec_nav_up', 'spec_nav_down'), 'specs')
    detail_part = hint_group(keymap, ('spec_focus_detail', 'spec_toggle_focus'), 'detail')
    move_part = (
        hint_group(keymap, ('promote_plan', 'demote_plan'), 'move')
        if len(ide.planning.library.open_specs) > 1
        else ''
    )
    if is_executing:
        return join_hints(
            nav_part,
            detail_part,
            hint_item(keymap, 'spec_halt', 'halt'),
            hint_item(keymap, 'spec_steer', 'steer'),
            hint_item(keymap, 'spec_inspect_deviations', 'dev')
            if selected_spec.all_deviations
            else '',
            hint_item(keymap, 'spec_new', 'new'),
            hint_item(keymap, 'spec_rename', 'rename'),
            hint_item(keymap, 'archive_item', 'archive'),
            _panels_hint(keymap),
        )
    if selected_spec.has_unanswered_questions:
        return join_hints(
            nav_part,
            detail_part,
            hint_item(keymap, 'spec_questions', 'answer questions'),
            hint_item(keymap, 'spec_ask_questions', 'ask'),
            hint_item(keymap, 'spec_edit_end_state', 'edit'),
            hint_item(keymap, 'spec_rename', 'rename'),
            hint_item(keymap, 'spec_add_criterion', 'criterion'),
            hint_item(keymap, 'archive_item', 'archive'),
            _panels_hint(keymap),
        )
    if selected_spec.can_approve:
        return join_hints(
            nav_part,
            detail_part,
            move_part,
            hint_item(keymap, 'spec_approve', 'approve'),
            hint_item(keymap, 'spec_edit_end_state', 'edit'),
            hint_item(keymap, 'spec_add_criterion', 'criterion'),
            hint_item(keymap, 'spec_new', 'new'),
            hint_item(keymap, 'archive_item', 'archive'),
            _panels_hint(keymap),
        )
    return join_hints(
        nav_part,
        detail_part,
        move_part,
        hint_item(keymap, 'spec_new', 'new'),
        hint_item(keymap, 'spec_edit_end_state', 'edit'),
        hint_item(keymap, 'spec_questions', 'decisions') if selected_spec.questions else '',
        hint_item(keymap, 'spec_inspect_deviations', 'dev') if selected_spec.all_deviations else '',
        hint_item(keymap, 'spec_rename', 'rename'),
        hint_item(keymap, 'archive_item', 'archive'),
        _panels_hint(keymap),
    )
