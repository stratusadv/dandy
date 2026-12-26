from dandy_ide.domain.agent import ActivityBeat
from dandy_ide.domain.console import (
    CONSOLE_MAX_ENTRIES,
    CONSOLE_MAX_HEIGHT,
    CONSOLE_MIN_HEIGHT,
    AgentConsole,
    ConsoleEntry,
    ConsoleEntryKind,
    console_entry_from_beat,
)


def test_agent_console_toggle_animation_and_unread_tracking():
    console = AgentConsole(transition_seconds=0.20)
    assert console.open is False
    assert console.height_fraction() == 0.0

    console.append(
        ConsoleEntry("12:00:01", ConsoleEntryKind.TOOL, "read_file", "Read README.md")
    )
    console.append(
        ConsoleEntry("12:00:02", ConsoleEntryKind.ERROR, "bash", "Command failed")
    )
    assert console.unread_count == 2
    assert console.unread_errors == 1
    assert console.pulse.active is True

    assert console.toggle(animated=True) is True
    assert console.open is True
    assert console.unread_count == 0
    assert console.unread_errors == 0
    assert console.height_fraction() == 0.0

    console.tick(0.10, animated=True)
    assert 0.0 < console.height_fraction() < 1.0
    console.tick(0.20, animated=True)
    assert console.height_fraction() == 1.0

    assert console.collapse(animated=False) is True
    assert console.open is False
    assert console.height_fraction() == 0.0


def test_agent_console_filters_scrolling_and_height_clamping():
    console = AgentConsole()
    assert console.set_expanded_height(40) == CONSOLE_MIN_HEIGHT
    assert console.set_expanded_height(999) == CONSOLE_MAX_HEIGHT

    entries = [
        ConsoleEntry("12:00:01", ConsoleEntryKind.TOOL, "read_file", "Read file"),
        ConsoleEntry("12:00:02", ConsoleEntryKind.WRITE, "edit_file", "Write file"),
        ConsoleEntry("12:00:03", ConsoleEntryKind.NARRATION, "Agent", "Thinking"),
        ConsoleEntry("12:00:04", ConsoleEntryKind.DEVIATION, "Plan A", "Deviation 1"),
        ConsoleEntry("12:00:05", ConsoleEntryKind.ERROR, "bash", "Test failed"),
        ConsoleEntry("12:00:06", ConsoleEntryKind.TASK, "Plan A", "Started task"),
    ]
    for entry in entries:
        console.append(entry)

    assert len(console.filtered_entries()) == 6
    console.set_filter("tools")
    assert [e.kind for e in console.filtered_entries()] == [
        ConsoleEntryKind.TOOL,
        ConsoleEntryKind.WRITE,
    ]
    console.set_filter("deviations")
    assert [e.kind for e in console.filtered_entries()] == [
        ConsoleEntryKind.DEVIATION,
        ConsoleEntryKind.ERROR,
    ]
    console.set_filter("all")

    assert console.follow_tail is True
    assert console.effective_scroll(visible_rows=3) == 3.0
    console.scroll(-2.0, visible_rows=3, animated=False)
    assert console.follow_tail is False
    assert console.effective_scroll(visible_rows=3) == 1.0

    console.toggle_follow(visible_rows=3, animated=False)
    assert console.follow_tail is True
    assert console.effective_scroll(visible_rows=3) == 3.0

    console.clear()
    assert console.entries == []


def test_console_entry_from_beat_classifies_kinds_and_caps_history():
    read_entry = console_entry_from_beat(
        ActivityBeat(label="read_file", description="Read app.py", kind="tool"),
        timestamp="10:00:00",
    )
    assert read_entry.kind == ConsoleEntryKind.TOOL

    write_entry = console_entry_from_beat(
        ActivityBeat(
            label="edit_file",
            description="Edit app.py",
            kind="tool",
            can_mutate_state=True,
        ),
        timestamp="10:00:01",
    )
    assert write_entry.kind == ConsoleEntryKind.WRITE

    shell_entry = console_entry_from_beat(
        ActivityBeat(
            label="bash",
            description="pytest",
            kind="tool",
            can_affect_system=True,
            is_dangerous=True,
        ),
        timestamp="10:00:02",
    )
    assert shell_entry.kind == ConsoleEntryKind.SHELL
    assert shell_entry.is_dangerous is True

    narration_entry = console_entry_from_beat(
        ActivityBeat(label="Agent", description="Inspecting tests", kind="narration"),
        timestamp="10:00:03",
    )
    assert narration_entry.kind == ConsoleEntryKind.NARRATION

    deviation_entry = console_entry_from_beat(
        ActivityBeat(
            label="Agent",
            description="DEVIATION: API changed",
            kind="narration",
            deviation="API changed",
        ),
        timestamp="10:00:04",
    )
    assert deviation_entry.kind == ConsoleEntryKind.DEVIATION
    assert deviation_entry.message == "API changed"

    console = AgentConsole()
    for number in range(CONSOLE_MAX_ENTRIES + 25):
        console.append(
            ConsoleEntry("10:00:00", ConsoleEntryKind.SYSTEM, "Sys", f"Line {number}")
        )
    assert len(console.entries) == CONSOLE_MAX_ENTRIES
    assert console.entries[-1].message == f"Line {CONSOLE_MAX_ENTRIES + 24}"


