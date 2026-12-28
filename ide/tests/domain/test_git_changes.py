from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNSTAGED,
    CHANGE_SCOPE_UNTRACKED,
    DIFF_KIND_ADD,
    DIFF_KIND_CONTEXT,
    DIFF_KIND_HUNK,
    DIFF_KIND_META,
    DIFF_KIND_REMOVE,
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    GUTTER_ADDED,
    GUTTER_MODIFIED,
    Explorer,
    GitChangesState,
    build_untracked_diff,
    build_untracked_gutter_changes,
    parse_gutter_changes,
    parse_porcelain_status,
    parse_unified_diff,
)


def test_parse_porcelain_status_groups_and_dual_entries():
    output = "\n".join(
        [
            "MM app/service.py",
            "A  app/new_file.py",
            " D old/removed.py",
            "R  old/name.py -> new/name.py",
            'M  "docs/my notes.md"',
            "?? notes/todo.md",
            "!! ignored.log",
            "UU conflict.py",
        ]
    )
    items = parse_porcelain_status(output)

    staged = [item for item in items if item.scope == CHANGE_SCOPE_STAGED]
    unstaged = [item for item in items if item.scope == CHANGE_SCOPE_UNSTAGED]
    untracked = [item for item in items if item.scope == CHANGE_SCOPE_UNTRACKED]

    assert [(item.path, item.status_code) for item in staged] == [
        ("app/new_file.py", "A"),
        ("app/service.py", "M"),
        ("docs/my notes.md", "M"),
        ("new/name.py", "R"),
    ]
    renamed = next(item for item in staged if item.path == "new/name.py")
    assert renamed.original_path == "old/name.py"

    assert [(item.path, item.status_code) for item in unstaged] == [
        ("app/service.py", "M"),
        ("conflict.py", "U"),
        ("old/removed.py", "D"),
    ]
    assert [(item.path, item.status_code) for item in untracked] == [
        ("notes/todo.md", "?"),
    ]
    assert all(item.path != "ignored.log" for item in items)


def test_parse_unified_diff_tracks_line_numbers_hunks_and_counts():
    diff_text = "\n".join(
        [
            "diff --git a/demo.py b/demo.py",
            "index 1111111..2222222 100644",
            "--- a/demo.py",
            "+++ b/demo.py",
            "@@ -1,3 +1,4 @@",
            " a = 1",
            "-b = 2",
            "+b = 20",
            "+c = 30",
            " d = 4",
            "@@ -10,2 +11,2 @@ def helper():",
            "-return False",
            "+return True",
            "\\ No newline at end of file",
        ]
    )
    parsed = parse_unified_diff(diff_text)
    assert parsed.is_binary is False
    assert parsed.additions == 3
    assert parsed.deletions == 2
    assert parsed.hunk_indices == (0, 6)

    assert parsed.lines[0].kind == DIFF_KIND_HUNK
    assert parsed.lines[1] == parsed.lines[1].__class__(
        kind=DIFF_KIND_CONTEXT, text="a = 1", old_line=1, new_line=1
    )
    assert parsed.lines[2] == parsed.lines[2].__class__(
        kind=DIFF_KIND_REMOVE, text="b = 2", old_line=2, new_line=None
    )
    assert parsed.lines[3] == parsed.lines[3].__class__(
        kind=DIFF_KIND_ADD, text="b = 20", old_line=None, new_line=2
    )
    assert parsed.lines[4] == parsed.lines[4].__class__(
        kind=DIFF_KIND_ADD, text="c = 30", old_line=None, new_line=3
    )
    assert parsed.lines[5] == parsed.lines[5].__class__(
        kind=DIFF_KIND_CONTEXT, text="d = 4", old_line=3, new_line=4
    )
    assert parsed.lines[7].old_line == 10
    assert parsed.lines[8].new_line == 11
    assert parsed.lines[9].kind == DIFF_KIND_META


