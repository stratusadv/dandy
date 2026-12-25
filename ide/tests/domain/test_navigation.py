from dandy_ide.domain.navigation import NavigationHistory, NavigationLocation


def test_navigation_location_same_target_respects_panel_and_mode():
    explore_a_top = NavigationLocation(
        panel="explore", explore_mode="files", file_path="/p/a.py", viewer_line=0
    )
    explore_a_mid = NavigationLocation(
        panel="explore", explore_mode="files", file_path="/p/a.py", viewer_line=42
    )
    explore_b = NavigationLocation(
        panel="explore", explore_mode="files", file_path="/p/b.py", viewer_line=0
    )
    explore_changes = NavigationLocation(
        panel="explore", explore_mode="changes", change_key="unstaged:a.py"
    )

    assert explore_a_top.same_target(explore_a_mid) is True
    assert explore_a_top.same_target(explore_b) is False
    assert explore_a_top.same_target(explore_changes) is False


def test_navigation_history_records_dedupes_caps_and_pops():
    history = NavigationHistory(max_entries=3)
    a = NavigationLocation(panel="explore", file_path="/p/a.py")
    b = NavigationLocation(panel="discover", chat_id="c-1")
    c = NavigationLocation(panel="spec", spec_id="s-1")
    d = NavigationLocation(panel="plan", spec_id="s-1", plan_id="p-1")
    e = NavigationLocation(panel="explore", file_path="/p/b.py")

    assert history.can_go_back is False
    assert history.record_transition(a, a) is False
    assert history.depth == 0

    assert history.record_transition(a, b) is True
    assert history.record_transition(b, c) is True
    assert history.record_transition(c, d) is True
    assert history.record_transition(d, e) is True
    assert history.depth == 3
    assert history.pop() == d
    assert history.pop() == c
    assert history.pop() == b
    assert history.pop() is None
    assert history.can_go_back is False
