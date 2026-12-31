import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.keymap import GLOBAL_SCOPE, KeyChord
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.presentation.input_routing.panel_keys import (
    handle_discover_keys,
    handle_explore_keys,
    handle_spec_keys,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CopySurface,
    CopyText,
    HandledClick,
    QuitRequested,
    RoutingOutcome,
    ScrollActiveView,
    SelectAllSurface,
    ToggleFullScreen,
    ToggleMaximizeWindow,
)

_REPEATABLE_GLOBAL_COMMANDS: frozenset[str] = frozenset({'promote_plan', 'demote_plan'})
_PANEL_HOTKEY_FORBIDDEN_MODS: int = (
    pygame.KMOD_CTRL
    | pygame.KMOD_ALT
    | pygame.KMOD_SHIFT
    | pygame.KMOD_META
    | getattr(pygame, 'KMOD_GUI', 0)
    | getattr(pygame, 'KMOD_MODE', 0)
)
_PANEL_LETTER_HOTKEYS: dict[int, str] = {
    pygame.K_e: 'explore',
    pygame.K_d: 'discover',
    pygame.K_s: 'spec',
}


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
    if command is None and not is_repeat:
        ctrl_only = bool(event.mod & pygame.KMOD_CTRL) and not bool(event.mod & pygame.KMOD_ALT)
        if ctrl_only and event.key in (pygame.K_KP_PLUS, pygame.K_PLUS):
            service.zoom_ui_scale(1)
            return HandledClick()
        if ctrl_only and bool(event.mod & pygame.KMOD_SHIFT) and event.key == pygame.K_EQUALS:
            service.zoom_ui_scale(1)
            return HandledClick()
        if ctrl_only and event.key == pygame.K_KP_MINUS:
            service.zoom_ui_scale(-1)
            return HandledClick()
        if ctrl_only and event.key == pygame.K_KP0:
            service.reset_ui_scale()
            return HandledClick()
    if command == 'debug_inspector':
        if not is_repeat:
            service.toggle_debug_inspector()
        return HandledClick()
    if service.workspace.debug_inspector is not None:
        return handle_debug_inspector_keys(event, service, is_repeat=is_repeat)
    if command == 'escape':
        return _dismiss(service)
    if service.workspace.inspected_question_id is not None and command not in (
        'command_palette',
        'command_palette_commands',
        'settings',
        'keybindings',
        'agent_console',
    ):
        return _handle_question_inspector_keys(event, service, is_repeat=is_repeat)
    if service.workspace.inspected_tension_id is not None and command not in (
        'command_palette',
        'command_palette_commands',
        'settings',
        'keybindings',
        'agent_console',
    ):
        return _handle_tension_inspector_keys(event, service, is_repeat=is_repeat)
    if command == 'panel_explore':
        explorer = service.explorer.explorer
        if (
            service.workspace.active_panel == 'explore'
            and not _any_overlay_open(service)
            and explorer.focus_area == 'viewer'
            and explorer.is_previewing_image
            and event.key in (pygame.K_1, pygame.K_KP1)
        ):
            service.explorer_reset_image_zoom(fit=False)
            return HandledClick()
        service.select_panel('explore')
        return HandledClick()
    if command == 'panel_discover':
        service.select_panel('discover')
        return HandledClick()
    if command == 'panel_spec':
        service.select_panel('spec')
        return HandledClick()
    if command == 'navigate_back':
        if _any_overlay_open(service):
            return HandledClick()
        service.navigate_back()
        return HandledClick()
    if command == 'explore_changes':
        if not _any_overlay_open(service):
            service.explorer_toggle_changes()
        return HandledClick()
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
    if command == 'archive_item':
        if not _any_overlay_open(service):
            service.toggle_archive_selected()
        return ClearField()
    if command == 'toggle_archived':
        if not _any_overlay_open(service):
            service.toggle_show_archived()
        return HandledClick()
    if command == 'settings':
        service.toggle_settings()
        return HandledClick()
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if ctrl and not alt and not shift and event.key == pygame.K_c:
        return CopySurface()
    if ctrl and not alt and not shift and event.key == pygame.K_a:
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
                if (
                    explorer_state.selected_file is not None
                    and not explorer_state.is_previewing_image
                ):
                    explorer_state.select_all_viewer_lines()
                    service.emit(FeedbackEvent.SELECT)
                    return HandledClick()
            if service.workspace.active_panel in ('discover', 'spec'):
                return SelectAllSurface()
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
        return _handle_deviation_inspector_keys(event, service, is_repeat=is_repeat)

    if service.workspace.inspected_diagram is not None:
        return _handle_diagram_inspector_keys(event, service, is_repeat=is_repeat)

    if service.settings.open:
        return _handle_settings_keys(event, service, is_repeat=is_repeat)

    if _any_overlay_open(service):
        return None

    if not (event.mod & _PANEL_HOTKEY_FORBIDDEN_MODS) and event.key in _PANEL_LETTER_HOTKEYS:
        if is_repeat:
            return HandledClick()
        service.select_panel(_PANEL_LETTER_HOTKEYS[event.key])
        return HandledClick()

    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if alt and not ctrl and not shift and event.key == pygame.K_DOWN and service.terminal.is_open:
        if not is_repeat:
            service.terminal.focus()
            service.emit(FeedbackEvent.NAVIGATE)
        return HandledClick()
    if (alt and not ctrl and not shift and event.key == pygame.K_LEFT) or (
        not ctrl and not alt and event.key == pygame.K_LEFTBRACKET
    ):
        if is_repeat:
            return HandledClick()
        service.step_panel(-1)
        return HandledClick()
    if (alt and not ctrl and not shift and event.key == pygame.K_RIGHT) or (
        not ctrl and not alt and event.key == pygame.K_RIGHTBRACKET
    ):
        if is_repeat:
            return HandledClick()
        service.step_panel(1)
        return HandledClick()

    active = service.workspace.active_panel
    if active == 'explore':
        return handle_explore_keys(event, service, is_repeat=is_repeat)
    if active == 'discover':
        return handle_discover_keys(event, service, is_repeat=is_repeat)
    if active == 'spec':
        return handle_spec_keys(event, service, is_repeat=is_repeat)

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


