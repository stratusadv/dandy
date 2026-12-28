from dandy_ide.domain.explorer import Explorer, FileNode


def tree():
    return FileNode(
        name="root",
        path="/root",
        is_dir=True,
        children=(
            FileNode(
                name="src",
                path="/root/src",
                is_dir=True,
                children=(
                    FileNode(name="main.py", path="/root/src/main.py", is_dir=False),
                ),
            ),
            FileNode(name="README.md", path="/root/README.md", is_dir=False),
        ),
    )


def test_set_root_expands_root_and_flattens():
    explorer = Explorer()
    explorer.set_root(tree())
    rows = explorer.visible_rows()
    assert [node.name for node, depth in rows] == ["src", "README.md"]
    assert rows[0][1] == 0
    assert explorer.selected_path == "/root/src"
    assert explorer.parent_of("/root/src") is None
    assert explorer.parent_of("/root/src/main.py") == tree().children[0]


def test_toggle_dir_expands_and_collapses():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.toggle_dir("/root/src")
    assert [node.name for node, depth in explorer.visible_rows()] == [
        "src",
        "main.py",
        "README.md",
    ]
    assert explorer.visible_rows()[1][1] == 1
    explorer.toggle_dir("/root/src")
    assert [node.name for node, depth in explorer.visible_rows()] == [
        "src",
        "README.md",
    ]


def test_open_file_and_scroll_content_clamps():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.open_file("/root/README.md")
    explorer.set_content("line1\nline2\nline3")
    assert explorer.selected_file == "/root/README.md"
    explorer.scroll_content(5)
    assert explorer.content_scroll == 2
    explorer.scroll_content(-10)
    assert explorer.content_scroll == 0


def test_horizontal_scroll_clamps_animates_and_resets_on_file_switch():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.open_file("/root/src/main.py")
    long_line = "x" * 160
    explorer.set_content(f"short\n{long_line}\nend")
    assert explorer.max_line_length == 160
    assert explorer.horizontal_scroll == 0

    explorer.scroll_horizontal(200, visible_columns=100)
    assert explorer.horizontal_scroll == 64

    explorer.scroll_horizontal(-200, visible_columns=100)
    assert explorer.horizontal_scroll == 0

    explorer.scroll_horizontal(24, animated=True, visible_columns=100)
    assert explorer.target_horizontal_scroll_offset == 24.0
    assert explorer.horizontal_scroll_offset == 0.0
    explorer.tick(0.1, animated=True)
    assert 0.0 < explorer.horizontal_scroll_offset < 24.0
    explorer.tick(2.0, animated=True)
    assert explorer.horizontal_scroll == 24

    explorer.open_file("/root/README.md")
    assert explorer.horizontal_scroll == 0
    assert explorer.target_horizontal_scroll_offset == 0.0


def test_scroll_tree_clamps():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.scroll_tree(100)
    assert explorer.tree_scroll == len(explorer.visible_rows()) - 1
    explorer.scroll_tree(-100)
    assert explorer.tree_scroll == 0
    total = len(explorer.visible_rows())
    explorer.scroll_tree(100, visible_count=2)
    assert explorer.tree_scroll == max(0, total - 2)
    explorer.scroll_tree(100, visible_count=total + 5)
    assert explorer.tree_scroll == 0


def test_empty_explorer_has_no_rows():
    explorer = Explorer()
    assert explorer.visible_rows() == []


def test_open_file_remembers_the_language_for_highlighting():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.open_file("/root/src/main.py")
    assert explorer.language == "python"
    explorer.open_file("/root/README.md")
    assert explorer.language == "markdown"


def test_show_unavailable_names_the_file_and_drops_the_content():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.open_file("/root/src/main.py")
    explorer.set_content("old content")
    explorer.show_unavailable("/root/src/blob.bin")
    assert explorer.unavailable_file == "blob.bin"
    assert explorer.selected_file == "/root/src/blob.bin"
    assert explorer.content == ""
    assert explorer.language == "plain"
    assert explorer.content_scroll == 0


