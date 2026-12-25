import subprocess
from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.clipboard import MemoryClipboard
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=12.0, memory=30.0)


class _FakeAgent(StubAgentRunner):
    pass


class _FakeBot(StubBotRunner):
    pass


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=repo_dir, check=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=repo_dir, check=True)
    (repo_dir / "main.py").write_text(
        "def compute_value(alpha):\n    result = alpha * 2\n    return result\n",
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial commit"], cwd=repo_dir, check=True)


@pytest.fixture()
def app_fixture(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo)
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


def test_explore_code_drag_select_word_line_and_header_copy(app_fixture) -> None:
    app, service, clipboard, repo = app_fixture
    service.select_panel("explore")
    service.explorer_open_file(str(repo / "main.py"))
    app.run_frame(0.016)

    assert app._last_layout is not None
    vp = app._last_layout["text_viewports"]["code"]
    assert vp is not None

    start_x = vp.origin_x + 4 * vp.char_width + 2
    end_x = vp.origin_x + 17 * vp.char_width + 2
    line0_y = vp.origin_y + vp.line_height // 2

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(start_x, line0_y)),
            pygame.event.Event(pygame.MOUSEMOTION, pos=(end_x, line0_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(end_x, line0_y)),
        ],
    )
    assert service.explorer.explorer.selected_viewer_text() == "compute_value"

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert clipboard.get_text() == "compute_value"

    path_target = next(
        t for t in app._last_layout["copy_targets"] if t.scope == "explore" and "main.py" in t.text
    )
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=path_target.rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=path_target.rect.center),
        ],
    )
    assert clipboard.get_text() == "main.py:1"

    word_x = vp.origin_x + 6 * vp.char_width + 2
    line1_y = vp.origin_y + vp.line_height + vp.line_height // 2
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(word_x, line1_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(word_x, line1_y)),
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(word_x, line1_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(word_x, line1_y)),
        ],
    )
    assert service.explorer.explorer.selected_viewer_text() == "result"

    gutter_x = vp.gutter_rect.centerx
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(gutter_x, line1_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(gutter_x, line1_y)),
        ],
    )
    assert service.explorer.explorer.selected_viewer_text() == "    result = alpha * 2"

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
        ],
    )
    assert service.explorer.explorer.has_viewer_selection is False


def test_explore_diff_drag_select_and_copy(app_fixture) -> None:
    app, service, clipboard, repo = app_fixture
    (repo / "main.py").write_text(
        "def compute_value(alpha):\n    result = alpha * 3\n    return result\n",
        encoding="utf-8",
    )
    service.explorer.refresh()
    service.explorer_set_mode("changes")
    app.run_frame(0.016)

    assert app._last_layout is not None
    assert "diff" in app._last_layout["text_viewports"]

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, mod=pygame.KMOD_CTRL, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert "alpha * 3" in clipboard.get_text()
    assert service.explorer.explorer.has_diff_selection is True

    diff_copy = next(
        t
        for t in app._last_layout["copy_targets"]
        if t.scope == "explore" and "diff" in t.notice.lower()
    )
    clipboard.set_text("")
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=diff_copy.rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=diff_copy.rect.center),
        ],
    )
    assert "alpha * 3" in clipboard.get_text()


def test_agent_console_drag_select_copy_buttons_and_escape(app_fixture) -> None:
    app, service, clipboard, _repo = app_fixture
    service.console.console.append(
        ConsoleEntry("10:00:01", ConsoleEntryKind.TOOL, "read_file", "Opened main.py")
    )
    service.console.console.append(
        ConsoleEntry("10:00:02", ConsoleEntryKind.ERROR, "pytest", "ValueError: bad token")
    )
    service.toggle_agent_console(open_state=True)
    service.tick(1.0)
    app.run_frame(0.016)

    assert app._last_layout is not None
    vp = app._last_layout["text_viewports"]["console"]
    y1 = vp.origin_y + vp.line_height + vp.line_height // 2
    x0 = vp.origin_x + 2
    x1 = vp.origin_x + 10 * vp.char_width + 2
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(x0, y1)),
            pygame.event.Event(pygame.MOUSEMOTION, pos=(x1, y1)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(x1, y1)),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert clipboard.get_text() == "ValueError"

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
        ],
    )
    assert service.console.console.open is True
    assert service.console.console.has_selection is False

    app.run_frame(0.016)
    console_copy_btn = app._last_layout["agent_console"]["copy"]
    assert console_copy_btn is not None
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=console_copy_btn.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=console_copy_btn.center),
        ],
    )
    assert "Opened main.py" in clipboard.get_text()
    assert "ValueError: bad token" in clipboard.get_text()