def test_parse_unified_diff_binary_and_rename_preamble():
    binary_diff = "Binary files a/icon.png and b/icon.png differ\n"
    parsed_binary = parse_unified_diff(binary_diff)
    assert parsed_binary.is_binary is True
    assert parsed_binary.additions == 0
    assert parsed_binary.deletions == 0
    assert len(parsed_binary.lines) == 1

    rename_only = "\n".join(
        [
            "diff --git a/old.py b/new.py",
            "similarity index 100%",
            "rename from old.py",
            "rename to new.py",
        ]
    )
    parsed_rename = parse_unified_diff(rename_only)
    assert parsed_rename.is_binary is False
    assert [line.text for line in parsed_rename.lines] == [
        "rename from old.py",
        "rename to new.py",
    ]
    assert parse_unified_diff("").lines == ()


def test_build_untracked_diff_for_content_and_empty_file():
    parsed = build_untracked_diff("first\nsecond\n")
    assert parsed.additions == 2
    assert parsed.deletions == 0
    assert parsed.hunk_indices == (0,)
    assert parsed.lines[0].kind == DIFF_KIND_HUNK
    assert parsed.lines[1].kind == DIFF_KIND_ADD
    assert parsed.lines[1].new_line == 1
    assert parsed.lines[2].new_line == 2

    empty = build_untracked_diff("")
    assert empty.additions == 0
    assert empty.hunk_indices == ()
    assert empty.lines[0].kind == DIFF_KIND_META


def test_parse_gutter_changes_classifies_added_modified_and_deleted_in_u0_diff():
    diff_text = "\n".join(
        [
            "diff --git a/demo.py b/demo.py",
            "--- a/demo.py",
            "+++ b/demo.py",
            "@@ -1,1 +0,0 @@",
            "-removed_top",
            "@@ -3,0 +3,2 @@",
            "+added_3",
            "+added_4",
            "@@ -6,1 +8,2 @@",
            "-old_8",
            "+mod_8",
            "+added_9",
            "@@ -12,2 +14,1 @@",
            "-old_14a",
            "-old_14b",
            "+mod_14",
            "@@ -20,2 +19,0 @@",
            "-deleted_after_19a",
            "-deleted_after_19b",
        ]
    )
    gutter = parse_gutter_changes(diff_text)
    assert gutter.has_deletion_at_top() is True
    assert gutter.has_deletion_after(19) is True
    assert gutter.kind_for_line(3) == GUTTER_ADDED
    assert gutter.kind_for_line(4) == GUTTER_ADDED
    assert gutter.kind_for_line(8) == GUTTER_MODIFIED
    assert gutter.kind_for_line(9) == GUTTER_ADDED
    assert gutter.kind_for_line(14) == GUTTER_MODIFIED
    assert gutter.kind_for_line(15) is None
    assert gutter.added_count == 3
    assert gutter.modified_count == 2
    assert gutter.deletion_marker_count == 2


def test_parse_gutter_changes_handles_context_diff_binary_and_untracked():
    context_diff = "\n".join(
        [
            "@@ -1,5 +1,3 @@",
            " line1",
            " line2",
            " line3",
            "-line4",
            "-line5",
        ]
    )
    gutter = parse_gutter_changes(context_diff)
    assert gutter.has_deletion_after(3) is True
    assert gutter.added_count == 0
    assert gutter.modified_count == 0

    assert parse_gutter_changes("Binary files a/x.png and b/x.png differ\n").is_empty
    assert parse_gutter_changes("").is_empty

    untracked = build_untracked_gutter_changes(3)
    assert untracked.added_count == 3
    assert untracked.kind_for_line(1) == GUTTER_ADDED
    assert untracked.kind_for_line(3) == GUTTER_ADDED
    assert build_untracked_gutter_changes(0).is_empty