def test_content_and_root_resets_clear_the_unavailable_flag():
    explorer = Explorer()
    explorer.set_root(tree())
    explorer.show_unavailable("/root/blob.bin")
    explorer.set_content("fine now")
    assert explorer.unavailable_file is None
    explorer.set_root(tree())
    explorer.show_unavailable("/root/blob.bin")
    explorer.set_root(None)
    assert explorer.unavailable_file is None
    assert explorer.selected_file is None


def test_visible_rows_and_line_tokens_are_cached_and_invalidated_on_mutation():
    explorer = Explorer()
    explorer.set_root(tree())
    first_rows = explorer.visible_rows()
    assert explorer.visible_rows() is first_rows

    explorer.toggle_dir("/root/src")
    expanded_rows = explorer.visible_rows()
    assert expanded_rows is not first_rows
    assert len(expanded_rows) > len(first_rows)

    explorer.open_file("/root/src/a.py")
    explorer.set_content("    def greet():\n        return 42\n")
    first_tokens = explorer.tokens_for_line(0)
    assert explorer.tokens_for_line(0) is first_tokens
    assert explorer.leading_spaces(0) == 4

    explorer.set_content("x = 1\n")
    assert explorer.tokens_for_line(0) is not first_tokens
    assert explorer.leading_spaces(0) == 0


def test_recent_files_tracks_mru_deduplicates_and_caps_at_thirty():
    from dandy_ide.domain.explorer import MAX_RECENT_FILES, ImageMetadata

    explorer = Explorer()
    explorer.set_root(tree())

    for file_index in range(35):
        explorer.open_file(f"/root/file_{file_index:02d}.py")

    assert len(explorer.recent_files) == MAX_RECENT_FILES == 30
    assert explorer.recent_files[0] == "/root/file_34.py"
    assert explorer.recent_files[-1] == "/root/file_05.py"

    explorer.open_file("/root/file_10.py")
    assert explorer.recent_files[0] == "/root/file_10.py"
    assert explorer.recent_files.count("/root/file_10.py") == 1
    assert len(explorer.recent_files) == 30

    explorer.open_image(
        "/root/logo.png",
        ImageMetadata(
            width=64,
            height=64,
            file_size_bytes=512,
            format_label="PNG",
            has_alpha=True,
        ),
    )
    assert explorer.recent_files[0] == "/root/logo.png"
    assert len(explorer.recent_files) == 30

    explorer.show_unavailable("/root/binary.bin")
    assert "/root/binary.bin" not in explorer.recent_files


def test_recent_files_scroll_and_root_lifecycle_preservation():
    explorer = Explorer()
    explorer.set_recent_files(
        [f"/root/file_{file_index:02d}.py" for file_index in range(25)]
    )
    assert len(explorer.recent_files) == 25

    explorer.set_root(tree())
    assert len(explorer.recent_files) == 25

    explorer.set_root(tree())
    assert len(explorer.recent_files) == 25

    explorer.scroll_recent_files(10, visible_count=15)
    assert explorer.recent_files_scroll == 10
    explorer.scroll_recent_files(20, visible_count=15)
    assert explorer.recent_files_scroll == 10
    explorer.scroll_recent_files(-50, visible_count=15)
    assert explorer.recent_files_scroll == 0

    explorer.prune_recent_files({"/root/file_00.py", "/root/file_02.py"})
    assert explorer.recent_files == ("/root/file_00.py", "/root/file_02.py")

    other_root = FileNode(name="other", path="/other", is_dir=True, children=())
    explorer.set_root(other_root)
    assert explorer.recent_files == ()
    assert explorer.recent_files_scroll == 0


