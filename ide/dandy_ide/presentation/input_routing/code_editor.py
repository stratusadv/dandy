import time

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.keymap import EDITOR_SCOPE, KeyChord
from dandy_ide.domain.repositories import Clipboard
from dandy_ide.presentation.input_routing.outcome import (
    HandledClick,
    RoutingOutcome,
    page_step_for_capacity,
)
from dandy_ide.presentation.input_routing.text_entry import sanitize_pasted_text


def handle_editor_key(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    clipboard: Clipboard,
    typed_character: str | None = None,
    is_repeat: bool = False,
    now: float | None = None,
    visible_lines: int = 24,
    visible_columns: int = 80,
) -> tuple[RoutingOutcome, str]:
    """Handle a KEYDOWN inside Explore Quick Edit.

    Returns ``(outcome, emitted_text)`` where ``emitted_text`` is non-empty when
    a printable character was inserted from KEYDOWN so WorkspaceApp can deduplicate
    the follow-up SDL2 TEXTINPUT event.
    """
    explorer = service.explorer.explorer
    explorer.notify_editor_activity()
    ts = time.monotonic() if now is None else now
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)

    def _keep_caret_visible() -> None:
        explorer.ensure_cursor_visible(visible_lines, visible_columns)

    command = service.keymap.command_for(chord, EDITOR_SCOPE)

    if command == 'editor_exit':
        if is_repeat:
            return HandledClick(), ''
        if explorer.in_file_search.open:
            service.explorer_close_find()
            return HandledClick(), ''
        if explorer.goto_line.open:
            service.explorer_close_goto_line()
            return HandledClick(), ''
        if explorer.pending_unsaved_action is not None:
            service.explorer_resolve_unsaved('cancel')
            return HandledClick(), ''
        if explorer.has_viewer_selection:
            explorer.clear_viewer_selection()
            return HandledClick(), ''
        service.explorer_request_exit_edit()
        return HandledClick(), ''

    if command == 'editor_save':
        if not is_repeat:
            service.explorer_save_file()
        return HandledClick(), ''
    if explorer.language == 'markdown':
        if command == 'editor_md_bold':
            if explorer.edit_wrap_markdown('**', now=ts):
                _keep_caret_visible()
            return HandledClick(), ''
        if command == 'editor_md_italic':
            if explorer.edit_wrap_markdown('*', now=ts):
                _keep_caret_visible()
            return HandledClick(), ''
        if command == 'editor_md_code':
            if explorer.edit_wrap_markdown('`', now=ts):
                _keep_caret_visible()
            return HandledClick(), ''
        if command == 'editor_md_link':
            if explorer.edit_wrap_markdown('[', '](url)', select_suffix_inner='url', now=ts):
                _keep_caret_visible()
            return HandledClick(), ''
    if command == 'editor_undo':
        if explorer.edit_undo():
            _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_redo':
        if explorer.edit_redo():
            _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_select_all':
        explorer.select_all_viewer_lines()
        service.emit(FeedbackEvent.SELECT)
        return HandledClick(), ''
    if command == 'editor_copy':
        if explorer.has_viewer_selection:
            payload = explorer.selected_viewer_text()
            notice = 'Copied selection'
        elif explorer.lines:
            cur_line = max(0, min(explorer.editor_cursor.line, len(explorer.lines) - 1))
            payload = explorer.lines[cur_line]
            notice = 'Copied line'
        else:
            payload = ''
            notice = ''
        if payload:
            clipboard.set_text(payload)
            service.emit(FeedbackEvent.SELECT)
            service.show_notice(notice)
        return HandledClick(), ''
    if command == 'editor_cut':
        cut_text = explorer.edit_cut(now=ts)
        if cut_text:
            clipboard.set_text(cut_text)
            service.emit(FeedbackEvent.SELECT)
            service.show_notice('Cut to clipboard')
            _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_paste':
        pasted = sanitize_pasted_text(clipboard.get_text(), multiline=True)
        if pasted and explorer.edit_insert_text(pasted, now=ts):
            _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_doc_start':
        explorer.edit_move_cursor(edge='doc_start', extend_selection=False)
        _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_doc_end':
        explorer.edit_move_cursor(edge='doc_end', extend_selection=False)
        _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_indent':
        explorer.edit_indent(dedent=False, now=ts)
        _keep_caret_visible()
        return HandledClick(), ''
    if command == 'editor_dedent':
        explorer.edit_indent(dedent=True, now=ts)
        _keep_caret_visible()
        return HandledClick(), ''

    if ctrl and not alt:
        if event.key == pygame.K_HOME:
            explorer.edit_move_cursor(edge='doc_start', extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_END:
            explorer.edit_move_cursor(edge='doc_end', extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''

    if not alt:
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and not ctrl:
            explorer.edit_insert_newline(now=ts)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_BACKSPACE:
            explorer.edit_backspace(by_word=ctrl, now=ts)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_DELETE:
            explorer.edit_delete_forward(by_word=ctrl, now=ts)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_LEFT:
            explorer.edit_move_cursor(delta_col=-1, by_word=ctrl, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_RIGHT:
            explorer.edit_move_cursor(delta_col=1, by_word=ctrl, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_UP and not ctrl:
            explorer.edit_move_cursor(delta_line=-1, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_DOWN and not ctrl:
            explorer.edit_move_cursor(delta_line=1, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_HOME and not ctrl:
            explorer.edit_move_cursor(edge='line_start', extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_END and not ctrl:
            explorer.edit_move_cursor(edge='line_end', extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_PAGEUP and not ctrl:
            page = page_step_for_capacity(visible_lines, minimum=4)
            explorer.edit_move_cursor(delta_line=-page, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''
        if event.key == pygame.K_PAGEDOWN and not ctrl:
            page = page_step_for_capacity(visible_lines, minimum=4)
            explorer.edit_move_cursor(delta_line=page, extend_selection=shift)
            _keep_caret_visible()
            return HandledClick(), ''

    character = typed_character if typed_character is not None else getattr(event, 'unicode', '')
    if character and character.isprintable() and not ctrl and not alt:
        if explorer.edit_insert_text(character, now=ts):
            _keep_caret_visible()
        return HandledClick(), character

    return HandledClick(), ''
