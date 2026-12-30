import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.keymap import FIELD_SCOPE, GLOBAL_SCOPE, KeyChord
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.domain.repositories import Clipboard
from dandy_ide.domain.text.emoji import (
    clamp_grapheme_boundary,
    next_grapheme_index,
    previous_grapheme_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    AppendTypedText,
    ClearField,
    CommitField,
    CopyField,
    CutField,
    DeleteBackward,
    DeleteForward,
    DeleteToLineStart,
    DeleteWordBackward,
    DeleteWordForward,
    HandledClick,
    MoveCursor,
    PasteField,
    RedoField,
    RoutingOutcome,
    ScrollActiveView,
    SelectAllField,
    UndoField,
    page_step_for_capacity,
)


def clamp_cursor(text: str, cursor: int) -> int:
    return clamp_grapheme_boundary(text, max(0, min(cursor, len(text))))


def selection_range(text: str, anchor: int | None, cursor: int) -> tuple[int, int] | None:
    if anchor is None:
        return None
    start = clamp_cursor(text, anchor)
    end = clamp_cursor(text, cursor)
    if start == end:
        return None
    return (min(start, end), max(start, end))


def selected_text(text: str, anchor: int | None, cursor: int) -> str:
    span = selection_range(text, anchor, cursor)
    if span is None:
        return ''
    return text[span[0] : span[1]]


def delete_selection(text: str, anchor: int | None, cursor: int) -> tuple[str, int, bool]:
    span = selection_range(text, anchor, cursor)
    if span is None:
        return text, clamp_cursor(text, cursor), False
    start, end = span
    return text[:start] + text[end:], start, True


def replace_selection(text: str, anchor: int | None, cursor: int, inserted: str) -> tuple[str, int]:
    cleaned_text, position, _had_selection = delete_selection(text, anchor, cursor)
    return insert_at_cursor(cleaned_text, position, inserted)


SINGLE_LINE_PASTE_MAX_CHARS = 4_000


def sanitize_pasted_text(raw: str, *, multiline: bool, max_chars: int | None = None) -> str:
    normalized = raw.replace('\r\n', '\n').replace('\r', '\n')
    if not multiline:
        if '\n' in normalized:
            non_empty_lines = [line.strip() for line in normalized.splitlines() if line.strip()]
            collapsed = ' '.join(non_empty_lines)
        else:
            collapsed = normalized
        limit = SINGLE_LINE_PASTE_MAX_CHARS if max_chars is None else max_chars
        if limit > 0 and len(collapsed) > limit:
            return collapsed[:limit]
        return collapsed
    if max_chars is not None and max_chars > 0 and len(normalized) > max_chars:
        return normalized[:max_chars]
    return normalized


def word_span_at(text: str, index: int) -> tuple[int, int]:
    """Return the (start, end) character span of the word or run under index."""
    if not text:
        return (0, 0)
    pos = max(0, min(index, len(text) - 1))

    def _category(character: str) -> int:
        if character.isspace():
            return 0
        if character.isalnum() or character == '_':
            return 1
        return 2

    target_cat = _category(text[pos])
    start = pos
    while start > 0 and _category(text[start - 1]) == target_cat:
        start -= 1
    end = pos + 1
    while end < len(text) and _category(text[end]) == target_cat:
        end += 1
    return (start, end)


def delete_to_line_start_at_cursor(text: str, cursor: int) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    if position == 0:
        return text, 0
    line_break = text.rfind('\n', 0, position)
    cutoff = 0 if line_break == -1 else line_break + 1
    if cutoff == position and line_break != -1:
        cutoff = line_break
    return text[:cutoff] + text[position:], cutoff


