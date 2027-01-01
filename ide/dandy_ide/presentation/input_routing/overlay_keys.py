import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import (
    DEBUG_SCOPE,
    DEVIATION_SCOPE,
    DIAGRAM_SCOPE,
    GLOBAL_SCOPE,
    KeyChord,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    CopyText,
    HandledClick,
    RoutingOutcome,
    ScrollActiveView,
)


def handle_debug_inspector_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    state = service.workspace.debug_inspector
    if state is None:
        return None
    if service.keymap.command_for(chord, GLOBAL_SCOPE) == 'escape' or event.key == pygame.K_ESCAPE:
        if not is_repeat:
            service.close_debug_inspector()
        return HandledClick()
    command = service.keymap.command_for(chord, DEBUG_SCOPE)
    if command == 'debug_next_tab':
        if not is_repeat:
            service.diagnostics.step_tab(1)
        return HandledClick()
    if command == 'debug_prev_tab':
        if not is_repeat:
            service.diagnostics.step_tab(-1)
        return HandledClick()
    if command == 'debug_filter':
        if not is_repeat:
            return ActivateField('debug_search', state.search_query)
        return HandledClick()
    if command == 'debug_refresh':
        if not is_repeat:
            service.diagnostics.refresh()
            state.set_notice('Refreshed diagnostics')
        return HandledClick()
    if command == 'debug_pause':
        if not is_repeat:
            service.diagnostics.toggle_paused()
        return HandledClick()
    if command == 'debug_copy_report':
        if not is_repeat:
            report = service.diagnostics.report_markdown()
            if report:
                return CopyText(report, 'Copied diagnostics report')
        return HandledClick()
    if command == 'debug_export':
        if not is_repeat:
            exported = service.diagnostics.export_bundle()
            if exported is not None:
                return CopyText(str(exported), f'Exported {exported.name} (path copied)')
        return HandledClick()
    if command == 'debug_capture_stacks':
        if not is_repeat:
            service.diagnostics.capture_thread_stacks()
        return HandledClick()
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return HandledClick()
    shift = bool(event.mod & pygame.KMOD_SHIFT)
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
    return HandledClick()


def handle_deviation_inspector_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, DEVIATION_SCOPE)
    if command == 'deviation_explain':
        if not is_repeat:
            service.explain_inspected_deviation()
        return HandledClick()
    if command == 'deviation_plan_fix':
        if not is_repeat:
            service.plan_inspected_deviation_fix()
        return HandledClick()
    if command == 'deviation_prev':
        service.step_inspected_deviation(-1)
        return HandledClick()
    if command == 'deviation_next':
        service.step_inspected_deviation(1)
        return HandledClick()
    if command == 'deviation_acknowledge':
        if not is_repeat:
            service.toggle_inspected_deviation_acknowledged(advance=True)
        return HandledClick()
    if command == 'deviation_unacknowledge':
        if not is_repeat:
            service.unacknowledge_inspected_deviation()
        return HandledClick()
    if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
        return None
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
    return HandledClick()


def handle_diagram_inspector_keys(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, DIAGRAM_SCOPE)
    if command == 'diagram_prev':
        service.step_diagram_inspector(-1)
        return HandledClick()
    if command == 'diagram_next':
        service.step_diagram_inspector(1)
        return HandledClick()
    if command == 'diagram_zoom_in':
        service.zoom_diagram_inspector(0.25)
        return HandledClick()
    if command == 'diagram_zoom_out':
        service.zoom_diagram_inspector(-0.25)
        return HandledClick()
    if command == 'diagram_zoom_reset':
        if not is_repeat:
            service.reset_diagram_inspector_zoom()
        return HandledClick()
    if command == 'diagram_toggle_source':
        if not is_repeat:
            service.toggle_diagram_inspector_source()
        return HandledClick()
    alt = bool(event.mod & pygame.KMOD_ALT)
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
    return HandledClick()


def handle_question_inspector_keys(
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


def handle_tension_inspector_keys(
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


def handle_settings_keys(
    event: pygame.event.Event, service: IdeService, *, is_repeat: bool = False
) -> RoutingOutcome:
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    meta = bool(event.mod & pygame.KMOD_META)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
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
    focused_key = service.settings.focused_key
    if focused_key is not None and not service.settings.is_group(focused_key):
        linked_command = service.settings.chord_command(focused_key)
        if linked_command is not None and not is_repeat:
            if event.key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS, pygame.K_a):
                service.begin_add_rebind(linked_command)
                return HandledClick()
            if event.key == pygame.K_DELETE:
                if shift:
                    service.unbind_keybinding(linked_command)
                else:
                    service.remove_last_keybinding(linked_command)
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