def test_git_changes_state_selection_filter_hunks_and_scroll():
    state = GitChangesState()
    items = parse_porcelain_status(
        "\n".join(
            [
                "M  src/alpha.py",
                " M src/beta.py",
                "?? notes/gamma.md",
            ]
        )
    )
    state.set_changes(items, is_git_repo=True)
    assert state.is_git_repo is True
    assert state.status_by_path == {
        "src/alpha.py": "M",
        "src/beta.py": "M",
        "notes/gamma.md": "?",
    }
    rows = state.visible_rows()
    assert rows[0] == ("section", "STAGED (1)")
    assert rows[2] == ("section", "UNSTAGED (1)")
    assert rows[4] == ("section", "UNTRACKED (1)")

    assert state.selected_item().key == "staged:src/alpha.py"
    assert state.move_selection(1).key == "unstaged:src/beta.py"
    assert state.move_selection(1).key == "untracked:notes/gamma.md"
    assert state.move_selection(-1).key == "unstaged:src/beta.py"

    state.set_search("gamma")
    assert [item.path for item in state.filtered_items()] == ["notes/gamma.md"]
    assert state.selected_item().path == "notes/gamma.md"
    state.set_search("")

    parsed = parse_unified_diff(
        "\n".join(
            [
                "@@ -1,2 +1,2 @@",
                "-old",
                "+new",
                "@@ -20,2 +20,2 @@",
                "-old2",
                "+new2",
            ]
        )
    )
    state.set_diff(parsed, language="python")
    assert state.current_hunk_position() == (1, 2)
    assert state.jump_hunk(1, animated=False) == 3
    assert state.current_hunk_position() == (2, 2)
    assert state.jump_hunk(1, animated=False) == 0
    assert state.jump_hunk(-1, animated=False) == 3

    state.scroll_diff_horizontal(10, animated=True)
    assert state.target_diff_horizontal_scroll_offset == 10.0
    state.tick(0.5, animated=True)
    assert state.diff_horizontal_scroll_offset > 0.0
    state.tick(1.0, animated=False)
    assert state.diff_horizontal_scroll_offset == 10.0


def test_explorer_mode_switching_and_active_scroll_properties():
    explorer = Explorer()
    assert explorer.mode == EXPLORE_MODE_FILES
    assert explorer.is_changes_mode is False
    assert explorer.is_showing_diff is False

    assert explorer.toggle_mode() == EXPLORE_MODE_CHANGES
    assert explorer.is_changes_mode is True
    assert explorer.is_showing_diff is True

    explorer.git_changes.show_diff = False
    assert explorer.is_showing_diff is False
    assert explorer.set_mode(EXPLORE_MODE_FILES) == EXPLORE_MODE_FILES


def test_git_changes_recent_items_orders_by_last_modified_descending():
    from dandy_ide.domain.explorer.git_changes import (
        CHANGE_SCOPE_STAGED,
        CHANGE_SCOPE_UNSTAGED,
        CHANGE_SCOPE_UNTRACKED,
        GitChangeItem,
    )

    state = GitChangesState()
    state.set_changes(
        (
            GitChangeItem("alpha.py", "M", CHANGE_SCOPE_STAGED, modified_at=100.0),
            GitChangeItem("deleted.py", "D", CHANGE_SCOPE_UNSTAGED, modified_at=None),
            GitChangeItem("middle.py", "M", CHANGE_SCOPE_UNSTAGED, modified_at=250.0),
            GitChangeItem("zebra.py", "?", CHANGE_SCOPE_UNTRACKED, modified_at=500.0),
        ),
        is_git_repo=True,
    )
    assert [item.path for item in state.recent_items()] == [
        "zebra.py",
        "middle.py",
        "alpha.py",
        "deleted.py",
    ]


def test_directory_status_aggregation_propagates_with_severity_priority():
    from dandy_ide.domain.explorer.git_changes import aggregate_directory_statuses

    aggregated = aggregate_directory_statuses(
        {
            "pkg/domain/icons/style.py": "?",
            "pkg/domain/icons/manifest.py": "A",
            "pkg/infra/fonts.py": "M",
            "pkg/ui/legacy.py": "D",
            "pkg/ui/view.py": "M",
            "README.md": "M",
        }
    )
    assert aggregated == {
        "pkg": "D",
        "pkg/domain": "?",
        "pkg/domain/icons": "?",
        "pkg/infra": "M",
        "pkg/ui": "D",
    }

    state = GitChangesState()
    items = parse_porcelain_status(
        "\n".join(
            [
                "?? pkg/new_dir/file.py",
                " M pkg/mod_dir/sub/edited.py",
            ]
        )
    )
    state.set_changes(items, is_git_repo=True)
    assert state.directory_status_by_path == {
        "pkg": "M",
        "pkg/new_dir": "?",
        "pkg/mod_dir": "M",
        "pkg/mod_dir/sub": "M",
    }
    state.reset()
    assert state.directory_status_by_path == {}