def move_cursor_vertical(text: str, cursor: int, delta_lines: int) -> int:
    if delta_lines == 0 or '\n' not in text:
        return clamp_cursor(text, cursor)
    position = clamp_cursor(text, cursor)
    lines = text.split('\n')
    offsets: list[int] = []
    running = 0
    for line in lines:
        offsets.append(running)
        running += len(line) + 1
    current_line = 0
    for index, start in enumerate(offsets):
        end = start + len(lines[index])
        if start <= position <= end:
            current_line = index
            break
    column = position - offsets[current_line]
    target_line = max(0, min(len(lines) - 1, current_line + delta_lines))
    return offsets[target_line] + min(column, len(lines[target_line]))


def _previous_word_boundary(text: str, cursor: int) -> int:
    cutoff = clamp_cursor(text, cursor)
    while cutoff > 0 and text[cutoff - 1].isspace():
        cutoff -= 1
    while cutoff > 0 and not text[cutoff - 1].isspace():
        cutoff -= 1
    return cutoff


def _next_word_boundary(text: str, cursor: int) -> int:
    length = len(text)
    cutoff = clamp_cursor(text, cursor)
    while cutoff < length and text[cutoff].isspace():
        cutoff += 1
    while cutoff < length and not text[cutoff].isspace():
        cutoff += 1
    return cutoff


def insert_at_cursor(text: str, cursor: int, inserted: str) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    return text[:position] + inserted + text[position:], position + len(inserted)


def delete_backward_at_cursor(text: str, cursor: int) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    if position == 0:
        return text, 0
    previous_position = previous_grapheme_index(text, position)
    return text[:previous_position] + text[position:], previous_position


def delete_previous_word_at_cursor(text: str, cursor: int) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    cutoff = _previous_word_boundary(text, position)
    return text[:cutoff] + text[position:], cutoff


def delete_previous_word(text: str) -> str:
    updated, _cursor = delete_previous_word_at_cursor(text, len(text))
    return updated


def delete_forward_at_cursor(text: str, cursor: int) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    if position >= len(text):
        return text, position
    next_position = next_grapheme_index(text, position)
    return text[:position] + text[next_position:], position


def delete_next_word_at_cursor(text: str, cursor: int) -> tuple[str, int]:
    position = clamp_cursor(text, cursor)
    cutoff = _next_word_boundary(text, position)
    return text[:position] + text[cutoff:], position


def move_cursor(
    text: str, cursor: int, delta: int = 0, *, by_word: bool = False, edge: str | None = None
) -> int:
    if edge == 'start':
        return 0
    if edge == 'end':
        return len(text)
    position = clamp_cursor(text, cursor)
    if delta < 0:
        if by_word:
            return _previous_word_boundary(text, position)
        moved = position
        for _step in range(-delta):
            moved = previous_grapheme_index(text, moved)
        return moved
    if delta > 0:
        if by_word:
            return _next_word_boundary(text, position)
        moved = position
        for _step in range(delta):
            moved = next_grapheme_index(text, moved)
        return moved
    return position


def _backspace_kind(chord: KeyChord | None, service: IdeService) -> str | None:
    if chord is None:
        return None
    if (
        chord.shift
        and not chord.control
        and not chord.alt
        and service.keymap.command_for(KeyChord(key=chord.key), FIELD_SCOPE) == 'field_backspace'
    ):
        return 'char'
    if (
        chord.control
        and not chord.alt
        and not chord.shift
        and service.keymap.command_for(KeyChord(key=chord.key), FIELD_SCOPE) == 'field_backspace'
    ):
        return 'word'
    return None


