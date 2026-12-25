import pytest

from dandy_ide.application.explorer_service import ExplorerService
from dandy_ide.domain.exceptions import DocumentNotReadableExternalError
from dandy_ide.domain.explorer import (
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    GUTTER_ADDED,
    GUTTER_MODIFIED,
    IMAGE_BACKDROP_CHECKER,
    IMAGE_BACKDROP_DARK,
    IMAGE_ZOOM_MODE_FIT,
    IMAGE_ZOOM_MODE_MANUAL,
    FileNode,
    GitStatusResult,
    ImageMetadata,
)
from tests.fakes import StubCodeRepository, StubDocumentRepository, StubFileTreeRepository


class FakeFileTree(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(
            name="root",
            path=path,
            is_dir=True,
            children=(
                FileNode(name="main.py", path=f"{path}/main.py", is_dir=False),
                FileNode(name="notes.md", path=f"{path}/notes.md", is_dir=False),
            ),
        )


class FakeDocuments(StubDocumentRepository):
    def __init__(self, unreadable=(), contents=None):
        self.unreadable = set(unreadable)
        self.contents = dict(contents or {})
        self.saved = {}

    def load(self, path: str) -> str:
        if path in self.unreadable:
            raise DocumentNotReadableExternalError(path)
        if path in self.contents:
            return self.contents[path]
        return "print('hi')\nline2\nline3"

    def save(self, path: str, text: str) -> None:
        self.saved[path] = text


class FakeImages:
    def __init__(self, metadata_by_path=None, unreadable=()):
        self.metadata_by_path = dict(metadata_by_path or {})
        self.unreadable = set(unreadable)

    def inspect(self, path: str) -> ImageMetadata:
        if path in self.unreadable or path not in self.metadata_by_path:
            raise DocumentNotReadableExternalError(path)
        return self.metadata_by_path[path]


class FakeCodeRepo(StubCodeRepository):
    def __init__(
        self,
        porcelain: str | None = "",
        diffs=None,
        head_diffs=None,
        commit_log: str = "",
        commit_diffs=None,
    ):
        self.porcelain = porcelain
        self.diffs = dict(diffs or {})
        self.head_diffs = dict(head_diffs or {})
        self.commit_log = commit_log
        self.commit_diffs = dict(commit_diffs or {})
        self.diff_calls = []
        self.diff_head_calls = []
        self.log_limits = []

    def current_branch(self) -> str | None:
        return "main" if self.porcelain is not None else None

    def status(self) -> str:
        return self.porcelain or ""

    def porcelain_status(self) -> str | None:
        return self.porcelain

    def diff(self, path: str | None = None, staged: bool = False) -> str:
        self.diff_calls.append((path, staged))
        return self.diffs.get((path, staged), "")

    def diff_head(self, path: str) -> str:
        self.diff_head_calls.append(path)
        return self.head_diffs.get(path, "")

    def log(self, limit: int = 50) -> str:
        self.log_limits.append(limit)
        return self.commit_log

    def show_commit(self, sha: str) -> tuple[str, str]:
        return self.commit_diffs.get(sha, (sha[:7], ""))

    def read(self, path: str) -> str:
        return ""


def build_service(
    unreadable=(),
    code_repository=None,
    contents=None,
    image_repository=None,
):
    documents = FakeDocuments(unreadable, contents=contents)
    return (
        ExplorerService(
            FakeFileTree(),
            documents,
            code_repository=code_repository,
            image_repository=image_repository,
        ),
        documents,
    )


def test_open_file_stores_content_and_language():
    service, _ = build_service()
    service.load_project("/root")
    service.open_file("/root/main.py")
    assert service.explorer.content == "print('hi')\nline2\nline3"
    assert service.explorer.language == "python"
    assert service.explorer.unavailable_file is None


def test_unreadable_file_becomes_viewer_state_instead_of_raising():
    service, _ = build_service(unreadable={"/root/blob.bin"})
    service.load_project("/root")
    service.open_file("/root/main.py")
    service.open_file("/root/blob.bin")
    assert service.explorer.unavailable_file == "blob.bin"
    assert service.explorer.content == ""


def test_a_readable_file_afterwards_clears_the_unavailable_state():
    service, _ = build_service(unreadable={"/root/blob.bin"})
    service.load_project("/root")
    service.open_file("/root/blob.bin")
    service.open_file("/root/main.py")
    assert service.explorer.unavailable_file is None
    assert "print('hi')" in service.explorer.content


def test_search_filter_and_resize_width():
    service, _ = build_service()
    service.load_project("/root")
    service.set_search("notes")
    names = [node.name for node, _ in service.explorer.visible_rows()]
    assert "notes.md" in names
    assert "main.py" not in names

    assert service.set_tree_width(340) == 340
    assert service.set_tree_width(20) == 160


@pytest.mark.parametrize("path", ["/root/blob.bin", "/root/tool.exe"])
def test_every_unreadable_path_reports_its_own_name(path):
    service, _ = build_service(unreadable={path})
    service.load_project("/root")
    service.open_file(path)
    assert service.explorer.unavailable_file == path.rsplit("/", 1)[-1]


def test_git_changes_mode_loads_staged_unstaged_and_untracked_diffs():
    staged_diff = "\n".join(
        [
            "diff --git a/main.py b/main.py",
            "@@ -1,2 +1,3 @@",
            " a = 1",
            "+b = 2",
            "@@ -10,1 +11,2 @@",
            "+c = 3",
        ]
    )
    unstaged_diff = "\n".join(
        [
            "diff --git a/notes.md b/notes.md",
            "@@ -1,1 +1,2 @@",
            "-old",
            "+new",
        ]
    )
    repo = FakeCodeRepo(
        porcelain="M  main.py\n M notes.md\n?? extra.py\n?? blob.bin",
        diffs={
            ("main.py", True): staged_diff,
            ("notes.md", False): unstaged_diff,
        },
        head_diffs={"main.py": staged_diff},
    )
    service, _ = build_service(
        unreadable={"/root/blob.bin"},
        code_repository=repo,
        contents={"/root/extra.py": "x = 1\ny = 2\n"},
    )
    service.load_project("/root")

    assert service.explorer.mode == EXPLORE_MODE_FILES
    assert len(service.explorer.git_changes.items) == 4

    assert service.set_mode(EXPLORE_MODE_CHANGES) == EXPLORE_MODE_CHANGES
    assert service.explorer.is_showing_diff is True
    assert service.explorer.git_changes.selected_item().key == "staged:main.py"
    assert service.explorer.git_changes.active_diff.additions == 2
    assert service.explorer.git_changes.diff_language == "python"
    assert ("main.py", True) in repo.diff_calls

    assert service.jump_hunk(1, animated=False) == 3
    assert service.explorer.git_changes.current_hunk_position() == (2, 2)

    assert service.move_change_selection(1).key == "unstaged:notes.md"
    assert service.explorer.git_changes.active_diff.deletions == 1
    assert ("notes.md", False) in repo.diff_calls

    assert service.select_change("untracked:extra.py").path == "extra.py"
    assert service.explorer.git_changes.active_diff.additions == 2
    assert service.explorer.git_changes.diff_unavailable_file is None

    assert service.select_change("untracked:blob.bin").path == "blob.bin"
    assert service.explorer.git_changes.diff_unavailable_file == "blob.bin"

    assert service.select_change("staged:main.py").path == "main.py"
    assert service.toggle_change_view_mode() is False
    assert service.explorer.is_showing_diff is False
    assert service.explorer.selected_file == "/root/main.py"
    assert "print('hi')" in service.explorer.content
    assert service.explorer.gutter_changes.kind_for_line(2) == GUTTER_ADDED

    assert service.open_selected_change_in_files() is True
    assert service.explorer.mode == EXPLORE_MODE_FILES
    assert service.explorer.selected_file == "/root/main.py"


def test_open_file_populates_git_gutter_changes_for_modified_untracked_and_clean_files():
    head_diff = "\n".join(
        [
            "@@ -1,1 +1,2 @@",
            "-old1",
            "+new1",
            "+new2",
            "@@ -3,1 +3,0 @@",
            "-removed3",
        ]
    )
    repo = FakeCodeRepo(
        porcelain=" M main.py\n?? extra.py",
        head_diffs={"main.py": head_diff},
    )
    service, _ = build_service(
        code_repository=repo,
        contents={"/root/extra.py": "alpha\nbeta\n"},
    )
    service.load_project("/root")

    service.open_file("/root/notes.md")
    assert service.explorer.gutter_changes.is_empty
    assert repo.diff_head_calls == []

    service.open_file("/root/main.py")
    assert repo.diff_head_calls == ["main.py"]
    assert service.explorer.gutter_changes.kind_for_line(1) == GUTTER_MODIFIED
    assert service.explorer.gutter_changes.kind_for_line(2) == GUTTER_ADDED
    assert service.explorer.gutter_changes.has_deletion_after(3) is True

    service.open_file("/root/extra.py")
    assert repo.diff_head_calls == ["main.py"]
    assert service.explorer.gutter_changes.added_count == 2
    assert service.explorer.gutter_changes.kind_for_line(1) == GUTTER_ADDED
    assert service.explorer.gutter_changes.kind_for_line(2) == GUTTER_ADDED

    repo.porcelain = ""
    service.refresh_git_changes()
    assert service.explorer.gutter_changes.is_empty


def test_git_changes_mode_handles_non_git_repository_and_search():
    repo = FakeCodeRepo(porcelain=None)
    service, _ = build_service(code_repository=repo)
    service.load_project("/root")
    service.toggle_mode()
    assert service.explorer.mode == EXPLORE_MODE_CHANGES
    assert service.explorer.git_changes.is_git_repo is False
    assert service.explorer.git_changes.items == ()

    repo.porcelain = " M main.py\n M notes.md"
    service.refresh_git_changes()
    assert service.explorer.git_changes.is_git_repo is True
    service.set_search("notes")
    assert service.explorer.git_changes.search_query == "notes"
    assert [item.path for item in service.explorer.git_changes.filtered_items()] == [
        "notes.md"
    ]
    service.clear_search()
    assert service.explorer.git_changes.search_query == ""


def test_open_image_files_supports_raster_svg_source_toggle_and_corrupt_fallback():
    png_meta = ImageMetadata(
        width=640,
        height=480,
        file_size_bytes=12_800,
        format_label="PNG",
        has_alpha=True,
    )
    svg_meta = ImageMetadata(
        width=24,
        height=24,
        file_size_bytes=210,
        format_label="SVG",
        has_alpha=True,
    )
    images = FakeImages(
        metadata_by_path={
            "/root/logo.png": png_meta,
            "/root/icon.svg": svg_meta,
        },
        unreadable={"/root/broken.png"},
    )
    svg_xml = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"></svg>'
    service, _ = build_service(
        unreadable={"/root/logo.png"},
        contents={"/root/icon.svg": svg_xml},
        image_repository=images,
    )
    service.load_project("/root")

    assert service.open_file("/root/logo.png") is True
    assert service.explorer.is_previewing_image is True
    assert service.explorer.image_preview is not None
    assert service.explorer.image_preview.width == 640
    assert service.explorer.image_preview.height == 480
    assert service.explorer.image_preview.is_vector is False
    assert service.explorer.image_preview.zoom_mode == IMAGE_ZOOM_MODE_FIT
    assert service.explorer.image_preview.backdrop == IMAGE_BACKDROP_CHECKER
    assert service.toggle_image_source() is None

    zoomed = service.zoom_image_in(reference_scale=1.0)
    assert zoomed is not None and zoomed > 1.0
    assert service.explorer.image_preview.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
    service.pan_image(25.0, -15.0, animated=False)
    assert service.explorer.image_preview.pan_x == pytest.approx(25.0)
    assert service.explorer.image_preview.pan_y == pytest.approx(-15.0)
    assert service.cycle_image_backdrop() == IMAGE_BACKDROP_DARK
    service.reset_image_zoom(fit=True)
    assert service.explorer.image_preview.zoom_mode == IMAGE_ZOOM_MODE_FIT
    assert service.toggle_image_fit() == IMAGE_ZOOM_MODE_MANUAL
    assert service.explorer.image_preview.zoom_level == pytest.approx(1.0)

    assert service.open_file("/root/icon.svg") is True
    assert service.explorer.is_previewing_image is True
    assert service.explorer.image_preview is not None
    assert service.explorer.image_preview.is_vector is True
    assert service.explorer.image_preview.has_source is True
    assert service.explorer.language == "html"
    assert service.toggle_image_source() is True
    assert service.explorer.is_previewing_image is False
    assert "<svg" in service.explorer.content
    assert service.toggle_image_source() is False
    assert service.explorer.is_previewing_image is True

    assert service.open_file("/root/broken.png") is False
    assert service.explorer.is_previewing_image is False
    assert service.explorer.image_preview is None
    assert service.explorer.unavailable_file == "broken.png"

    assert service.open_file("/root/main.py") is True
    assert service.explorer.image_preview is None
    assert service.explorer.unavailable_file is None


def test_history_mode_scrolls_commit_diff_and_commit_list_independently():
    log_rows = [
        f"{i:040x}\x1f{i:07x}\x1fCommit #{i}\x1fDev\x1f{i}m ago"
        for i in range(1, 26)
    ]
    first_sha = f"{1:040x}"
    long_commit_diff = "\n".join(
        [
            "diff --git a/app.py b/app.py",
            "--- a/app.py",
            "+++ b/app.py",
            "@@ -1,30 +1,30 @@",
            *[f"+added_line_{i} = {'z' * 110}" for i in range(1, 31)],
            "@@ -50,25 +50,25 @@",
            *[f"+second_hunk_{i} = {i}" for i in range(1, 26)],
        ]
    )
    short_working_diff = "\n".join(
        [
            "diff --git a/main.py b/main.py",
            "--- a/main.py",
            "+++ b/main.py",
            "@@ -1,2 +1,2 @@",
            "-old",
            "+new",
        ]
    )

    repo = FakeCodeRepo(
        porcelain="",
        commit_log="\n".join(log_rows),
        commit_diffs={first_sha: ("0000001 — Commit #1", long_commit_diff)},
    )
    service, _ = build_service(code_repository=repo)
    service.load_project("/root")
    service.set_mode(EXPLORE_MODE_HISTORY)

    assert len(service.explorer.git_changes.active_diff.lines) == 0
    total_commit_lines = len(service.explorer.git_changes.active_commit_diff.lines)
    assert total_commit_lines > 50

    service.scroll_content(20, animated=False)
    assert service.explorer.active_scroll_offset == 20.0

    service.scroll_horizontal(35, animated=False, visible_columns=50)
    assert service.explorer.active_horizontal_scroll_offset == 35.0

    service.apply_status_result(
        GitStatusResult(sequence=1, timestamp=1.0, changes=(), root="/root", is_git_repo=True)
    )
    assert service.explorer.active_scroll_offset == 20.0

    hunk_target = service.jump_hunk(1, animated=False)
    assert hunk_target == service.explorer.git_changes.active_commit_diff.hunk_indices[1]
    assert service.explorer.active_scroll_offset == float(hunk_target)

    service.jump_end(animated=False)
    assert service.explorer.active_scroll_offset == float(total_commit_lines - 1)

    for _ in range(20):
        service.move_commit_selection(1)
    assert service.explorer.git_changes.commit_list_scroll > 0

    dirty_repo = FakeCodeRepo(
        porcelain=" M main.py\n",
        diffs={("main.py", False): short_working_diff},
        commit_log="\n".join(log_rows),
        commit_diffs={first_sha: ("0000001 — Commit #1", long_commit_diff)},
    )
    dirty_service, _ = build_service(code_repository=dirty_repo)
    dirty_service.load_project("/root")
    dirty_service.set_mode(EXPLORE_MODE_CHANGES)
    assert len(dirty_service.explorer.git_changes.active_diff.lines) == 3

    dirty_service.set_mode(EXPLORE_MODE_HISTORY)
    dirty_service.scroll_content(40, animated=False)
    assert dirty_service.explorer.active_scroll_offset == 40.0


def test_git_status_update_auto_refreshes_tree_when_agent_creates_new_module_folder(
    tmp_path,
):
    from dandy_ide.domain.explorer import CHANGE_SCOPE_UNTRACKED, GitChangeItem
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository

    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    (pkg_dir / "existing.py").write_text("x = 1\n", encoding="utf-8")

    repo = FakeCodeRepo(porcelain="")
    service = ExplorerService(
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        code_repository=repo,
    )
    service.load_project(str(tmp_path))
    service.explorer.expand_dir(str(pkg_dir))
    assert str(pkg_dir / "new_module") not in [
        node.path for node, _depth in service.explorer.visible_rows()
    ]

    new_mod = pkg_dir / "new_module"
    new_mod.mkdir()
    (new_mod / "__init__.py").write_text("", encoding="utf-8")

    service.apply_status_result(
        GitStatusResult(
            sequence=1,
            timestamp=1.0,
            changes=(
                GitChangeItem(
                    path="pkg/new_module/__init__.py",
                    status_code="?",
                    scope=CHANGE_SCOPE_UNTRACKED,
                ),
            ),
            root=str(tmp_path),
            is_git_repo=True,
        )
    )

    assert service.explorer.git_changes.directory_status_by_path.get("pkg") == "?"
    assert str(pkg_dir) in service.explorer.expanded
    visible_paths = [node.path for node, _depth in service.explorer.visible_rows()]
    assert str(new_mod) in visible_paths


def test_lazy_directory_expansion_and_deep_file_open_beyond_initial_max_depth(tmp_path):
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository

    deep_dir = tmp_path / "a" / "b" / "c" / "d" / "new_module"
    deep_dir.mkdir(parents=True)
    deep_file = deep_dir / "worker.py"
    deep_file.write_text("print('deep')\n", encoding="utf-8")

    service = ExplorerService(
        tree_repository=DiskFileTreeRepository(max_depth=2),
        document_repository=FileDocumentRepository(),
        code_repository=FakeCodeRepo(porcelain=""),
    )
    service.load_project(str(tmp_path))

    node_b = service.explorer.find_node(str(tmp_path / "a" / "b"))
    assert node_b is not None
    assert node_b.children == ()
    assert node_b.children_loaded is False

    service.toggle_dir(str(tmp_path / "a"))
    service.toggle_dir(str(tmp_path / "a" / "b"))
    node_c = service.explorer.find_node(str(tmp_path / "a" / "b" / "c"))
    assert node_c is not None
    assert node_c.is_dir is True

    assert service.open_file(str(deep_file)) is True
    visible_paths = [node.path for node, _depth in service.explorer.visible_rows()]
    assert str(deep_dir) in visible_paths
    assert str(deep_file) in visible_paths

    sibling = deep_dir / "helper.py"
    sibling.write_text("x = 2\n", encoding="utf-8")
    assert service.refresh_tree() is True
    refreshed_paths = [node.path for node, _depth in service.explorer.visible_rows()]
    assert str(sibling) in refreshed_paths
