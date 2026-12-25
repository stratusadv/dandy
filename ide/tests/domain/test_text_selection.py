from dandy_ide.domain.console import (
    AgentConsole,
    ConsoleEntry,
    ConsoleEntryKind,
    format_console_entry,
)
from dandy_ide.domain.explorer import (
    DIFF_KIND_ADD,
    DIFF_KIND_CONTEXT,
    DIFF_KIND_REMOVE,
    DiffLine,
    DocumentViewer,
    GitChangesState,
    ParsedDiff,
    TextPosition,
    TextSelection,
    full_line_selection,
    word_bounds_in_line,
    word_selection,
)


def test_text_selection_single_and_multiline_extract() -> None:
    lines = (
        "def compute_total(items):",
        "    total = sum(items)",
        "    return total",
    )
    single = TextSelection(TextPosition(0, 4), TextPosition(0, 17))
    assert single.extract(lines) == "compute_total"
    assert single.line_column_span(0, len(lines[0])) == (4, 17)
    assert single.line_column_span(1, len(lines[1])) is None

    multi = TextSelection(TextPosition(2, 10), TextPosition(0, 18))
    assert multi.extract(lines) == "items):\n    total = sum(items)\n    return"
    assert multi.line_column_span(0, len(lines[0])) == (18, len(lines[0]))
    assert multi.line_column_span(1, len(lines[1])) == (0, len(lines[1]))
    assert multi.line_column_span(2, len(lines[2])) == (0, 10)


def test_word_bounds_and_word_selection() -> None:
    line = "    result = compute_total(items)"
    assert word_bounds_in_line(line, 15) == (13, 26)
    assert line[13:26] == "compute_total"
    assert word_bounds_in_line(line, 0) == (0, 4)

    sel = word_selection([line], 0, 28)
    assert sel is not None
    assert sel.extract([line]) == "items"


def test_full_line_selection_extracts_whole_lines_including_blank() -> None:
    lines = ("alpha", "", "gamma")
    sel = full_line_selection(lines, 1)
    assert sel is not None
    assert not sel.is_empty
    assert sel.line_mode is True
    assert sel.line_range == (1, 1)
    assert sel.extract(lines) == ""

    multi = full_line_selection(lines, 2, 0)
    assert multi is not None
    assert multi.line_range == (0, 2)
    assert multi.extract(lines) == "alpha\n\ngamma"


def test_document_viewer_char_word_and_line_selection() -> None:
    viewer = DocumentViewer()
    viewer.open_file("sample.py")
    viewer.set_content("alpha = 10\nbeta_value = 20\nreturn beta_value\n")

    viewer.set_text_selection(TextPosition(0, 0), TextPosition(0, 5))
    assert viewer.has_selection is True
    assert viewer.selected_text() == "alpha"
    assert viewer.selected_line_range == (0, 0)

    viewer.extend_text_selection(TextPosition(1, 10))
    assert viewer.selected_text() == "alpha = 10\nbeta_value"

    viewer.select_word(1, 2)
    assert viewer.selected_text() == "beta_value"

    viewer.select_line(2)
    assert viewer.selected_text() == "return beta_value"

    viewer.clear_selection()
    assert viewer.has_selection is False
    assert viewer.selected_text() == viewer.content


def test_git_changes_diff_selection() -> None:
    changes = GitChangesState()
    diff = ParsedDiff(
        lines=(
            DiffLine(DIFF_KIND_CONTEXT, "def greet():", 1, 1),
            DiffLine(DIFF_KIND_REMOVE, "    return 'old'", 2, None),
            DiffLine(DIFF_KIND_ADD, "    return 'new_value'", None, 2),
        ),
        additions=1,
        deletions=1,
    )
    changes.set_diff(diff, "python")

    changes.set_diff_selection(TextPosition(2, 12), TextPosition(2, 21))
    assert changes.selected_diff_text() == "new_value"

    changes.select_diff_word(2, 15)
    assert changes.selected_diff_text() == "new_value"

    changes.select_all_diff_lines()
    assert changes.selected_diff_text() == "def greet():\n    return 'old'\n    return 'new_value'"

    changes.clear_diff_selection()
    assert changes.diff_selection is None


def test_agent_console_selection_and_copy_text() -> None:
    console = AgentConsole()
    e1 = ConsoleEntry("12:00:01", ConsoleEntryKind.TOOL, "read_file", "Opened app.py")
    e2 = ConsoleEntry("12:00:02", ConsoleEntryKind.ERROR, "pytest", "AssertionError: boom")
    console.append(e1)
    console.append(e2)

    assert console.selected_copy_text() == (
        format_console_entry(e2),
        "Copied console entry",
    )

    console.set_text_selection(TextPosition(1, 0), TextPosition(1, 14))
    assert console.selected_copy_text() == (
        "AssertionError",
        "Copied console selection",
    )

    console.select_word(0, 8)
    assert console.selected_copy_text() == ("app", "Copied console selection")

    console.select_all_entries()
    payload, notice = console.selected_copy_text() or ("", "")
    assert "Opened app.py" in payload
    assert "AssertionError: boom" in payload
    assert notice == "Copied 2 console entries"

    console.set_filter("tools")
    assert console.has_selection is False