def handle_palette_key(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    *,
    is_repeat: bool = False,
    typed_character: str | None = None,
    visible_rows: int = 10,
    clipboard: Clipboard | None = None,
) -> RoutingOutcome:
    palette = service.palette.palette
    global_command = service.keymap.command_for(chord, GLOBAL_SCOPE)
    if global_command == 'command_palette':
        if not is_repeat:
            service.palette_cycle_category(1)
        return HandledClick()
    if global_command == 'command_palette_commands':
        if not is_repeat:
            service.palette_set_category(PaletteCategory.COMMAND)
        return HandledClick()
    command = service.keymap.command_for(chord, FIELD_SCOPE)
    if command == 'field_cancel':
        if not is_repeat:
            service.close_command_palette()
        return HandledClick()
    if command == 'field_commit':
        if not is_repeat:
            service.execute_palette_item()
        return HandledClick()
    if command == 'field_backspace':
        updated, cursor, had_sel = delete_selection(
            palette.query, palette.selection_anchor, palette.cursor
        )
        if not had_sel:
            updated, cursor = delete_backward_at_cursor(palette.query, palette.cursor)
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    backspace_kind = _backspace_kind(chord, service)
    if backspace_kind == 'char':
        updated, cursor, had_sel = delete_selection(
            palette.query, palette.selection_anchor, palette.cursor
        )
        if not had_sel:
            updated, cursor = delete_backward_at_cursor(palette.query, palette.cursor)
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    if backspace_kind == 'word':
        updated, cursor, had_sel = delete_selection(
            palette.query, palette.selection_anchor, palette.cursor
        )
        if not had_sel:
            updated, cursor = delete_previous_word_at_cursor(palette.query, palette.cursor)
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()

    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if ctrl and not alt and not shift and event.key == pygame.K_a:
        if palette.query:
            service.palette_set_selection(0, len(palette.query))
        return HandledClick()
    if (
        (ctrl and not alt and event.key == pygame.K_v)
        or (shift and not ctrl and not alt and event.key == pygame.K_INSERT)
    ) and clipboard is not None:
        pasted = sanitize_pasted_text(clipboard.get_text(), multiline=False)
        if pasted:
            updated, cursor = replace_selection(
                palette.query, palette.selection_anchor, palette.cursor, pasted
            )
            service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    if (
        ctrl and not alt and not shift and event.key in (pygame.K_c, pygame.K_INSERT)
    ) and clipboard is not None:
        chosen = (
            selected_text(palette.query, palette.selection_anchor, palette.cursor) or palette.query
        )
        if chosen:
            clipboard.set_text(chosen)
            service.show_notice('Copied query')
        return HandledClick()
    if (
        (ctrl and not alt and not shift and event.key == pygame.K_x)
        or (shift and not ctrl and not alt and event.key == pygame.K_DELETE)
    ) and clipboard is not None:
        span = selection_range(palette.query, palette.selection_anchor, palette.cursor)
        if span is not None:
            clipboard.set_text(palette.query[span[0] : span[1]])
            updated, cursor, _ = delete_selection(
                palette.query, palette.selection_anchor, palette.cursor
            )
            service.palette_set_query(updated, cursor=cursor)
        elif palette.query:
            clipboard.set_text(palette.query)
            service.palette_set_query('', cursor=0)
        return HandledClick()
    if ctrl and not alt and not shift and event.key == pygame.K_u:
        updated, cursor, had_sel = delete_selection(
            palette.query, palette.selection_anchor, palette.cursor
        )
        if not had_sel:
            updated, cursor = delete_to_line_start_at_cursor(palette.query, palette.cursor)
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    if event.key == pygame.K_DELETE and not alt:
        updated, cursor, had_sel = delete_selection(
            palette.query, palette.selection_anchor, palette.cursor
        )
        if not had_sel:
            if ctrl:
                updated, cursor = delete_next_word_at_cursor(palette.query, palette.cursor)
            else:
                updated, cursor = delete_forward_at_cursor(palette.query, palette.cursor)
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    if event.key == pygame.K_LEFT and not alt:
        span = palette.selection_range
        if not shift and not ctrl and span is not None:
            service.palette_set_cursor(span[0], extend_selection=False)
        else:
            service.palette_set_cursor(
                move_cursor(palette.query, palette.cursor, -1, by_word=ctrl), extend_selection=shift
            )
        return HandledClick()
    if event.key == pygame.K_RIGHT and not alt:
        span = palette.selection_range
        if not shift and not ctrl and span is not None:
            service.palette_set_cursor(span[1], extend_selection=False)
        else:
            service.palette_set_cursor(
                move_cursor(palette.query, palette.cursor, 1, by_word=ctrl), extend_selection=shift
            )
        return HandledClick()
    if event.key == pygame.K_HOME and not alt:
        service.palette_set_cursor(
            move_cursor(palette.query, palette.cursor, edge='start'), extend_selection=shift
        )
        return HandledClick()
    if event.key == pygame.K_END and not alt:
        service.palette_set_cursor(
            move_cursor(palette.query, palette.cursor, edge='end'), extend_selection=shift
        )
        return HandledClick()
    if event.key == pygame.K_PAGEDOWN and not ctrl and not alt:
        page = page_step_for_capacity(visible_rows, minimum=3)
        service.palette_move(page, visible_rows=visible_rows)
        return HandledClick()
    if event.key == pygame.K_PAGEUP and not ctrl and not alt:
        page = page_step_for_capacity(visible_rows, minimum=3)
        service.palette_move(-page, visible_rows=visible_rows)
        return HandledClick()
    if event.key == pygame.K_TAB and not ctrl and not alt:
        service.palette_cycle_category(-1 if shift else 1)
        return HandledClick()
    if (event.key == pygame.K_DOWN and not ctrl and not alt) or (
        ctrl and not alt and not shift and event.key in (pygame.K_n, pygame.K_j)
    ):
        service.palette_move(1, visible_rows=visible_rows)
        return HandledClick()
    if (event.key == pygame.K_UP and not ctrl and not alt) or (
        ctrl and not alt and not shift and event.key == pygame.K_k
    ):
        service.palette_move(-1, visible_rows=visible_rows)
        return HandledClick()
    character = typed_character if typed_character is not None else getattr(event, 'unicode', '')
    if character and character.isprintable() and not ctrl and not alt:
        updated, cursor = replace_selection(
            palette.query, palette.selection_anchor, palette.cursor, character
        )
        service.palette_set_query(updated, cursor=cursor)
        return HandledClick()
    return HandledClick()


