from dandy_ide.domain.palette import (
    PALETTE_FILTER_ORDER,
    CommandPalette,
    PaletteCategory,
    PaletteItem,
    match_positions,
    match_score,
)


def test_palette_filters_ranks_and_navigates() -> None:
    items = [
        PaletteItem(
            "file:1",
            PaletteCategory.FILE,
            "workspace.py",
            "dandy_ide/domain/workspace.py",
            "/workspace.py",
        ),
        PaletteItem(
            "spec:1",
            PaletteCategory.SPEC,
            "Add audio feedback",
            "Planning · 1 plan(s)",
            "s1",
        ),
        PaletteItem(
            "cmd:1",
            PaletteCategory.COMMAND,
            "Focus Plan panel",
            "Command",
            "panel_plan",
            "3",
        ),
        PaletteItem(
            "dev:1",
            PaletteCategory.DEVIATION,
            "API drift detected",
            "Unacknowledged",
            "d1",
        ),
    ]
    palette = CommandPalette()
    palette.show(items)
    assert palette.open
    assert len(palette.filtered()) == 4

    palette.set_query("plan")
    results = palette.filtered()
    assert results[0].category == PaletteCategory.COMMAND or results[0].id == "cmd:1"

    palette.set_query("")
    assert palette.move(1) is True
    assert palette.selected_index == 1
    assert palette.move(-1) is True
    assert palette.selected_index == 0

    palette.trigger_impact("Focus Plan panel")
    assert palette.impact.active
    palette.tick(0.05, animated=True)
    assert palette.open_progress > 0.0
    palette.tick(1.0, animated=True)
    assert not palette.impact.active


def test_match_positions_handles_substring_tokens_and_subsequence() -> None:
    assert match_positions("plan", "Focus Plan panel") == (6, 7, 8, 9)
    assert match_positions("focus panel", "Focus Plan panel") == (
        0,
        1,
        2,
        3,
        4,
        11,
        12,
        13,
        14,
        15,
    )
    assert match_positions("wsp", "workspace.py") == (0, 4, 5)
    assert match_positions("", "workspace.py") == ()


def test_palette_tracks_and_clamps_query_cursor() -> None:
    palette = CommandPalette()
    palette.show([])
    assert palette.cursor == 0

    palette.set_query("focus plan")
    assert palette.cursor == 10

    palette.set_cursor(5)
    assert palette.cursor == 5
    palette.set_cursor(-4)
    assert palette.cursor == 0
    palette.set_cursor(99)
    assert palette.cursor == 10

    palette.set_query("focus", cursor=2)
    assert palette.cursor == 2

    palette.close()
    assert palette.cursor == 0



def test_palette_scroll_window_and_category_filter() -> None:
    items = [
        PaletteItem(
            f"file:{index}",
            PaletteCategory.FILE,
            f"module_{index}.py",
            f"pkg/module_{index}.py",
            f"/pkg/module_{index}.py",
        )
        for index in range(15)
    ] + [
        PaletteItem(
            "cmd:1",
            PaletteCategory.COMMAND,
            "Toggle Settings",
            "Command",
            "settings",
            "Ctrl+,",
        )
    ]
    palette = CommandPalette()
    palette.show(items)
    assert palette.scroll_offset == 0

    for _ in range(12):
        palette.move(1, visible_rows=10)
    assert palette.selected_index == 12
    assert palette.scroll_offset == 3

    palette.scroll_by(-2, visible_rows=10)
    assert palette.scroll_offset == 1

    palette.set_category_filter(PaletteCategory.COMMAND)
    assert palette.category_filter == PaletteCategory.COMMAND
    assert len(palette.filtered()) == 1
    assert palette.selected_index == 0
    assert palette.scroll_offset == 0

    palette.close()
    assert palette.category_filter is None
    assert palette.scroll_offset == 0


def test_palette_cycles_categories_and_opens_with_initial_category() -> None:
    palette = CommandPalette()
    palette.show([], category=PaletteCategory.COMMAND)
    assert palette.open is True
    assert palette.category_filter == PaletteCategory.COMMAND

    palette.show([])
    assert palette.category_filter is None
    visited = [palette.category_filter]
    for _ in range(len(PALETTE_FILTER_ORDER)):
        visited.append(palette.cycle_category(1))
    assert tuple(visited[:-1]) == PALETTE_FILTER_ORDER
    assert visited[-1] is None

    assert palette.cycle_category(-1) == PALETTE_FILTER_ORDER[-1]
    assert palette.cycle_category(1) is None


