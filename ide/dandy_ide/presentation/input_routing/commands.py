import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.keymap import (
    EXPLORE_IMAGE_SCOPE,
    EXPLORE_SCOPE,
    GIT_SCOPE,
    GLOBAL_SCOPE,
    KeyChord,
)
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CopySurface,
    HandledClick,
    QuitRequested,
    RoutingOutcome,
    SelectAllSurface,
    ToggleFullScreen,
    ToggleMaximizeWindow,
)
from dandy_ide.presentation.input_routing.overlay_keys import (
    handle_debug_inspector_keys,
    handle_deviation_inspector_keys,
    handle_diagram_inspector_keys,
    handle_question_inspector_keys,
    handle_settings_keys,
    handle_tension_inspector_keys,
)
from dandy_ide.presentation.input_routing.panel_keys import (
    handle_discover_keys,
    handle_explore_keys,
    handle_spec_keys,
)

_REPEATABLE_GLOBAL_COMMANDS: frozenset[str] = frozenset({'promote_plan', 'demote_plan'})
_INSPECTOR_PASSTHROUGH_COMMANDS: frozenset[str] = frozenset(
    {'command_palette', 'command_palette_commands', 'settings', 'keybindings', 'agent_console'}
)


def handle_global_key(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, GLOBAL_SCOPE)
    if command is not None and is_repeat and command not in _REPEATABLE_GLOBAL_COMMANDS:
        return HandledClick()
    if command == 'quit':
        return QuitRequested()
    if command == 'maximize_window':
        return ToggleMaximizeWindow()
    if command == 'toggle_full_screen':
        return ToggleFullScreen()
    if command == 'ui_zoom_in':
        service.zoom_ui_scale(1)
        return HandledClick()
    if command == 'ui_zoom_out':
        service.zoom_ui_scale(-1)
        return HandledClick()
    if command == 'ui_zoom_reset':
        service.reset_ui_scale()
        return HandledClick()
    if command == 'debug_inspector':
        if not is_repeat:
            service.toggle_debug_inspector()
        return HandledClick()
    if service.workspace.debug_inspector is not None:
        return handle_debug_inspector_keys(event, chord, service, is_repeat=is_repeat)
    if command == 'escape':
        return _dismiss(service)
    if (
        service.workspace.inspected_question_id is not None
        and command not in _INSPECTOR_PASSTHROUGH_COMMANDS
    ):
        return handle_question_inspector_keys(event, service, is_repeat=is_repeat)
    if (
        service.workspace.inspected_tension_id is not None
        and command not in _INSPECTOR_PASSTHROUGH_COMMANDS
    ):
        return handle_tension_inspector_keys(event, service, is_repeat=is_repeat)
    if command == 'find_in_file':
        service.explorer_open_find()
        return ActivateField('explore_find', service.explorer.explorer.in_file_search.query)
    if command == 'search_in_files':
        service.open_repo_search()
        return ActivateField('repo_search_query', service.explorer.explorer.repo_search.query)
    if command == 'goto_line':
        service.explorer_open_goto_line()
        return ActivateField('explore_goto_line', '')
    if command == 'command_palette':
        service.open_command_palette()
        return HandledClick()
    if command == 'command_palette_commands':
        service.open_command_palette(category=PaletteCategory.COMMAND)
        return HandledClick()
    if command == 'promote_plan':
        if service.workspace.active_panel == 'spec':
            service.promote_spec()
        return HandledClick()
    if command == 'demote_plan':
        if service.workspace.active_panel == 'spec':
            service.demote_spec()
        return HandledClick()
    if command == 'settings':
        service.toggle_settings()
        return HandledClick()
    if command == 'copy_surface':
        return CopySurface()
    if command == 'select_all_surface':
        return _handle_select_all_surface(service)
    if command == 'keybindings':
        service.toggle_keymap_panel()
        return HandledClick()
    if command == 'terminal':
        service.toggle_terminal()
        return HandledClick()
    if command == 'agent_console':
        service.open_agent_console_in_debug()
        return HandledClick()

    if service.workspace.inspected_deviation_id is not None:
        return handle_deviation_inspector_keys(event, chord, service, is_repeat=is_repeat)
    if service.workspace.inspected_diagram is not None:
        return handle_diagram_inspector_keys(event, chord, service, is_repeat=is_repeat)
    if service.settings.open:
        return handle_settings_keys(event, service, is_repeat=is_repeat)
    if _any_overlay_open(service):
        return None

    active = service.workspace.active_panel
    if active == 'explore' and _explore_mode_claims_chord(chord, service):
        explore_outcome = handle_explore_keys(event, chord, service, is_repeat=is_repeat)
        if explore_outcome is not None:
            return explore_outcome

    nav_outcome = _handle_workspace_navigation_command(command, service, is_repeat=is_repeat)
    if nav_outcome is not None:
        return nav_outcome

    if active == 'explore':
        return handle_explore_keys(event, chord, service, is_repeat=is_repeat)
    if active == 'discover':
        return handle_discover_keys(event, chord, service, is_repeat=is_repeat)
    if active == 'spec':
        return handle_spec_keys(event, chord, service, is_repeat=is_repeat)

    return None