def test_git_models_parsing_hunk_patch_and_slugify():
    from dandy_ide.domain.explorer.git_models import (
        GitAheadBehind,
        build_hunk_patch,
        parse_ahead_behind,
        parse_branch_list,
        parse_commit_log,
        slugify_branch_name,
    )

    ab = parse_ahead_behind("2\t5\n")
    assert ab == GitAheadBehind(ahead=5, behind=2, has_upstream=True)
    assert ab.badge_text == "↑5 ↓2"
    assert parse_ahead_behind("") == GitAheadBehind()
    assert GitAheadBehind().badge_text == ""

    branches = parse_branch_list(
        " \tfeat/alpha\torigin/feat/alpha\t[ahead 1, behind 2]\n"
        "*\tmain\torigin/main\t\n"
    )
    assert len(branches) == 2
    assert branches[0].name == "main"
    assert branches[0].is_current is True
    assert branches[1].name == "feat/alpha"
    assert branches[1].ahead == 1
    assert branches[1].behind == 2

    commits = parse_commit_log(
        "aaaa1111\x1faaaa111\x1fAdd git workflow\x1fJane\x1f2 minutes ago\n"
        "bbbb2222\x1fbbbb222\x1fInitial commit\x1fJane\x1f1 day ago\n",
        unpushed_shas=frozenset({"aaaa1111"}),
    )
    assert len(commits) == 2
    assert commits[0].unpushed is True
    assert commits[1].unpushed is False
    assert commits[0].short_sha == "aaaa111"

    raw_diff = (
        "diff --git a/demo.py b/demo.py\n"
        "--- a/demo.py\n"
        "+++ b/demo.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-a = 1\n"
        "+a = 2\n"
        "@@ -10,2 +10,2 @@\n"
        "-b = 1\n"
        "+b = 2\n"
    )
    hunk0 = build_hunk_patch(raw_diff, 0)
    hunk1 = build_hunk_patch(raw_diff, 1)
    assert hunk0 is not None and "+a = 2" in hunk0 and "+b = 2" not in hunk0
    assert hunk1 is not None and "+b = 2" in hunk1 and "+a = 2" not in hunk1
    assert build_hunk_patch(raw_diff, 2) is None
    assert build_hunk_patch("", 0) is None

    assert slugify_branch_name("Full Git Integration!") == "spec/full-git-integration"
    assert slugify_branch_name("   ") == "spec/work"


def test_git_changes_state_branches_history_and_commit_helpers():
    from dandy_ide.domain.explorer.git_changes import EXPLORE_MODE_HISTORY
    from dandy_ide.domain.explorer.git_models import GitBranch, GitCommit

    explorer = Explorer()
    state = explorer.git_changes
    state.branches = (
        GitBranch("main", is_current=True),
        GitBranch("feat/git-ui"),
        GitBranch("fix/scroll"),
    )
    state.branch_filter = "git"
    assert [b.name for b in state.filtered_branches()] == ["feat/git-ui"]

    commits = (
        GitCommit("1111111", "1111111", "Add commit box", "Dev", "1m ago", unpushed=True),
        GitCommit("2222222", "2222222", "Initial setup", "Dev", "2h ago", unpushed=False),
    )
    state.set_commits(commits)
    assert state.selected_commit() == commits[0]
    state.history_search_query = "initial"
    assert [c.sha for c in state.filtered_commits()] == ["2222222"]
    state.history_search_query = ""

    explorer.set_mode(EXPLORE_MODE_HISTORY)
    assert explorer.is_history_mode is True
    assert explorer.is_showing_diff is True