def test_palette_precomputed_search_index_matches_match_score_and_refreshes_on_set_items() -> None:
    items = [
        PaletteItem("1", PaletteCategory.FILE, "layout_spec.py", "ide/renderer/layout_spec.py", "1"),
        PaletteItem("2", PaletteCategory.SPEC, "Spec Performance", "Planning · 1 plan", "2"),
        PaletteItem("3", PaletteCategory.COMMAND, "Toggle Agent Console", "Command", "3"),
        PaletteItem("4", PaletteCategory.SETTING, "Setting: Code Font", "Current: JetBrains Mono", "4"),
    ]
    palette = CommandPalette()
    palette.show(items)

    # Empty query fast-path preserves order and respects category filter.
    assert palette.filtered() == items
    palette.set_category_filter(PaletteCategory.SPEC)
    assert palette.filtered() == [items[1]]
    palette.set_category_filter(None)

    for query in ("spec", "layout", "spec plan", "tac", "jetbrains"):
        palette.set_query(query)
        expected_scored = sorted(
            [
                (score, -idx, item)
                for idx, item in enumerate(items)
                if (score := match_score(query, item)) is not None
            ],
            key=lambda pair: (pair[0], pair[1]),
            reverse=True,
        )
        assert palette.filtered() == [item for _, _, item in expected_scored]

    # Updating items invalidates the precomputed search index.
    new_items = [
        PaletteItem("5", PaletteCategory.FILE, "brand_new_target.py", "src/brand_new_target.py", "5"),
    ]
    palette.set_items(new_items)
    palette.set_query("brand_new")
    assert palette.filtered() == new_items


def test_boundary_aware_fuzzy_ranking_acronyms_stems_and_paths() -> None:
    from dandy_ide.domain.palette import PaletteHistory, parse_palette_query

    # 1. Word-boundary match beats mid-word substring.
    items = [
        PaletteItem("1", PaletteCategory.FILE, "observations.py", "pkg/observations.py", "1"),
        PaletteItem("2", PaletteCategory.FILE, "plan_service.py", "pkg/plan_service.py", "2"),
    ]
    palette = CommandPalette()
    palette.show(items)
    palette.set_query("serv")
    assert [item.id for item in palette.filtered()] == ["2", "1"]

    # 2. Exact stem match beats longer prefix match.
    stem_items = [
        PaletteItem("1", PaletteCategory.FILE, "palette_service.py", "app/palette_service.py", "1"),
        PaletteItem("2", PaletteCategory.FILE, "palette.py", "domain/palette/palette.py", "2"),
    ]
    palette.show(stem_items)
    palette.set_query("palette")
    assert palette.filtered()[0].id == "2"

    # 3. Acronym / boundary fuzzy matching ranks tightly aligned matches ahead of scattered letters.
    acronym_items = [
        PaletteItem("1", PaletteCategory.FILE, "raw_dispatches_applied.py", "a/b.py", "1"),
        PaletteItem("2", PaletteCategory.FILE, "workspace_app.py", "presentation/workspace_app.py", "2"),
        PaletteItem("3", PaletteCategory.FILE, "deviation_inspector.py", "renderer/deviation_inspector.py", "3"),
    ]
    palette.show(acronym_items)
    palette.set_query("wsapp")
    assert palette.filtered()[0].id == "2"
    palette.set_query("devinsp")
    assert palette.filtered()[0].id == "3"

    # 4. Multi-token & path disambiguation highlights both title and subtitle.
    dup_items = [
        PaletteItem("1", PaletteCategory.FILE, "palette.py", "domain/palette/palette.py", "1"),
        PaletteItem("2", PaletteCategory.FILE, "palette.py", "infrastructure/workspace_renderer/palette.py", "2"),
    ]
    palette.show(dup_items)
    palette.set_query("renderer palette")
    ranked = palette.filtered()
    assert ranked[0].id == "2"
    title_pos, sub_pos = palette.match_positions_for(ranked[0])
    assert title_pos == (0, 1, 2, 3, 4, 5, 6)
    assert len(sub_pos) >= len("renderer")

    palette.set_query("infra/pal")
    assert palette.filtered()[0].id == "2"

    # 5. Inline category prefixes & :line parsing.
    parsed_cmd = parse_palette_query(">git push")
    assert parsed_cmd.category_override == PaletteCategory.COMMAND
    assert parsed_cmd.tokens == ("git", "push")

    parsed_line = parse_palette_query("workspace_app.py:42")
    assert parsed_line.category_override == PaletteCategory.FILE
    assert parsed_line.text == "workspace_app.py"
    assert parsed_line.line_number == 42

    parsed_only_line = parse_palette_query(":128")
    assert parsed_only_line.category_override == PaletteCategory.FILE
    assert parsed_only_line.text == ""
    assert parsed_only_line.line_number == 128

    # 6. Priority & frecency history ordering on empty query and round-trip persistence.
    history = PaletteHistory(max_entries=3)
    history.record("a")
    history.record("b")
    history.record("a")
    assert history.bonus("a") > history.bonus("b") > 0
    restored = PaletteHistory(max_entries=3)
    restored.load_dict(history.to_dict())
    assert restored.bonus("a") == history.bonus("a")
    assert restored.bonus("b") == history.bonus("b")

    prioritized = [
        PaletteItem("low", PaletteCategory.SPEC, "Archived Spec", "Archived", "low", priority=-160),
        PaletteItem("high", PaletteCategory.FILE, "active.py", "src/active.py", "high", priority=120),
        PaletteItem("mid", PaletteCategory.COMMAND, "Toggle Settings", "Command", "mid", priority=10),
    ]
    palette.show(prioritized)
    assert [item.id for item in palette.filtered()] == ["high", "mid", "low"]
