import webbrowser

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.keymap import GLOBAL_SCOPE, KeyChord
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.domain.repositories import Clipboard
from dandy_ide.domain.terminal.key_encoder import encode_key_input, encode_mouse_event
from dandy_ide.domain.terminal.links import link_at_column
from dandy_ide.domain.terminal.screen import MouseTrackingMode
from dandy_ide.domain.terminal.session import HoveredTerminalLink, TerminalPane
from dandy_ide.infrastructure.key_input import event_key_name
from dandy_ide.infrastructure.workspace_renderer.geometry import SceneLayout, TerminalPaneGeometry
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    HandledClick,
    QuitRequested,
    RoutingOutcome,
    StartConsoleSplitterDrag,
    StartTerminalDividerDrag,
    StartTerminalSelectionDrag,
)


def pane_cell_at(
    position: tuple[int, int], pane_geom: TerminalPaneGeometry, pane: TerminalPane
) -> tuple[int, int, int]:
    """Return (viewport_row, column, absolute_line) clamped to the pane grid."""
    text_rect = pane_geom['text_rect']
    cell_w = max(1, pane_geom['cell_width'])
    cell_h = max(1, pane_geom['cell_height'])
    col = max(0, min(pane.screen.columns - 1, (position[0] - text_rect.left) // cell_w))
    row = max(0, min(pane.screen.rows - 1, (position[1] - text_rect.top) // cell_h))
    first_abs, _visible = pane.screen.visible_rows(pane.scroll_offset)
    return row, col, first_abs + row


def _mouse_button_index(pygame_button: int) -> int:
    if pygame_button == 1:
        return 0
    if pygame_button == 2:
        return 1
    if pygame_button == 3:
        return 2
    return 0


def handle_terminal_key(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    clipboard: Clipboard,
    typed_character: str | None = None,
    is_repeat: bool = False,
) -> tuple[RoutingOutcome, str]:
    """Handle KEYDOWN when the bottom Terminal has keyboard focus.

    Returns ``(outcome, emitted_text)`` so WorkspaceApp can deduplicate the
    follow-up SDL2 TEXTINPUT event for printable keys.
    """
    global_command = service.keymap.command_for(chord, GLOBAL_SCOPE)
    if global_command == 'terminal':
        if not is_repeat:
            service.toggle_terminal()
        return HandledClick(), ''
    if global_command == 'quit':
        return QuitRequested(), ''
    if global_command == 'command_palette_commands':
        if not is_repeat:
            service.terminal.blur()
            service.open_command_palette(category=PaletteCategory.COMMAND)
        return HandledClick(), ''

    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    pane = service.terminal.active_pane

    # IDE escape hatches inside focused terminal
    if ctrl and shift and not alt:
        if event.key == pygame.K_c:
            if not is_repeat and pane is not None and pane.has_selection:
                selected = pane.selected_text()
                if selected:
                    clipboard.set_text(selected)
                    service.emit(FeedbackEvent.SELECT)
                    service.show_notice('Copied terminal selection')
            return HandledClick(), ''
        if event.key == pygame.K_v:
            pasted = clipboard.get_text()
            if pasted:
                service.terminal.paste_text(pasted)
            return HandledClick(), ''
        if event.key == pygame.K_t:
            if not is_repeat:
                service.terminal.new_tab()
                service.emit(FeedbackEvent.CREATE)
            return HandledClick(), ''
        if event.key == pygame.K_w:
            if not is_repeat:
                service.terminal.close_pane()
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick(), ''
        if event.key == pygame.K_BACKSLASH:
            if not is_repeat and service.terminal.split_active_pane() is not None:
                service.emit(FeedbackEvent.CREATE)
            return HandledClick(), ''
        if event.key == pygame.K_f:
            if not is_repeat:
                service.terminal.open_search()
                return ActivateField('terminal_search', service.terminal.workspace.search.query), ''
            return HandledClick(), ''
        if event.key == pygame.K_m:
            if not is_repeat:
                service.toggle_terminal_maximized()
            return HandledClick(), ''

    if alt and not ctrl and not shift:
        if event.key == pygame.K_f:
            if not is_repeat:
                service.terminal.open_search()
                return ActivateField('terminal_search', service.terminal.workspace.search.query), ''
            return HandledClick(), ''
        if event.key == pygame.K_UP:
            if not is_repeat:
                service.terminal.blur()
                if service.settings.animations:
                    service.workspace.focus_pulse.trigger(service.workspace.active_panel)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick(), ''
        if event.key == pygame.K_DOWN:
            return HandledClick(), ''
        if event.key == pygame.K_BACKSLASH:
            if not is_repeat and service.terminal.split_active_pane() is not None:
                service.emit(FeedbackEvent.CREATE)
            return HandledClick(), ''
        if event.key == pygame.K_LEFT:
            if not is_repeat:
                if not service.terminal.step_pane(-1):
                    service.terminal.step_tab(-1)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick(), ''
        if event.key == pygame.K_RIGHT:
            if not is_repeat:
                if not service.terminal.step_pane(1):
                    service.terminal.step_tab(1)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick(), ''

    if shift and not ctrl and not alt and pane is not None:
        if event.key == pygame.K_PAGEUP:
            pane.scroll_lines(max(1, pane.screen.rows // 2))
            return HandledClick(), ''
        if event.key == pygame.K_PAGEDOWN:
            pane.scroll_lines(-max(1, pane.screen.rows // 2))
            return HandledClick(), ''

    if pane is None:
        return HandledClick(), ''

    if pane.exited and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and not ctrl and not alt:
        if not is_repeat:
            service.terminal.restart_pane(pane.pane_id)
            service.emit(FeedbackEvent.CREATE)
        return HandledClick(), ''

    key_name = event_key_name(event.key)
    raw_text = (
        typed_character if typed_character is not None else (getattr(event, 'unicode', '') or '')
    )
    if ctrl:
        raw_text = ''
    encoded = encode_key_input(
        key_name, text=raw_text, control=ctrl, alt=alt, shift=shift, modes=pane.screen.modes
    )
    if encoded:
        service.terminal.send_bytes(encoded, pane_id=pane.pane_id)
        if raw_text and raw_text.isprintable() and not ctrl and not alt:
            return HandledClick(), raw_text
    return HandledClick(), ''


def handle_click(
    position: tuple[int, int],
    rects: SceneLayout,
    service: IdeService,
    *,
    button: int = 1,
    mods: int = 0,
    click_count: int = 1,
) -> RoutingOutcome:
    widgets = rects['terminal']

    # Profile menu popover (may extend above terminal_rect)
    profile_menu = widgets['profile_menu']
    if profile_menu is not None:
        if profile_menu.collidepoint(position):
            for profile_id, _title, row_rect in widgets['profile_rows']:
                if row_rect.collidepoint(position):
                    service.terminal.new_tab(profile_id=profile_id)
                    service.terminal.focus()
                    service.emit(FeedbackEvent.CREATE)
                    return HandledClick()
            return HandledClick()
        service.terminal.drawer.profile_menu_open = False

    splitter = widgets['splitter']
    if (
        button == 1
        and widgets['expanded']
        and splitter is not None
        and splitter.collidepoint(position)
    ):
        return StartConsoleSplitterDrag()

    if not widgets['rect'].collidepoint(position):
        if service.terminal.is_focused:
            service.terminal.blur()
        return None

    if button == 1 and widgets['halt'] is not None and widgets['halt'].collidepoint(position):
        service.halt_agent()
        return HandledClick()

    if button == 1 and widgets['resume'] is not None and widgets['resume'].collidepoint(position):
        service.resume_agent()
        return HandledClick()

    if not widgets['expanded'] or not service.terminal.is_open:
        if button == 1:
            service.toggle_terminal(open_state=True)
        return HandledClick()

    if button == 1:
        # Expanded header controls
        for tab_id, _title, tab_rect, close_rect in widgets['tabs']:
            if close_rect.collidepoint(position):
                service.terminal.close_tab(tab_id)
                service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()
            if tab_rect.collidepoint(position):
                service.terminal.select_tab(tab_id)
                service.terminal.focus()
                service.emit(FeedbackEvent.SELECT)
                return HandledClick()

        if widgets['new_tab'] is not None and widgets['new_tab'].collidepoint(position):
            service.terminal.new_tab()
            service.terminal.focus()
            service.emit(FeedbackEvent.CREATE)
            return HandledClick()

        if widgets['profile_button'] is not None and widgets['profile_button'].collidepoint(
            position
        ):
            service.terminal.drawer.profile_menu_open = (
                not service.terminal.drawer.profile_menu_open
            )
            service.emit(FeedbackEvent.SELECT)
            return HandledClick()

        if widgets['split_button'] is not None and widgets['split_button'].collidepoint(position):
            if service.terminal.split_active_pane() is not None:
                service.terminal.focus()
                service.emit(FeedbackEvent.CREATE)
            return HandledClick()

        if widgets['search_button'] is not None and widgets['search_button'].collidepoint(position):
            if service.terminal.workspace.search.open:
                service.terminal.close_search()
                service.terminal.focus()
                return ClearField()
            service.terminal.open_search()
            return ActivateField('terminal_search', service.terminal.workspace.search.query)

        if widgets['header'].collidepoint(position):
            service.toggle_terminal(open_state=False)
            return HandledClick()

        # Search bar controls
        if widgets['search_bar'] is not None and widgets['search_bar'].collidepoint(position):
            if widgets['search_input'] is not None and widgets['search_input'].collidepoint(
                position
            ):
                return ActivateField('terminal_search', service.terminal.workspace.search.query)
            if widgets['search_case'] is not None and widgets['search_case'].collidepoint(position):
                service.terminal.toggle_search_case_sensitive()
                service.emit(FeedbackEvent.SELECT)
                return HandledClick()
            if widgets['search_prev'] is not None and widgets['search_prev'].collidepoint(position):
                service.terminal.step_search(-1)
                return HandledClick()
            if widgets['search_next'] is not None and widgets['search_next'].collidepoint(position):
                service.terminal.step_search(1)
                return HandledClick()
            if widgets['search_close'] is not None and widgets['search_close'].collidepoint(
                position
            ):
                service.terminal.close_search()
                service.terminal.focus()
                return ClearField()
            return HandledClick()

        # Split dividers
        for div_index, div_rect in widgets['dividers']:
            if div_rect.collidepoint(position):
                return StartTerminalDividerDrag(divider_index=div_index)

    # Panes
    active_tab = service.terminal.active_tab
    if active_tab is None:
        return HandledClick()
    pane_by_id = {pane.pane_id: pane for pane in active_tab.panes}

    for pane_geom in widgets['panes']:
        if not pane_geom['rect'].collidepoint(position):
            continue
        pane_id = pane_geom['pane_id']
        pane = pane_by_id.get(pane_id)
        if pane is None:
            continue

        if (
            button == 1
            and pane_geom['close_button'] is not None
            and pane_geom['close_button'].collidepoint(position)
        ):
            service.terminal.close_pane(pane_id)
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()

        if (
            button == 1
            and pane_geom['restart_button'] is not None
            and pane_geom['restart_button'].collidepoint(position)
        ):
            service.terminal.restart_pane(pane_id)
            service.terminal.focus()
            service.emit(FeedbackEvent.CREATE)
            return HandledClick()

        service.terminal.select_pane(pane_id)
        service.terminal.focus()

        row, col, abs_line = pane_cell_at(position, pane_geom, pane)
        ctrl = bool(mods & pygame.KMOD_CTRL)
        alt = bool(mods & pygame.KMOD_ALT)
        shift = bool(mods & pygame.KMOD_SHIFT)

        # Ctrl+Click opens file links in Explore or URLs in browser
        if button == 1 and ctrl:
            row_obj = pane.screen.row_at_absolute(abs_line)
            if row_obj is not None:
                found = link_at_column(
                    row_obj, col, project_root=service.project.root, cwd=pane.cwd
                )
                if found is not None:
                    if found.target_path is not None:
                        service.open_terminal_link(found.target_path, line_number=found.line_number)
                        return ClearField()
                    if found.url and found.url.startswith(('http://', 'https://')):
                        webbrowser.open(found.url)
                        service.show_notice(f'Opened {found.url}')
                        return HandledClick()

        # TUI mouse reporting (bypass with Shift to select text)
        if pane.screen.modes.mouse_mode != MouseTrackingMode.OFF and not shift:
            encoded = encode_mouse_event(
                button=_mouse_button_index(button),
                column=col,
                row=row,
                event_kind='press',
                modes=pane.screen.modes,
                shift=shift,
                alt=alt,
                control=ctrl,
            )
            if encoded:
                service.terminal.send_bytes(encoded, pane_id=pane_id)
            return ClearField()

        if button == 1:
            if click_count >= 3:
                pane.select_line(abs_line)
                return ClearField()
            if click_count == 2:
                pane.select_word_at(abs_line, col)
                return ClearField()
            pane.clear_selection()
            return StartTerminalSelectionDrag(
                pane_id=pane_id, anchor_line=abs_line, anchor_column=col
            )

        return ClearField()

    return HandledClick()


def handle_mouse_release(
    position: tuple[int, int],
    rects: SceneLayout,
    service: IdeService,
    *,
    button: int = 1,
    mods: int = 0,
) -> bool:
    widgets = rects['terminal']
    if not widgets['expanded'] or not widgets['rect'].collidepoint(position):
        return False
    active_tab = service.terminal.active_tab
    if active_tab is None:
        return False
    pane_by_id = {pane.pane_id: pane for pane in active_tab.panes}
    shift = bool(mods & pygame.KMOD_SHIFT)
    if shift:
        return False
    for pane_geom in widgets['panes']:
        if not pane_geom['rect'].collidepoint(position):
            continue
        pane = pane_by_id.get(pane_geom['pane_id'])
        if pane is None or pane.screen.modes.mouse_mode == MouseTrackingMode.OFF:
            return False
        row, col, _abs_line = pane_cell_at(position, pane_geom, pane)
        encoded = encode_mouse_event(
            button=_mouse_button_index(button),
            column=col,
            row=row,
            event_kind='release',
            modes=pane.screen.modes,
            shift=shift,
            alt=bool(mods & pygame.KMOD_ALT),
            control=bool(mods & pygame.KMOD_CTRL),
        )
        if encoded:
            service.terminal.send_bytes(encoded, pane_id=pane.pane_id)
            return True
    return False


def update_hover(
    position: tuple[int, int] | None,
    rects: SceneLayout | None,
    service: IdeService,
    *,
    mods: int = 0,
    buttons: tuple[int, int, int] = (0, 0, 0),
) -> None:
    if position is None or rects is None or not rects['terminal']['expanded']:
        service.terminal.drawer.hovered_link = None
        return
    widgets = rects['terminal']
    active_tab = service.terminal.active_tab
    if active_tab is None:
        service.terminal.drawer.hovered_link = None
        return
    pane_by_id = {pane.pane_id: pane for pane in active_tab.panes}
    ctrl = bool(mods & pygame.KMOD_CTRL)
    shift = bool(mods & pygame.KMOD_SHIFT)

    for pane_geom in widgets['panes']:
        if not pane_geom['text_rect'].collidepoint(position):
            continue
        pane = pane_by_id.get(pane_geom['pane_id'])
        if pane is None:
            continue
        row, col, abs_line = pane_cell_at(position, pane_geom, pane)
        if (
            pane.screen.modes.mouse_mode
            in (MouseTrackingMode.BUTTON_EVENT, MouseTrackingMode.ANY_EVENT)
            and not shift
            and (pane.screen.modes.mouse_mode == MouseTrackingMode.ANY_EVENT or any(buttons))
        ):
            active_btn = 0 if buttons[0] else (1 if buttons[1] else (2 if buttons[2] else 0))
            encoded = encode_mouse_event(
                button=active_btn,
                column=col,
                row=row,
                event_kind='motion',
                modes=pane.screen.modes,
                shift=shift,
                alt=bool(mods & pygame.KMOD_ALT),
                control=ctrl,
            )
            if encoded:
                service.terminal.send_bytes(encoded, pane_id=pane.pane_id)

        if ctrl:
            row_obj = pane.screen.row_at_absolute(abs_line)
            found = (
                link_at_column(row_obj, col, project_root=service.project.root, cwd=pane.cwd)
                if row_obj is not None
                else None
            )
            service.terminal.drawer.hovered_link = (
                HoveredTerminalLink(pane_id=pane.pane_id, absolute_line=abs_line, link=found)
                if found is not None
                else None
            )
            return

    service.terminal.drawer.hovered_link = None


def handle_wheel(
    position: tuple[int, int],
    delta_y: float,
    rects: SceneLayout,
    service: IdeService,
    *,
    mods: int = 0,
) -> bool:
    widgets = rects['terminal']
    body = widgets['body']
    if delta_y == 0 or not widgets['expanded'] or body is None or not body.collidepoint(position):
        return False
    active_tab = service.terminal.active_tab
    if active_tab is None:
        return False
    pane_by_id = {pane.pane_id: pane for pane in active_tab.panes}
    shift = bool(mods & pygame.KMOD_SHIFT)
    for pane_geom in widgets['panes']:
        if not pane_geom['rect'].collidepoint(position):
            continue
        pane = pane_by_id.get(pane_geom['pane_id'])
        if pane is None:
            return False
        if pane.screen.modes.mouse_mode != MouseTrackingMode.OFF and not shift:
            row, col, _abs_line = pane_cell_at(position, pane_geom, pane)
            encoded = encode_mouse_event(
                button=0,
                column=col,
                row=row,
                event_kind='wheel_up' if delta_y > 0 else 'wheel_down',
                modes=pane.screen.modes,
                shift=shift,
                alt=bool(mods & pygame.KMOD_ALT),
                control=bool(mods & pygame.KMOD_CTRL),
            )
            if encoded:
                service.terminal.send_bytes(encoded, pane_id=pane.pane_id)
            return True
        if pane.screen.modes.alternate_screen:
            # Forward arrow keys in alternate screen apps like `less` when mouse tracking isn't on
            arrow = b'\x1b[A' if delta_y > 0 else b'\x1b[B'
            if pane.screen.modes.application_cursor_keys:
                arrow = b'\x1bOA' if delta_y > 0 else b'\x1bOB'
            service.terminal.send_bytes(arrow * 3, pane_id=pane.pane_id)
            return True
        lines = max(1, round(abs(delta_y) * 3))
        pane.scroll_lines(lines if delta_y > 0 else -lines)
        return True
    return False
