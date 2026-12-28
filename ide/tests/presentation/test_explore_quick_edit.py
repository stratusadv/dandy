import subprocess
from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.clipboard import MemoryClipboard
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=15.0, memory=32.0)


class _FakeAgent(StubAgentRunner):
    pass


class _FakeBot(StubBotRunner):
    pass


def _init_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo_dir, check=True)
    (repo_dir / "main.py").write_text(
        "def compute(x):\n    return x + 1\n",
        encoding="utf-8",
    )
    (repo_dir / "other.py").write_text("VALUE = 42\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=repo_dir, check=True)


@pytest.fixture()
def editor_fixture(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    service = IdeService(
        project_root=str(repo),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        code_repository=GitCodeRepository(repo),
        stats_repository=_FakeStats(),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
    )
    clipboard = MemoryClipboard()
    app = WorkspaceApp(fps=0, service=service, clipboard=clipboard)
    app.run_frame(0.016)
    try:
        yield app, service, clipboard, repo
    finally:
        pygame.quit()


def test_quick_edit_enter_type_panel_letters_save_and_undo(editor_fixture) -> None:
    app, service, clipboard, repo = editor_fixture
    target = repo / "main.py"
    service.select_panel("explore")
    service.explorer_open_file(str(target))
    service.explorer.explorer.focus_area = "viewer"
    app.run_frame(0.016)

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i"),
        ],
    )
    assert service.explorer.explorer.is_editing is True

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_HASH, mod=0, unicode="#"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE, mod=0, unicode=" "),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=0, unicode="e"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, mod=0, unicode="d"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, mod=0, unicode="s"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_p, mod=0, unicode="p"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKQUOTE, mod=0, unicode="`"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r"),
        ],
    )
    assert service.workspace.active_panel == "explore"
    assert service.console.console.open is False
    assert service.explorer.explorer.lines[0] == "# edsp`"
    assert service.explorer.explorer.is_dirty is True

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert service.explorer.explorer.is_dirty is False
    assert target.read_text(encoding="utf-8") == "# edsp`\ndef compute(x):\n    return x + 1\n"

    clipboard.set_text("line_a\nline_b")
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_v, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert service.explorer.explorer.is_dirty is True
    assert "line_a" in service.explorer.explorer.content

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_z, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert "line_a" not in service.explorer.explorer.content
    assert service.explorer.explorer.is_dirty is False

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
        ],
    )
    assert service.explorer.explorer.is_editing is False


def test_unsaved_changes_guard_blocks_switch_and_executes_choice(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    main_file = repo / "main.py"
    other_file = repo / "other.py"
    service.explorer_open_file(str(main_file))
    service.explorer_begin_edit()
    service.explorer.explorer.edit_insert_text("# draft ", now=1.0)
    assert service.explorer.explorer.is_dirty is True

    assert service.explorer_open_file(str(other_file)) is False
    assert service.explorer.explorer.selected_file == str(main_file)
    assert service.explorer.explorer.pending_unsaved_action == (
        "open_file",
        str(other_file),
    )

    app.run_frame(0.016)
    assert app._last_layout is not None
    explore_widgets = app._last_layout["widgets"]["explore"]
    assert explore_widgets["unsaved_bar"] is not None

    save_btn = explore_widgets["unsaved_save"]
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=save_btn.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=save_btn.center),
        ],
    )
    assert main_file.read_text(encoding="utf-8").startswith("# draft ")
    assert service.explorer.explorer.selected_file == str(other_file)
    assert service.explorer.explorer.is_editing is False


