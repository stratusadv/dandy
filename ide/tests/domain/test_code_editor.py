from dandy_ide.domain.explorer import (
    DocumentViewer,
    TextPosition,
    char_index_for_visual_column,
    detect_indent_unit,
    expand_tabs_line,
    visual_column_for_index,
)


def test_preserves_crlf_and_trailing_newline_on_edit() -> None:
    viewer = DocumentViewer()
    viewer.open_file("win.py")
    viewer.set_content("a = 1\r\nb = 2\r\n")
    assert viewer.enter_edit_mode(TextPosition(1, 5)) is True

    assert viewer.edit_backspace(now=1.0) is True
    assert viewer.edit_insert_text("9", now=1.1) is True
    assert viewer.is_dirty is True
    assert viewer.content == "a = 1\r\nb = 9\r\n"

    assert viewer.edit_undo() is True
    assert viewer.edit_undo() is True
    assert viewer.is_dirty is False
    assert viewer.content == "a = 1\r\nb = 2\r\n"


def test_indent_detection_and_tab_column_mapping() -> None:
    assert detect_indent_unit(["def f():", "    return 1"]) == "    "
    assert detect_indent_unit(["const a = {", "  x: 1,", "  y: 2", "}"]) == "  "
    assert detect_indent_unit(["all:", "\tpytest", "\techo ok"]) == "\t"

    tabbed = "\tvalue = 1"
    assert expand_tabs_line(tabbed) == "    value = 1"
    assert visual_column_for_index(tabbed, 1) == 4
    assert visual_column_for_index(tabbed, 6) == 9
    assert char_index_for_visual_column(tabbed, 4) == 1
    assert char_index_for_visual_column(tabbed, 9) == 6


def test_newline_auto_indent_and_indent_dedent_selection() -> None:
    viewer = DocumentViewer()
    viewer.open_file("sample.py")
    viewer.set_content("def greet():\n    return 'hi'\n")
    viewer.enter_edit_mode(TextPosition(1, 15))

    assert viewer.edit_insert_newline(now=1.0) is True
    assert viewer.editor_cursor == TextPosition(2, 4)
    assert viewer.lines[2] == "    "

    viewer.edit_insert_text("x = 1", now=1.2)
    assert viewer.lines[2] == "    x = 1"

    viewer.set_text_selection(TextPosition(1, 0), TextPosition(2, 9), line_mode=True)
    assert viewer.edit_indent(dedent=False, now=2.0) is True
    assert viewer.lines[1] == "        return 'hi'"
    assert viewer.lines[2] == "        x = 1"

    assert viewer.edit_indent(dedent=True, now=3.0) is True
    assert viewer.lines[1] == "    return 'hi'"
    assert viewer.lines[2] == "    x = 1"


def test_cursor_movement_preferred_column_smart_home_and_word_ops() -> None:
    viewer = DocumentViewer()
    viewer.open_file("nav.py")
    viewer.set_content("    alpha_one = 123\nx\n    beta_two = 456\n")
    viewer.enter_edit_mode(TextPosition(0, 13))

    viewer.edit_move_cursor(delta_line=1)
    assert viewer.editor_cursor == TextPosition(1, 1)
    viewer.edit_move_cursor(delta_line=1)
    assert viewer.editor_cursor == TextPosition(2, 13)

    viewer.edit_move_cursor(edge="line_start")
    assert viewer.editor_cursor == TextPosition(2, 4)
    viewer.edit_move_cursor(edge="line_start")
    assert viewer.editor_cursor == TextPosition(2, 0)

    viewer.set_editor_cursor(TextPosition(0, 4))
    assert viewer.edit_delete_forward(by_word=True, now=1.0) is True
    assert viewer.lines[0] == "     = 123"
    assert viewer.edit_undo() is True
    assert viewer.lines[0] == "    alpha_one = 123"


def test_undo_coalesces_word_typing_and_redo_restores() -> None:
    viewer = DocumentViewer()
    viewer.open_file("notes.txt")
    viewer.set_content("hello\n")
    viewer.enter_edit_mode(TextPosition(0, 5))

    viewer.edit_insert_text(" ", now=1.0)
    for idx, ch in enumerate("world"):
        viewer.edit_insert_text(ch, now=1.1 + idx * 0.05)
    assert viewer.lines[0] == "hello world"

    assert viewer.edit_undo() is True
    assert viewer.lines[0] == "hello "
    assert viewer.edit_redo() is True
    assert viewer.lines[0] == "hello world"

    viewer.discard_edits()
    assert viewer.lines[0] == "hello"
    assert viewer.is_dirty is False


def test_cursor_stays_solid_during_activity_and_blinks_only_when_idle() -> None:
    viewer = DocumentViewer()
    viewer.open_file("blink.py")
    viewer.set_content("alpha = 1\nbeta = 2\n")
    viewer.enter_edit_mode(TextPosition(0, 0))

    for step in range(16):
        viewer.edit_insert_text("a", now=step * 0.15)
        viewer.tick(0.15, animated=False)
        assert viewer.editor_cursor_visible is True

    saw_off = False
    saw_on_after_off = False
    for _ in range(30):
        viewer.tick(0.1, animated=False)
        if not viewer.editor_cursor_visible:
            saw_off = True
        elif saw_off:
            saw_on_after_off = True
            break
    assert saw_off is True
    assert saw_on_after_off is True

    while viewer.editor_cursor_visible:
        viewer.tick(0.05, animated=False)
    assert viewer.editor_cursor_visible is False
    viewer.edit_move_cursor(delta_col=-1)
    assert viewer.editor_cursor_visible is True


def test_cursor_laser_glide_two_speed_trail_and_settle() -> None:
    viewer = DocumentViewer()
    viewer.open_file("laser.py")
    viewer.set_content("first_line_here = 1\nsecond_line = 2\nthird_line_longer = 3\n")
    viewer.enter_edit_mode(TextPosition(0, 0))
    assert viewer.editor.is_cursor_gliding is False

    viewer.set_editor_cursor(TextPosition(2, 18))
    assert viewer.editor.is_cursor_gliding is True
    assert viewer.is_animating is True

    viewer.tick(0.035, animated=True)
    caret = viewer.editor_caret_visual
    assert caret.visible is True
    assert caret.gliding is True
    assert caret.head_line > caret.trail_line > 0.0
    assert caret.head_col > caret.trail_col > 0.0

    for _ in range(40):
        viewer.tick(0.03, animated=True)
    settled = viewer.editor_caret_visual
    assert settled.gliding is False
    assert settled.head_line == 2.0
    assert settled.head_col == 18.0
    assert settled.trail_line == 2.0
    assert settled.trail_col == 18.0

    viewer.set_editor_cursor(TextPosition(0, 3))
    viewer.tick(0.016, animated=False)
    snapped = viewer.editor_caret_visual
    assert snapped.gliding is False
    assert snapped.head_line == 0.0
    assert snapped.trail_col == 3.0