def test_scoped_run_tests_beat_renders_as_dangerous_shell_entry():
    beat = ActivityBeat(
        label="run_tests",
        description="tests/infrastructure/test_dandy_agent.py",
        kind="tool",
        can_mutate_state=False,
        is_dangerous=True,
        can_affect_system=True,
    )
    entry = console_entry_from_beat(beat, timestamp="10:00:05")
    assert entry.kind == ConsoleEntryKind.SHELL
    assert entry.kind.badge == "SHELL"
    assert entry.is_dangerous is True
    assert entry.can_mutate_state is False
    assert entry.message == "tests/infrastructure/test_dandy_agent.py"


def test_console_entry_from_beat_flattens_multiline_commands():
    beat = ActivityBeat(
        label="Running",
        description="python - <<'EOF'\nimport pygame\npygame.font.init()\nEOF",
        kind="tool",
        can_affect_system=True,
    )
    entry = console_entry_from_beat(beat, timestamp="23:25:33")
    assert entry.kind == ConsoleEntryKind.SHELL
    assert "\n" not in entry.message
    assert entry.message == "python - <<'EOF' import pygame pygame.font.init() EOF"


def test_scroll_down_while_following_keeps_follow_tail_at_bottom():
    console = AgentConsole()
    for index in range(50):
        console.append(
            ConsoleEntry("12:00:00", ConsoleEntryKind.SYSTEM, "Agent", f"Line {index}")
        )

    assert console.follow_tail is True
    assert console.scroll_offset == 0.0

    console.scroll(3.0, visible_rows=8, animated=True)
    assert console.follow_tail is True
    assert console.scroll_offset == 42.0
    assert console.target_scroll_offset == 42.0
    assert console.effective_scroll(visible_rows=8) == 42.0


def test_toggle_follow_off_freezes_at_tail_instead_of_jumping_to_stale_offset():
    console = AgentConsole()
    for index in range(50):
        console.append(
            ConsoleEntry("12:00:00", ConsoleEntryKind.SYSTEM, "Agent", f"Line {index}")
        )

    assert console.follow_tail is True
    assert console.toggle_follow(visible_rows=8, animated=True) is False
    assert console.scroll_offset == 42.0
    assert console.target_scroll_offset == 42.0
    assert console.effective_scroll(visible_rows=8) == 42.0


def test_scroll_clamps_stale_offset_when_visible_rows_grows():
    console = AgentConsole()
    for index in range(50):
        console.append(
            ConsoleEntry("12:00:00", ConsoleEntryKind.SYSTEM, "Agent", f"Line {index}")
        )

    # Simulate scrolling up while the console was still animating open (visible_rows=2).
    console.scroll(-2.0, visible_rows=2, animated=False)
    assert console.follow_tail is False
    assert console.target_scroll_offset == 46.0

    # Once fully expanded (visible_rows=8, limit=42), scrolling up should start from 42.
    console.scroll(-2.0, visible_rows=8, animated=False)
    assert console.follow_tail is False
    assert console.target_scroll_offset == 40.0
    assert console.effective_scroll(visible_rows=8) == 40.0


def test_re_enabling_follow_syncs_scroll_offset_immediately():
    console = AgentConsole(transition_seconds=0.0)
    for index in range(50):
        console.append(
            ConsoleEntry("12:00:00", ConsoleEntryKind.SYSTEM, "Agent", f"Line {index}")
        )
    console.pulse.remaining = 0.0
    console.scroll(-20.0, visible_rows=8, animated=False)
    assert console.follow_tail is False

    assert console.toggle_follow(visible_rows=8, animated=True) is True
    assert console.scroll_offset == 42.0
    assert console.target_scroll_offset == 42.0
    assert console.is_animating is False