_MULTILINE_FIELDS: frozenset[str] = frozenset(
    {
        'spec_end_state',
        'spec_edit_end_state',
        'spec_edit_context',
        'plan_new_state',
        'plan_edit_state',
        'plan_steer',
        'plan_task_input',
        'plan_edit_task',
        'task_instructions',
        'discover_input',
        'question_answer',
        'git_commit_message',
    }
)


def is_multiline_field(field_name: str | None) -> bool:
    return field_name in _MULTILINE_FIELDS


def handle_field_key(
    event: pygame.event.Event,
    chord: KeyChord | None,
    service: IdeService,
    active_field: str | None = None,
    *,
    is_repeat: bool = False,
    typed_character: str | None = None,
) -> RoutingOutcome:
    command = service.keymap.command_for(chord, FIELD_SCOPE)
    ctrl = bool(event.mod & pygame.KMOD_CTRL)
    alt = bool(event.mod & pygame.KMOD_ALT)
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if (
        active_field == 'git_commit_message'
        and ctrl
        and not alt
        and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
    ):
        return HandledClick() if is_repeat else CommitField()
    if command == 'field_cancel':
        return HandledClick() if is_repeat else ClearField()
    if command == 'field_commit':
        return HandledClick() if is_repeat else CommitField()
    if command == 'field_backspace':
        return DeleteBackward()
    backspace_kind = _backspace_kind(chord, service)
    if backspace_kind == 'char':
        return DeleteBackward()
    if backspace_kind == 'word':
        return DeleteWordBackward()
    if ctrl and not alt:
        if event.key == pygame.K_a and not shift:
            return SelectAllField()
        if event.key in (pygame.K_c, pygame.K_INSERT) and not shift:
            return CopyField()
        if event.key == pygame.K_x and not shift:
            return CutField()
        if event.key == pygame.K_v:
            return PasteField()
        if event.key == pygame.K_u and not shift:
            return DeleteToLineStart()
        if event.key == pygame.K_z:
            return RedoField() if shift else UndoField()
        if event.key == pygame.K_y and not shift:
            return RedoField()
    if shift and not ctrl and not alt:
        if event.key == pygame.K_INSERT:
            return PasteField()
        if event.key == pygame.K_DELETE:
            return CutField()
    if (
        event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)
        and shift
        and not ctrl
        and not alt
        and is_multiline_field(active_field)
    ):
        return AppendTypedText('\n')
    if event.key == pygame.K_DELETE and not alt:
        return DeleteWordForward() if ctrl else DeleteForward()
    if event.key == pygame.K_LEFT and not alt:
        return MoveCursor(delta=-1, by_word=ctrl, extend_selection=shift)
    if event.key == pygame.K_RIGHT and not alt:
        return MoveCursor(delta=1, by_word=ctrl, extend_selection=shift)
    if event.key == pygame.K_HOME and not alt:
        return MoveCursor(edge='start', extend_selection=shift)
    if event.key == pygame.K_END and not alt:
        return MoveCursor(edge='end', extend_selection=shift)
    if (
        is_multiline_field(active_field)
        and event.key in (pygame.K_UP, pygame.K_DOWN)
        and not ctrl
        and not alt
    ):
        return MoveCursor(
            vertical_delta=-1 if event.key == pygame.K_UP else 1, extend_selection=shift
        )
    if event.key == pygame.K_TAB and active_field == 'spec_end_state':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('spec_new_name', '')
    if event.key == pygame.K_TAB and active_field == 'spec_new_name':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('spec_end_state', '')
    if event.key == pygame.K_TAB and active_field == 'plan_new_name':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('plan_new_state', '')
    if event.key == pygame.K_TAB and active_field == 'plan_new_state':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('plan_new_name', '')
    if event.key == pygame.K_TAB and active_field == 'llm_host':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('llm_api_key', service.workspace.llm_draft_api_key)
    if event.key == pygame.K_TAB and active_field == 'llm_api_key':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('llm_default_model', service.workspace.llm_draft_default_model)
    if event.key == pygame.K_TAB and active_field == 'llm_default_model':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('llm_thinking_model', service.workspace.llm_draft_thinking_model)
    if event.key == pygame.K_TAB and active_field == 'llm_thinking_model':
        if is_repeat:
            return HandledClick()
        service.emit(FeedbackEvent.NAVIGATE)
        return ActivateField('llm_host', service.workspace.llm_draft_host)
    if active_field == 'question_answer':
        if event.key == pygame.K_TAB and not ctrl and not alt:
            if not is_repeat:
                service.step_inspected_question(-1 if shift else 1)
            return HandledClick()
        if alt and not ctrl and event.key == pygame.K_LEFT:
            service.step_inspected_question(-1)
            return HandledClick()
        if alt and not ctrl and event.key == pygame.K_RIGHT:
            service.step_inspected_question(1)
            return HandledClick()
        if event.key == pygame.K_PAGEUP and not ctrl and not alt:
            return ScrollActiveView('question_inspector', page_delta=-1.0)
        if event.key == pygame.K_PAGEDOWN and not ctrl and not alt:
            return ScrollActiveView('question_inspector', page_delta=1.0)
    if active_field == 'discover_input':
        if event.key == pygame.K_PAGEUP and not ctrl and not alt:
            return ScrollActiveView('discover_chat', page_delta=-1.0)
        if event.key == pygame.K_PAGEDOWN and not ctrl and not alt:
            return ScrollActiveView('discover_chat', page_delta=1.0)
    if active_field == 'terminal_search':
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and shift and not ctrl and not alt:
            service.terminal.step_search(-1)
            return HandledClick()
        if alt and not ctrl and event.key == pygame.K_c:
            service.terminal.toggle_search_case_sensitive()
            return HandledClick()
    if active_field == 'explore_find':
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and shift and not ctrl and not alt:
            service.explorer_step_find(-1)
            return HandledClick()
        if alt and not ctrl and event.key == pygame.K_c:
            service.explorer_toggle_find_case()
            return HandledClick()
        if event.key == pygame.K_F3:
            service.explorer_step_find(-1 if shift else 1)
            return HandledClick()
    if active_field == 'repo_search_query':
        if event.key == pygame.K_DOWN and not ctrl and not alt:
            service.move_repo_search(1)
            return HandledClick()
        if event.key == pygame.K_UP and not ctrl and not alt:
            service.move_repo_search(-1)
            return HandledClick()
        if event.key == pygame.K_PAGEDOWN and not ctrl and not alt:
            return ScrollActiveView('repo_search', page_delta=1.0)
        if event.key == pygame.K_PAGEUP and not ctrl and not alt:
            return ScrollActiveView('repo_search', page_delta=-1.0)
        if alt and not ctrl and event.key == pygame.K_c:
            service.toggle_repo_search_case()
            return HandledClick()
    if active_field == 'explore_search':
        if event.key == pygame.K_DOWN:
            if service.explorer.explorer.is_history_mode:
                service.explorer_move_commit(1)
            elif service.explorer.explorer.is_changes_mode:
                service.explorer_move_change(1)
            else:
                service.explorer.move_selection(1)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        if event.key == pygame.K_UP:
            if service.explorer.explorer.is_history_mode:
                service.explorer_move_commit(-1)
            elif service.explorer.explorer.is_changes_mode:
                service.explorer_move_change(-1)
            else:
                service.explorer.move_selection(-1)
                service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
    if active_field == 'discover_search':
        if event.key == pygame.K_DOWN:
            service.step_discover_chat(1)
            return HandledClick()
        if event.key == pygame.K_UP:
            service.step_discover_chat(-1)
            return HandledClick()
    if active_field == 'spec_search':
        if event.key == pygame.K_DOWN:
            service.step_spec(1)
            return HandledClick()
        if event.key == pygame.K_UP:
            service.step_spec(-1)
            return HandledClick()
    if active_field == 'git_branch_filter':
        if event.key == pygame.K_DOWN and not ctrl and not alt:
            service.explorer.explorer.git_changes.move_branch_dropdown_selection(1)
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
        if event.key == pygame.K_UP and not ctrl and not alt:
            service.explorer.explorer.git_changes.move_branch_dropdown_selection(-1)
            service.emit(FeedbackEvent.NAVIGATE)
            return HandledClick()
    if active_field == 'plan_search':
        if event.key == pygame.K_DOWN:
            service.step_plan(1)
            return HandledClick()
        if event.key == pygame.K_UP:
            service.step_plan(-1)
            return HandledClick()
    character = typed_character if typed_character is not None else getattr(event, 'unicode', '')
    if character and character.isprintable() and not ctrl and not alt:
        return AppendTypedText(character)
    return None