def test_external_disk_conflict_guard_protects_dirty_edits(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    main_file = repo / "main.py"
    service.explorer_open_file(str(main_file))
    service.explorer_begin_edit()
    service.explorer.explorer.edit_insert_text("# local edit\n", now=1.0)
    assert service.explorer.explorer.is_dirty is True

    main_file.write_text("# agent wrote this\ndef compute(x):\n    return x + 99\n", encoding="utf-8")
    assert service.explorer.poll_active_file_reload() is False
    assert service.explorer.explorer.external_conflict is True
    assert "# local edit" in service.explorer.explorer.content

    assert service.explorer_save_file() is False
    assert "# agent wrote this" in main_file.read_text(encoding="utf-8")

    app.run_frame(0.016)
    explore_widgets = app._last_layout["widgets"]["explore"]
    assert explore_widgets["conflict_bar"] is not None
    reload_btn = explore_widgets["conflict_reload"]
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=reload_btn.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=reload_btn.center),
        ],
    )
    assert service.explorer.explorer.external_conflict is False
    assert service.explorer.explorer.is_dirty is False
    assert "return x + 99" in service.explorer.explorer.content


def test_edit_from_changes_diff_switches_to_file_view(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    (repo / "main.py").write_text("def compute(x):\n    return x + 2\n", encoding="utf-8")
    service.explorer.refresh()
    service.explorer_set_mode("changes")
    assert service.explorer.explorer.is_showing_diff is True

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert service.explorer.explorer.is_showing_diff is False
    assert service.explorer.explorer.is_editing is True
    assert Path(service.explorer.explorer.selected_file or "").name == "main.py"


def test_quick_edit_laser_glide_and_solid_while_typing_in_app(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    target = repo / "main.py"
    service.select_panel("explore")
    service.explorer_open_file(str(target))
    service.explorer_begin_edit()
    app.run_frame(0.016)

    app.run_frame(
        0.02,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, mod=0, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, mod=0, unicode=""),
        ],
    )
    caret = service.explorer.explorer.editor_caret_visual
    assert caret.gliding is True
    assert caret.visible is True
    assert caret.head_col > caret.trail_col

    for ch in "abcdef":
        app.run_frame(
            0.25,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=ord(ch), mod=0, unicode=ch),
            ],
        )
        assert service.explorer.explorer.editor_cursor_visible is True


def test_browse_active_line_and_seamless_edit_entry(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    target = repo / "browse_target.py"
    target.write_text(
        "\n".join(
            f"    value_{i} = compute({i})" if i % 2 == 1 else f"def fn_{i}():"
            for i in range(180)
        )
        + "\n",
        encoding="utf-8",
    )
    service.settings.set("animations", False)
    service.select_panel("explore")
    service.explorer_open_file(str(target))
    service.explorer.explorer.focus_area = "viewer"
    app.run_frame(0.016)
    assert service.explorer.explorer.browse_line == 0

    # 1. Arrow down moves active browse line 1 line at a time; pressing `i` lands right there
    #    at the first non-whitespace column with no jump to top.
    for _ in range(5):
        app.run_frame(
            0.016,
            pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN, mod=0, unicode="")],
        )
    assert service.explorer.explorer.browse_line == 5
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i")],
    )
    assert service.explorer.explorer.is_editing is True
    assert service.explorer.explorer.editor_cursor.line == 5
    assert service.explorer.explorer.editor_cursor.column == 4

    # 2. Moving cursor right and pressing Esc keeps browse_cursor at the exact (line, col).
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
        ],
    )
    assert service.explorer.explorer.is_editing is False
    assert service.explorer.explorer.browse_cursor.line == 5
    assert service.explorer.explorer.browse_cursor.column == 6

    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i")],
    )
    assert service.explorer.explorer.editor_cursor.line == 5
    assert service.explorer.explorer.editor_cursor.column == 6
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode="")],
    )

    # 3. Single click in the viewer places browse_cursor at clicked line so `i` starts there.
    assert app._last_layout is not None
    vp = app._last_layout["text_viewports"]["code"]
    click_pos = (vp.origin_x + vp.char_width * 8, vp.origin_y + vp.line_height * 12 + vp.line_height // 2)
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pos),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=click_pos),
        ],
    )
    assert service.explorer.explorer.browse_cursor.line == 12
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i")],
    )
    assert service.explorer.explorer.editor_cursor.line == 12
    assert service.explorer.explorer.editor_cursor.column == 8
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode="")],
    )

    # 4. Scrolling far away (active line offscreen) and pressing `i` anchors near viewport center.
    service.explorer.jump_to(100, animated=False)
    app.run_frame(0.016)
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i")],
    )
    assert service.explorer.explorer.editor_cursor.line > 105