def test_git_changes_diff_scrolling_supports_explicit_commit_diff_and_commit_list_visibility():
    state = GitChangesState()
    short_diff = parse_unified_diff(
        "\n".join(["@@ -1,2 +1,2 @@", "-a = 1", "+a = 2"])
    )
    long_lines = ["@@ -1,20 +1,20 @@"]
    long_lines.extend(f"+line_{i} = {'x' * 120}" for i in range(1, 21))
    long_lines.append("@@ -40,10 +40,10 @@")
    long_lines.extend(f"+tail_{i} = {i}" for i in range(1, 11))
    commit_diff = parse_unified_diff("\n".join(long_lines))

    state.scroll_diff(15, animated=False, diff=commit_diff)
    assert state.diff_scroll_offset == 15.0
    state.scroll_diff_horizontal(40, animated=False, visible_columns=60, diff=commit_diff)
    assert state.diff_horizontal_scroll_offset == 40.0
    assert state.jump_hunk(1, animated=False, diff=commit_diff) == commit_diff.hunk_indices[1]
    assert state.current_hunk_position(diff=commit_diff) == (2, 2)
    state.jump_diff_end(animated=False, diff=commit_diff)
    assert state.diff_scroll_offset == float(len(commit_diff.lines) - 1)

    state.set_changes((), is_git_repo=True, reset_diff_scroll=False)
    assert state.diff_scroll_offset == float(len(commit_diff.lines) - 1)

    state.set_diff(short_diff, language="python")
    state.scroll_diff(25, animated=False, diff=commit_diff)
    assert state.diff_scroll_offset == 25.0

    state.commit_list_scroll = 0
    state.ensure_commit_visible(20)
    assert state.commit_list_scroll == 6
    state.ensure_commit_visible(2)
    assert state.commit_list_scroll == 2


def test_parse_unified_diff_handles_multi_file_and_word_diff_spans():
    from dandy_ide.domain.explorer.git_diff_parser import (
        DIFF_KIND_FILE,
        build_side_by_side_rows,
        source_line_for_diff_index,
        split_multi_file_diff,
    )

    multi_diff = "\n".join(
        [
            "diff --git a/alpha.py b/alpha.py",
            "index 111..222 100644",
            "--- a/alpha.py",
            "+++ b/alpha.py",
            "@@ -1,2 +1,2 @@",
            "-value = compute_old(1)",
            "+value = compute_new(1)",
            " return value",
            "diff --git a/beta.py b/beta.py",
            "index 333..444 100644",
            "--- a/beta.py",
            "+++ b/beta.py",
            "@@ -5,1 +5,2 @@",
            " keep = True",
            "+extra = False",
        ]
    )
    parsed = parse_unified_diff(multi_diff)
    assert parsed.additions == 2
    assert parsed.deletions == 1
    file_headers = [line.text for line in parsed.lines if line.kind == DIFF_KIND_FILE]
    assert file_headers == ["alpha.py", "beta.py"]
    assert all(not line.text.startswith(("++ b/", "-- a/")) for line in parsed.lines)

    removed_line = next(line for line in parsed.lines if line.kind == DIFF_KIND_REMOVE)
    added_line = next(
        line for line in parsed.lines if line.kind == DIFF_KIND_ADD and "compute_new" in line.text
    )
    assert removed_line.word_spans
    assert added_line.word_spans
    assert removed_line.text[removed_line.word_spans[0][0] : removed_line.word_spans[0][1]] == "compute_old"
    assert added_line.text[added_line.word_spans[0][0] : added_line.word_spans[0][1]] == "compute_new"

    sections = split_multi_file_diff(multi_diff)
    assert [path for path, _text in sections] == ["alpha.py", "beta.py"]

    side_rows = build_side_by_side_rows(parsed)
    paired_row = next(
        row
        for row in side_rows
        if row.left is not None
        and row.right is not None
        and row.left.kind == DIFF_KIND_REMOVE
        and row.right.kind == DIFF_KIND_ADD
    )
    assert paired_row.left.text == "value = compute_old(1)"
    assert paired_row.right.text == "value = compute_new(1)"

    assert source_line_for_diff_index(parsed, 0) == 1