def commit_field_value(
    field_name: str,
    buffer: str,
    service: IdeService,
    plan_draft_name: str = '',
    plan_draft_state: str = '',
    spec_draft_name: str = '',
    spec_draft_end_state: str = '',
) -> tuple[bool, bool]:
    text = buffer.strip()
    if field_name == 'terminal_search':
        service.terminal.set_search_query(buffer)
        service.terminal.step_search(1)
        return False, False
    if field_name == 'explore_find':
        service.explorer_set_find_query(buffer)
        service.explorer_step_find(1)
        return False, False
    if field_name == 'explore_goto_line':
        service.explorer_submit_goto_line(buffer)
        return False, False
    if field_name == 'repo_search_query':
        service.activate_repo_search_match()
        return False, False
    if field_name == 'explore_search':
        service.explorer.set_search(buffer)
        kind = service.explorer_activate_selected()
        if kind in ('file', 'change'):
            service.explorer.explorer.focus_area = 'viewer'
            service.emit(FeedbackEvent.SELECT)
        return False, False
    if field_name == 'explore_new_file':
        service.explorer_commit_create_entry(buffer)
        return False, False
    if field_name == 'explore_rename':
        service.explorer_commit_rename_entry(buffer)
        return False, False
    if field_name == 'discover_search':
        service.discover.set_search(buffer)
        return False, False
    if field_name == 'spec_search':
        service.set_spec_search(buffer)
        return False, False
    if field_name == 'plan_search':
        service.set_plan_search(buffer)
        return False, False
    if field_name == 'discover_input':
        if (
            text
            or service.discover.library.pending_images
            or service.discover.library.pending_files
        ):
            service.send_discover_message(text)
        return False, False
    if field_name == 'plan_steer':
        if text:
            service.steer_plan(text)
        return False, False
    if field_name == 'plan_task_input':
        if text:
            service.create_task(text)
        return False, False
    if field_name == 'plan_edit_task':
        if text:
            service.update_task(text)
        return False, False
    if field_name == 'spec_end_state':
        if text:
            service.create_spec(
                text, name=spec_draft_name.strip(), mode=service.workspace.spec_create_mode
            )
            return True, False
        return False, False
    if field_name == 'spec_new_name':
        end_state = spec_draft_end_state.strip()
        if end_state:
            service.create_spec(end_state, name=text, mode=service.workspace.spec_create_mode)
            return True, False
        return False, False
    if field_name == 'spec_edit_name':
        service.update_spec(name=text)
        return False, False
    if field_name == 'spec_edit_end_state':
        if text:
            service.update_spec(end_state=text)
        return False, False
    if field_name == 'spec_edit_context':
        service.update_spec(context=text)
        return False, False
    if field_name == 'spec_criterion':
        if text:
            service.add_criterion(text)
        return False, False
    if field_name == 'question_answer':
        if text:
            context = service.inspected_question_context()
            if context is not None:
                spec, question, _pos, _total = context
                service.answer_spec_question(question.id, text, spec_id=spec.id, advance=True)
        return False, False
    if field_name == 'plan_new_name':
        if (
            text
            and service.planning.library.selected_spec is not None
            and service.planning.library.selected_spec.is_valid
        ):
            service.create_plan(text, plan_draft_state.strip())
            return False, True
        return False, False
    if field_name == 'plan_new_state':
        name = plan_draft_name.strip() or 'New Plan'
        if (
            text
            and service.planning.library.selected_spec is not None
            and service.planning.library.selected_spec.is_valid
        ):
            service.create_plan(name, text)
            return False, True
        return False, False
    if field_name == 'plan_edit_name':
        if text:
            service.update_plan(name=text)
        return False, False
    if field_name == 'plan_edit_state':
        service.update_plan(planned_state=text)
        return False, False
    if field_name == 'git_commit_message':
        service.git_set_commit_message(buffer)
        if text:
            service.git_commit(text)
        return False, False
    if field_name == 'git_branch_filter':
        changes = service.explorer.explorer.git_changes
        changes.branch_filter = buffer
        matches = changes.filtered_branches()
        if matches:
            selected_index = changes.branch_dropdown_selected_index
            if 0 <= selected_index < len(matches):
                chosen = matches[selected_index]
            else:
                non_current = [branch for branch in matches if not branch.is_current]
                chosen = non_current[0] if non_current else matches[0]
            service.git_checkout_branch(chosen.name)
        return False, False
    if field_name in ('llm_host', 'llm_api_key', 'llm_default_model', 'llm_thinking_model'):
        service.save_llm_config()
        return False, False
    if field_name == 'project_open_path':
        if text:
            service.switch_project(text)
        return False, False
    if field_name == 'git_new_branch':
        if text:
            service.git_create_branch(text)
        return False, False
    if field_name == 'task_instructions':
        if text:
            service.create_task(text)
        return False, False
    service.emit(FeedbackEvent.NAVIGATE)
    return False, False