def _explore_mode_claims_chord(chord: KeyChord | None, service: IdeService) -> bool:
    if chord is None:
        return False
    explorer = service.explorer.explorer
    if (
        explorer.focus_area == 'viewer'
        and explorer.is_previewing_image
        and service.keymap.command_for(chord, EXPLORE_IMAGE_SCOPE) is not None
    ):
        return True
    if (explorer.is_changes_mode or explorer.is_history_mode) and (
        service.keymap.command_for(chord, GIT_SCOPE) is not None
    ):
        return True
    return service.keymap.command_for(chord, EXPLORE_SCOPE) == 'explore_nav_left'


def _handle_workspace_navigation_command(
    command: str | None, service: IdeService, *, is_repeat: bool
) -> RoutingOutcome:
    if command == 'panel_explore':
        service.select_panel('explore')
        return HandledClick()
    if command == 'panel_discover':
        service.select_panel('discover')
        return HandledClick()
    if command == 'panel_spec':
        service.select_panel('spec')
        return HandledClick()
    if command == 'panel_prev':
        if not is_repeat:
            service.step_panel(-1)
        return HandledClick()
    if command == 'panel_next':
        if not is_repeat:
            service.step_panel(1)
        return HandledClick()
    if command == 'navigate_back':
        service.navigate_back()
        return HandledClick()
    if command == 'focus_terminal':
        if service.terminal.is_open and not is_repeat:
            service.terminal.focus()
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if command == 'explore_changes':
        service.explorer_toggle_changes()
        return HandledClick()
    if command == 'archive_item':
        service.toggle_archive_selected()
        return ClearField()
    if command == 'toggle_archived':
        service.toggle_show_archived()
        return HandledClick()
    return None


def _handle_select_all_surface(service: IdeService) -> RoutingOutcome:
    if (
        service.workspace.inspected_deviation_id is not None
        or service.workspace.inspected_question_id is not None
        or service.workspace.inspected_tension_id is not None
    ):
        return SelectAllSurface()
    if not _any_overlay_open(service):
        if service.console.console.open and service.console.console.filtered_entries():
            service.console.console.select_all_entries()
            service.emit(FeedbackEvent.SELECT)
            return HandledClick()
        if service.workspace.active_panel == 'explore':
            explorer_state = service.explorer.explorer
            if explorer_state.is_showing_diff:
                explorer_state.select_all_diff_lines()
                service.emit(FeedbackEvent.SELECT)
                return HandledClick()
            if explorer_state.is_reading_markdown:
                return SelectAllSurface()
            if explorer_state.selected_file is not None and not explorer_state.is_previewing_image:
                explorer_state.select_all_viewer_lines()
                service.emit(FeedbackEvent.SELECT)
                return HandledClick()
        if service.workspace.active_panel in ('discover', 'spec'):
            return SelectAllSurface()
    return None


def _any_overlay_open(service: IdeService) -> bool:
    return (
        service.palette.palette.open
        or service.explorer.explorer.repo_search.open
        or service.settings.open
        or service.keymap_open
        or service.workspace.project_dropdown_open
        or service.workspace.branch_dropdown_open
        or service.workspace.connection_dropdown_open
        or service.workspace.system_dropdown_open
        or service.workspace.inspected_deviation_id is not None
        or service.workspace.inspected_question_id is not None
        or service.workspace.inspected_tension_id is not None
        or service.workspace.inspected_diagram is not None
        or service.workspace.debug_inspector is not None
    )