def handle_debug_inspector_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    state = service.workspace.debug_inspector
    if state is None:
        return None
    if event.key == pygame.K_ESCAPE:
        if not is_repeat:
            service.close_debug_inspector()
        return HandledClick()
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return HandledClick()
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if event.key == pygame.K_TAB:
        if not is_repeat:
            service.diagnostics.step_tab(-1 if shift else 1)
        return HandledClick()
    if not shift and pygame.K_1 <= event.key <= pygame.K_7:
        if not is_repeat:
            from dandy_ide.domain.diagnostics.models import DEBUG_TAB_IDS

            tab_index = event.key - pygame.K_1
            if tab_index < len(DEBUG_TAB_IDS):
                service.diagnostics.select_tab(DEBUG_TAB_IDS[tab_index])
        return HandledClick()
    if event.key in (pygame.K_UP, pygame.K_k):
        service.diagnostics.step_selection(-1)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.diagnostics.step_selection(1)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        if shift:
            service.diagnostics.scroll_detail(-180.0)
        else:
            service.diagnostics.scroll_list(-180.0)
        return HandledClick()
    if event.key == pygame.K_PAGEDOWN:
        if shift:
            service.diagnostics.scroll_detail(180.0)
        else:
            service.diagnostics.scroll_list(180.0)
        return HandledClick()
    if event.key == pygame.K_HOME and not is_repeat:
        service.diagnostics.select_row(0)
        state.list_scroll = 0.0
        return HandledClick()
    if event.key == pygame.K_END and not is_repeat:
        rows = state.filtered_rows()
        if rows:
            service.diagnostics.select_row(len(rows) - 1)
            state.list_scroll = state.max_list_scroll
        return HandledClick()
    if event.key == pygame.K_SLASH and not shift and not is_repeat:
        return ActivateField('debug_search', state.search_query)
    if event.key == pygame.K_r and not shift and not is_repeat:
        service.diagnostics.refresh()
        state.set_notice('Refreshed diagnostics')
        return HandledClick()
    if event.key == pygame.K_p and not shift and not is_repeat:
        service.diagnostics.toggle_paused()
        return HandledClick()
    if event.key == pygame.K_c and not shift and not is_repeat:
        report = service.diagnostics.report_markdown()
        if report:
            return CopyText(report, 'Copied diagnostics report')
        return HandledClick()
    if event.key == pygame.K_e and not shift and not is_repeat:
        exported = service.diagnostics.export_bundle()
        if exported is not None:
            return CopyText(str(exported), f'Exported {exported.name} (path copied)')
        return HandledClick()
    if event.key == pygame.K_s and not shift and not is_repeat:
        service.diagnostics.capture_thread_stacks()
        return HandledClick()
    return HandledClick()