def test_file_tree_add_rename_and_delete_workflow(editor_fixture) -> None:
    app, service, _clipboard, repo = editor_fixture
    service.settings.set("animations", False)
    service.select_panel("explore")
    service.explorer.explorer.focus_area = "tree"
    app.run_frame(0.016)

    # 1. Press `n` (with SDL2 TEXTINPUT follow-up) -> opens inline create bar without leaking 'n'.
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_n, mod=0, unicode="n"),
            pygame.event.Event(pygame.TEXTINPUT, text="n"),
        ],
    )
    assert app.active_field == "explore_new_file"
    assert app.buffer == ""
    assert service.explorer.explorer.file_action_mode == "create"

    # Creating a nested file creates parent directories, selects it, and opens Quick Edit immediately.
    for ch in "utils/helper.py":
        app.run_frame(
            0.016,
            pending_events=[pygame.event.Event(pygame.KEYDOWN, key=ord(ch), mod=0, unicode=ch)],
        )
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r")],
    )
    created_file = repo / "utils" / "helper.py"
    assert created_file.is_file()
    assert app.active_field is None
    assert service.explorer.explorer.is_editing is True
    assert Path(service.explorer.explorer.selected_file or "") == created_file

    # Type into the new file right away and save.
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode="x"),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, mod=pygame.KMOD_CTRL, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
        ],
    )
    assert created_file.read_text(encoding="utf-8") == "x\n"
    assert service.explorer.explorer.is_editing is False

    # 2. Switch back to tree and rename via F2.
    service.explorer.explorer.focus_area = "tree"
    service.explorer.explorer.select_path(str(created_file))
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_F2, mod=0, unicode="")],
    )
    assert app.active_field == "explore_rename"
    assert app.buffer == "helper.py"
    app.buffer = "math_helper.py"
    app.cursor = len(app.buffer)
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode="\r")],
    )
    renamed_file = repo / "utils" / "math_helper.py"
    assert not created_file.exists()
    assert renamed_file.is_file()
    assert Path(service.explorer.explorer.selected_file or "") == renamed_file

    # 3. Trailing slash creates an empty folder without entering edit mode.
    service.explorer.explorer.focus_area = "tree"
    assert service.explorer_start_create_entry(str(repo)) is True
    assert service.explorer_commit_create_entry("assets_dir/") is True
    assert (repo / "assets_dir").is_dir()
    assert service.explorer.explorer.is_editing is False

    # 4. Path traversal, .git writes, and overwrites are rejected safely.
    assert service.explorer_start_create_entry(str(repo)) is True
    assert service.explorer_commit_create_entry("../escape.py") is False
    assert service.explorer_commit_create_entry(".git/hack.txt") is False
    assert service.explorer_commit_create_entry("main.py") is False
    service.explorer_cancel_file_action()

    # 5. Two-step delete with `x` -> Esc cancels, `x` -> `x` deletes & clears open viewer.
    service.explorer.explorer.focus_area = "tree"
    service.explorer.explorer.select_path(str(renamed_file))
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode="x")],
    )
    assert service.explorer.explorer.pending_delete_path == str(renamed_file)
    assert renamed_file.exists()

    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode="")],
    )
    assert service.explorer.explorer.pending_delete_path is None
    assert renamed_file.exists()

    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode="x")],
    )
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode="x")],
    )
    assert not renamed_file.exists()
    assert service.explorer.explorer.selected_file is None

    # 6. Deleting a directory with children works and refuses protected .git / root paths.
    assert service.explorer_arm_delete_entry(str(repo / ".git")) is False
    assert service.explorer_arm_delete_entry(str(repo)) is False
    assert service.explorer_arm_delete_entry(str(repo / "assets_dir")) is True
    assert service.explorer_confirm_delete_entry() is True
    assert not (repo / "assets_dir").exists()