def _dismiss(service: IdeService) -> RoutingOutcome:
    if service.workspace.debug_inspector is not None:
        service.close_debug_inspector()
        return HandledClick()
    if service.palette.palette.open:
        service.close_command_palette()
        return HandledClick()
    if service.explorer.explorer.repo_search.open:
        service.close_repo_search()
        return ClearField()
    if service.workspace.inspected_deviation_id is not None:
        service.close_deviation_inspector()
        return HandledClick()
    if service.workspace.inspected_question_id is not None:
        service.close_question_inspector()
        return HandledClick()
    if service.workspace.inspected_tension_id is not None:
        service.close_tension_inspector()
        return HandledClick()
    if service.workspace.inspected_diagram is not None:
        service.close_diagram_inspector()
        return HandledClick()
    if service.keymap.capturing is not None:
        service.cancel_rebind()
        return HandledClick()
    if service.workspace.project_dropdown_open:
        if service.workspace.project_reset_confirming:
            service.cancel_workspace_reset()
        else:
            service.close_project_dropdown()
        return HandledClick()
    if service.workspace.branch_dropdown_open:
        git_changes = service.explorer.explorer.git_changes
        if git_changes.pending_stash_switch_branch is not None:
            service.git_cancel_stash_switch()
        elif git_changes.pending_delete_branch is not None:
            git_changes.pending_delete_branch = None
            service.emit(FeedbackEvent.NAVIGATE)
        elif git_changes.pending_drop_stash is not None:
            git_changes.pending_drop_stash = None
            service.emit(FeedbackEvent.NAVIGATE)
        else:
            service.close_branch_dropdown()
        return HandledClick()
    if service.workspace.connection_dropdown_open:
        service.workspace_service.close_connection_dropdown()
        service.emit(FeedbackEvent.CLOSE_OVERLAY)
        return HandledClick()
    if service.workspace.system_dropdown_open:
        service.workspace_service.close_system_dropdown()
        service.emit(FeedbackEvent.CLOSE_OVERLAY)
        return HandledClick()
    if service.settings.open:
        if service.settings.open_dropdown is not None:
            service.close_setting_dropdown()
            return HandledClick()
        if len(service.settings.menu) > 1:
            service.settings.leave()
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        service.close_settings()
        return HandledClick()
    if service.workspace.pending_spec_rollback_id is not None:
        service.cancel_spec_rollback()
        return HandledClick()
    if service.terminal.is_open:
        if service.terminal.workspace.search.open:
            service.terminal.close_search()
            return ClearField()
        if service.terminal.drawer.profile_menu_open:
            service.terminal.drawer.profile_menu_open = False
            return HandledClick()
        service.toggle_terminal(open_state=False)
        return HandledClick()
    if service.console.console.open:
        if service.console.console.has_selection:
            service.console.console.clear_selection()
            return HandledClick()
        service.toggle_agent_console(open_state=False)
        return HandledClick()
    if service.explorer.explorer.in_file_search.open:
        service.explorer_close_find()
        return ClearField()
    if service.explorer.explorer.goto_line.open:
        service.explorer_close_goto_line()
        return ClearField()
    if service.explorer.explorer.file_action_mode is not None:
        service.explorer_cancel_file_action()
        return ClearField()
    if service.explorer.explorer.pending_delete_path is not None:
        service.explorer_cancel_delete_entry()
        return HandledClick()
    if service.explorer.explorer.has_diff_selection:
        service.explorer.explorer.clear_diff_selection()
        return HandledClick()
    if service.explorer.explorer.selected_line_range is not None:
        service.explorer.explorer.clear_viewer_selection()
        return HandledClick()
    if service.explorer.explorer.peeked_gutter_hunk_line is not None:
        service.explorer_close_gutter_peek()
        return HandledClick()
    git_changes = service.explorer.explorer.git_changes
    if (
        git_changes.pending_discard_key is not None
        or git_changes.pending_discard_hunk is not None
        or git_changes.pending_undo_commit
    ):
        service.git_cancel_discard()
        return HandledClick()
    if service.explorer.explorer.active_search_query:
        service.explorer.clear_search()
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if (
        service.workspace.active_panel == 'discover'
        and service.discover.library.focus_area == 'chat'
    ):
        service.discover.set_focus_area('sidebar')
        service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if service.workspace.active_panel == 'spec':
        if service.workspace.spec_steering_open:
            service.workspace.spec_steering_open = False
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        if service.workspace.spec_focus_area == 'detail':
            service.set_spec_focus_area('list')
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
    return HandledClick()