def _handle_deviation_inspector_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if event.key == pygame.K_e and not shift:
        if not is_repeat:
            service.explain_inspected_deviation()
        return HandledClick()
    if event.key == pygame.K_p and shift:
        if not is_repeat:
            service.plan_inspected_deviation_fix()
        return HandledClick()
    if event.key in (pygame.K_UP, pygame.K_k):
        service.scroll_deviation_inspector(-2)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.scroll_deviation_inspector(2)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('deviation_inspector', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('deviation_inspector', page_delta=1.0)
    if event.key == pygame.K_HOME:
        if not is_repeat:
            service.workspace.deviation_inspector_scroll = 0
        return HandledClick()
    if event.key in (pygame.K_LEFT, pygame.K_h, pygame.K_LEFTBRACKET):
        service.step_inspected_deviation(-1)
        return HandledClick()
    if event.key in (pygame.K_RIGHT, pygame.K_l, pygame.K_RIGHTBRACKET):
        service.step_inspected_deviation(1)
        return HandledClick()
    if event.key in (pygame.K_a, pygame.K_RETURN, pygame.K_KP_ENTER):
        if not is_repeat:
            service.toggle_inspected_deviation_acknowledged(advance=True)
        return HandledClick()
    if event.key == pygame.K_u:
        if not is_repeat:
            service.unacknowledge_inspected_deviation()
        return HandledClick()
    return HandledClick()


def _handle_diagram_inspector_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    alt = bool(event.mod & pygame.KMOD_ALT)
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    if alt and not ctrl:
        if event.key == pygame.K_LEFT:
            service.step_diagram_inspector(-1)
            return HandledClick()
        if event.key == pygame.K_RIGHT:
            service.step_diagram_inspector(1)
            return HandledClick()
        return HandledClick()
    if alt:
        return None
    step = 56.0
    if event.key in (pygame.K_UP, pygame.K_k):
        service.pan_diagram_inspector(0.0, -step)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.pan_diagram_inspector(0.0, step)
        return HandledClick()
    if event.key in (pygame.K_LEFT, pygame.K_h):
        service.pan_diagram_inspector(-step, 0.0)
        return HandledClick()
    if event.key in (pygame.K_RIGHT, pygame.K_l):
        service.pan_diagram_inspector(step, 0.0)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('diagram_inspector', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('diagram_inspector', page_delta=1.0)
    if event.key == pygame.K_HOME:
        if not is_repeat and service.workspace.inspected_diagram is not None:
            service.workspace.inspected_diagram.scroll_x = 0.0
            service.workspace.inspected_diagram.scroll_y = 0.0
        return HandledClick()
    if event.key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
        service.zoom_diagram_inspector(0.25)
        return HandledClick()
    if event.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
        service.zoom_diagram_inspector(-0.25)
        return HandledClick()
    if event.key in (pygame.K_0, pygame.K_KP0):
        if not is_repeat:
            service.reset_diagram_inspector_zoom()
        return HandledClick()
    if event.key == pygame.K_s and not ctrl:
        if not is_repeat:
            service.toggle_diagram_inspector_source()
        return HandledClick()
    return HandledClick()


def _handle_question_inspector_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
    context = service.inspected_question_context()
    if context is None:
        return HandledClick()

    if event.key in (pygame.K_UP, pygame.K_k):
        service.scroll_question_inspector(-2)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.scroll_question_inspector(2)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('question_inspector', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('question_inspector', page_delta=1.0)
    if event.key == pygame.K_HOME:
        if not is_repeat:
            service.workspace.question_inspector_scroll = 0
        return HandledClick()
    if event.key in (pygame.K_LEFT, pygame.K_LEFTBRACKET):
        service.step_inspected_question(-1)
        return HandledClick()
    if event.key in (pygame.K_RIGHT, pygame.K_RIGHTBRACKET):
        service.step_inspected_question(1)
        return HandledClick()
    if event.key in (pygame.K_TAB, pygame.K_RETURN, pygame.K_KP_ENTER):
        if not is_repeat:
            return ActivateField('question_answer', '')
        return HandledClick()
    character = getattr(event, 'unicode', '')
    if character and character.isprintable():
        return ActivateField('question_answer', character)
    return HandledClick()


def _handle_tension_inspector_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
    if service.inspected_tension_context() is None:
        return HandledClick()
    if event.key in (pygame.K_UP, pygame.K_k):
        service.scroll_tension_inspector(-2)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.scroll_tension_inspector(2)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('tension_inspector', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('tension_inspector', page_delta=1.0)
    if event.key == pygame.K_HOME:
        if not is_repeat:
            service.workspace.tension_inspector_scroll = 0
        return HandledClick()
    if event.key in (pygame.K_LEFT, pygame.K_LEFTBRACKET):
        service.step_inspected_tension(-1)
        return HandledClick()
    if event.key in (pygame.K_RIGHT, pygame.K_RIGHTBRACKET):
        service.step_inspected_tension(1)
        return HandledClick()
    return HandledClick()


def _handle_settings_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    meta = bool(event.mod & pygame.KMOD_META)
    if ctrl or alt or meta:
        return HandledClick()

    if service.settings.open_dropdown is not None:
        return _handle_settings_dropdown_keys(event, service, is_repeat=is_repeat)

    if event.key == pygame.K_TAB and not is_repeat:
        service.settings_toggle_focus_area()
        return HandledClick()

    if service.settings.focus_area == 'categories':
        if event.key in (pygame.K_UP, pygame.K_k):
            service.settings_step_category(-1)
            return HandledClick()
        if event.key in (pygame.K_DOWN, pygame.K_j):
            service.settings_step_category(1)
            return HandledClick()
        if event.key in (pygame.K_RIGHT, pygame.K_l) and not is_repeat:
            service.settings_focus_rows()
            return HandledClick()
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and not is_repeat:
            service.settings_activate_focused()
            return HandledClick()
        return HandledClick()

    if event.key in (pygame.K_UP, pygame.K_k):
        service.settings_step_row(-1)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.settings_step_row(1)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('settings_rows', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('settings_rows', page_delta=1.0)
    if event.key == pygame.K_HOME:
        service.settings_jump_row(to_end=False)
        return HandledClick()
    if event.key == pygame.K_END:
        service.settings_jump_row(to_end=True)
        return HandledClick()
    if event.key == pygame.K_BACKSPACE and not is_repeat:
        service.settings_focus_categories()
        return HandledClick()
    if event.key in (pygame.K_LEFT, pygame.K_h):
        if not service.settings_adjust_focused(-1) and not is_repeat:
            service.settings_focus_categories()
        return HandledClick()
    if event.key in (pygame.K_RIGHT, pygame.K_l):
        service.settings_adjust_focused(1)
        return HandledClick()
    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and not is_repeat:
        service.settings_activate_focused()
        return HandledClick()
    if event.key == pygame.K_p and not is_repeat:
        service.settings_preview_focused()
        return HandledClick()
    return HandledClick()


def _handle_settings_dropdown_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    if event.key in (pygame.K_UP, pygame.K_k):
        service.settings_step_dropdown(-1)
        return HandledClick()
    if event.key in (pygame.K_DOWN, pygame.K_j):
        service.settings_step_dropdown(1)
        return HandledClick()
    if event.key == pygame.K_PAGEUP:
        return ScrollActiveView('settings_dropdown', page_delta=-1.0)
    if event.key == pygame.K_PAGEDOWN:
        return ScrollActiveView('settings_dropdown', page_delta=1.0)
    if event.key == pygame.K_HOME:
        service.settings_jump_dropdown(to_end=False)
        return HandledClick()
    if event.key == pygame.K_END:
        service.settings_jump_dropdown(to_end=True)
        return HandledClick()
    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and not is_repeat:
        service.settings_activate_focused()
        return HandledClick()
    return HandledClick()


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