def test_replace_root_preserves_expanded_selection_scroll_and_discovers_new_folders() -> (
    None
):
    explorer = Explorer()
    initial = tree()
    explorer.set_root(initial)
    explorer.expand_dir("/root/pkg")
    explorer.select_path("/root/pkg/a.py")
    explorer.scroll_tree(1)

    assert explorer.replace_root(tree()) is False

    updated = FileNode(
        name="root",
        path="/root",
        is_dir=True,
        children=(
            FileNode(
                name="pkg",
                path="/root/pkg",
                is_dir=True,
                children=(
                    FileNode(
                        name="new_module",
                        path="/root/pkg/new_module",
                        is_dir=True,
                        children=(
                            FileNode(
                                name="__init__.py",
                                path="/root/pkg/new_module/__init__.py",
                                is_dir=False,
                            ),
                        ),
                    ),
                    FileNode(name="a.py", path="/root/pkg/a.py", is_dir=False),
                    FileNode(name="b.py", path="/root/pkg/b.py", is_dir=False),
                ),
            ),
            FileNode(name="README.md", path="/root/README.md", is_dir=False),
        ),
    )
    assert explorer.replace_root(updated) is True
    assert "/root/pkg" in explorer.expanded
    assert explorer.selected_path == "/root/pkg/a.py"
    assert explorer.tree_scroll == 1
    visible_paths = [node.path for node, _depth in explorer.visible_rows()]
    assert "/root/pkg/new_module" in visible_paths


def test_indexed_files_power_deep_search_hierarchy_and_restore_lazy_tree_on_clear() -> (
    None
):
    explorer = Explorer()
    shallow_root = FileNode(
        name="root",
        path="/root",
        is_dir=True,
        children=(
            FileNode(
                name="a",
                path="/root/a",
                is_dir=True,
                children=(),
                children_loaded=False,
            ),
            FileNode(name=".env", path="/root/.env", is_dir=False),
            FileNode(name="README.md", path="/root/README.md", is_dir=False),
        ),
    )
    explorer.set_root(shallow_root)
    explorer.set_indexed_files(
        (
            "README.md",
            "a/b/c/d/deep_module/handler.py",
            "a/b/c/d/deep_module/schema.json",
        )
    )

    searchable = {node.path for node in explorer.searchable_files()}
    assert "/root/a/b/c/d/deep_module/handler.py" in searchable
    assert "/root/.env" in searchable

    explorer.set_search("handler")
    rows = explorer.visible_rows()
    assert [(node.name, depth, node.is_dir) for node, depth in rows] == [
        ("a", 0, True),
        ("b", 1, True),
        ("c", 2, True),
        ("d", 3, True),
        ("deep_module", 4, True),
        ("handler.py", 5, False),
    ]
    assert rows[-1][0].icon_kind == "python"
    assert explorer.selected_path == "/root/a/b/c/d/deep_module/handler.py"

    explorer.set_search(".env")
    assert [node.name for node, _depth in explorer.visible_rows()] == [".env"]

    explorer.clear_search()
    assert [node.name for node, _depth in explorer.visible_rows()] == [
        "a",
        ".env",
        "README.md",
    ]
    assert explorer.expanded == {"/root"}


def test_indexed_tree_search_avoids_pathlib_relative_to_allocations(monkeypatch) -> None:
    from pathlib import Path

    explorer = Explorer()
    root = FileNode(
        name="root",
        path="/root",
        is_dir=True,
        children=(
            FileNode(
                name="pkg",
                path="/root/pkg",
                is_dir=True,
                children=(
                    FileNode(name="spec_view.py", path="/root/pkg/spec_view.py", is_dir=False),
                ),
            ),
            FileNode(name="README.md", path="/root/README.md", is_dir=False),
        ),
    )
    explorer.set_root(root)
    explorer.set_indexed_files(("README.md", "pkg/spec_view.py", "pkg/other.py"))

    def _forbid_relative_to(*_args, **_kwargs):
        raise AssertionError("Path.relative_to should not be called for in-project indexed search")

    monkeypatch.setattr(Path, "relative_to", _forbid_relative_to)

    explorer.set_search("SPEC")
    rows = explorer.visible_rows()
    assert [node.name for node, _depth in rows] == ["pkg", "spec_view.py"]