def test_discover_code_block_message_and_chat_copy_targets(app_fixture) -> None:
    app, service, clipboard, _repo = app_fixture
    service.select_panel("discover")
    chat = service.discover.library.create_chat("Copy Test Chat")
    chat.add_user_message("Show me a helper")
    chat.add_assistant_message(
        "Here is the snippet:\n\n```python\ndef add(a, b):\n    return a + b\n```"
    )
    service.select_discover_chat(chat.id)
    service.tick(1.0)
    app.run_frame(0.016)

    assert app._last_layout is not None
    discover_targets = [
        t for t in app._last_layout["copy_targets"] if t.scope == "discover"
    ]
    code_target = next(t for t in discover_targets if t.notice == "Copied code block")
    convo_target = next(t for t in discover_targets if t.notice == "Copied conversation")

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=code_target.rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=code_target.rect.center),
        ],
    )
    assert clipboard.get_text() == "def add(a, b):\n    return a + b"

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=convo_target.rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=convo_target.rect.center),
        ],
    )
    assert "Show me a helper" in clipboard.get_text()
    assert "Here is the snippet:" in clipboard.get_text()

    clipboard.set_text("")
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert "def add(a, b):" in clipboard.get_text()


def test_spec_plan_and_modal_copy_targets_respect_z_order(app_fixture) -> None:
    app, service, clipboard, _repo = app_fixture
    spec = service.create_spec("Support universal copy everywhere", mode="full")
    spec.context = "Agreed to add monospace selection and section copy icons."
    spec.complete_zero_state(["Clipboard adapter exists in infrastructure/clipboard.py"])
    spec.add_criterion("Every surface has an accessible copy control")
    plan = service.create_plan("Copy Controls", "Wire copy buttons on all panels")
    task = service.create_task("Add copy icon buttons to Spec and Plan headers", plan.id)
    task.record_deviation("Added copy icon to modal shell header as well")

    service.select_panel("spec")
    service.tick(1.0)
    app.run_frame(0.016)
    spec_targets = {
        t.notice: t
        for t in app._last_layout["copy_targets"]
        if t.scope == "spec"
    }
    assert "Copied spec end state" in spec_targets
    assert "Copied discovery context" in spec_targets
    assert "Copied zero state" in spec_targets
    assert "Copied criteria" in spec_targets

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN,
                button=1,
                pos=spec_targets["Copied zero state"].rect.center,
            ),
            pygame.event.Event(
                pygame.MOUSEBUTTONUP,
                button=1,
                pos=spec_targets["Copied zero state"].rect.center,
            ),
        ],
    )
    assert "infrastructure/clipboard.py" in clipboard.get_text()

    service.select_panel("plan")
    service.tick(1.0)
    app.run_frame(0.016)
    plan_targets = {
        t.notice: t
        for t in app._last_layout["copy_targets"]
        if t.scope == "plan"
    }
    assert "Copied planned state" in plan_targets
    assert "Copied tasks" in plan_targets

    service.inspect_deviation()
    app.run_frame(0.016)
    dev_targets = [
        t for t in app._last_layout["copy_targets"] if t.scope == "deviation_inspector"
    ]
    assert len(dev_targets) == 1
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=dev_targets[0].rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=dev_targets[0].rect.center),
        ],
    )
    assert clipboard.get_text() == "Added copy icon to modal shell header as well"

    service.close_deviation_inspector()
    service.toggle_project_dropdown()
    app.run_frame(0.016)
    proj_targets = [
        t for t in app._last_layout["copy_targets"] if t.scope == "project_dropdown"
    ]
    assert len(proj_targets) == 1
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=proj_targets[0].rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=proj_targets[0].rect.center),
        ],
    )
    assert clipboard.get_text() == service.project.root