def test_build_hunk_patch_preserves_removed_lines_starting_with_double_dash():
    from dandy_ide.domain.explorer.git_models import build_hunk_patch

    raw_diff = (
        "diff --git a/notes.sql b/notes.sql\n"
        "--- a/notes.sql\n"
        "+++ b/notes.sql\n"
        "@@ -1,3 +1,2 @@\n"
        " SELECT 1;\n"
        "--- comment line\n"
        " SELECT 2;\n"
    )
    patch = build_hunk_patch(raw_diff, 0)
    assert patch is not None
    assert "--- comment line\n" in patch
    assert " SELECT 2;\n" in patch


def test_build_selected_lines_patch_stages_and_unstages_subset_of_hunk():
    from dandy_ide.domain.explorer.git_models import build_selected_lines_patch

    raw_diff = (
        "diff --git a/sample.py b/sample.py\n"
        "--- a/sample.py\n"
        "+++ b/sample.py\n"
        "@@ -1,4 +1,6 @@\n"
        " a = 1\n"
        "+b = 2\n"
        "+c = 3\n"
        " d = 4\n"
    )
    parsed = parse_unified_diff(raw_diff)
    add_b_idx = next(i for i, line in enumerate(parsed.lines) if line.text == "b = 2")
    forward_patch = build_selected_lines_patch(raw_diff, {add_b_idx}, reverse=False)
    assert forward_patch is not None
    assert "+b = 2\n" in forward_patch
    assert "+c = 3\n" not in forward_patch

    reverse_patch = build_selected_lines_patch(raw_diff, {add_b_idx}, reverse=True)
    assert reverse_patch is not None
    assert "+b = 2\n" in reverse_patch
    assert " c = 3\n" in reverse_patch


def test_parse_remote_branches_commit_refs_stashes_and_gutter_hunks():
    from dandy_ide.domain.explorer.git_models import (
        parse_branch_list,
        parse_commit_files_summary,
        parse_commit_log,
        parse_stash_list,
    )

    branch_output = (
        "*\tmain\torigin/main\t[ahead 2]\trefs/heads/main\n"
        " \tfeat/x\t\t\trefs/heads/feat/x\n"
        " \torigin/HEAD\t\t\trefs/remotes/origin/HEAD\n"
        " \torigin/release\t\t\trefs/remotes/origin/release\n"
    )
    branches = parse_branch_list(branch_output)
    assert [(b.name, b.is_remote, b.ahead) for b in branches] == [
        ("main", False, 2),
        ("feat/x", False, 0),
        ("origin/release", True, 0),
    ]

    log_output = (
        "aaaa1111\x1faaaa111\x1fMerge branch 'feat'\x1fDev\x1f2m ago\x1fHEAD -> main, tag: v1.0\x1f1111 2222\n"
    )
    commits = parse_commit_log(log_output)
    assert commits[0].is_merge is True
    assert commits[0].refs == ("main", "v1.0")

    stash_output = (
        "stash@{0}\x1fWIP on main: abc123 work in progress\x1f3 minutes ago\n"
        "stash@{1}\x1fOn feat/a: quick save\x1f1 hour ago\n"
    )
    stashes = parse_stash_list(stash_output)
    assert len(stashes) == 2
    assert stashes[0].branch == "main"
    assert stashes[1].message == "quick save"

    files = parse_commit_files_summary(
        "M\tapp.py\nR100\told.py\tnew.py\n",
        "4\t1\tapp.py\n0\t0\tnew.py\n",
    )
    assert [(f.path, f.status_code, f.additions, f.deletions, f.old_path) for f in files] == [
        ("app.py", "M", 4, 1, None),
        ("new.py", "R", 0, 0, "old.py"),
    ]

    gutter = parse_gutter_changes(
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -2,1 +2,2 @@\n-old\n+new1\n+new2\n"
    )
    hunk = gutter.hunk_at_line(2)
    assert hunk is not None
    assert hunk.old_lines == ("old",)
    assert hunk.new_lines == ("new1", "new2")
    assert "--- a/a.py" in hunk.raw_patch
    assert gutter.next_hunk_line(1, 1) == 2
