import subprocess
from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import (
    ActivityBeat,
    AgentResult,
    BotResult,
    ConnectionInfo,
    ConnectionStatus,
    LlmConfigValues,
)
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.clipboard import MemoryClipboard
from dandy_ide.infrastructure.code_search import DiskCodeSearchRepository
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.recent_projects import JsonRecentProjectsRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=12.0, memory=30.0)


class _FakeAgent(StubAgentRunner):
    pass


class _FakeBot(StubBotRunner):
    pass


class _MemoryLlmConfig:
    def __init__(self) -> None:
        self.values = LlmConfigValues()

    def load(self, project_root: str) -> LlmConfigValues:
        return self.values

    def save(self, values: LlmConfigValues) -> None:
        self.values = values


class _DynamicConnectionMonitor:
    def __init__(self, store: _MemoryLlmConfig) -> None:
        self._store = store

    def check(self, project_root: str) -> ConnectionInfo:
        if self._store.values.host and self._store.values.api_key:
            return ConnectionInfo(
                status=ConnectionStatus.CONNECTED,
                provider="custom",
                host=self._store.values.host,
                models=(
                    ("DEFAULT", self._store.values.default_model),
                    ("THINKING", self._store.values.thinking_model),
                ),
                detail="Connected",
            )
        return ConnectionInfo(
            status=ConnectionStatus.DISCONNECTED,
            provider="unconfigured",
            host="(unset)",
            detail="Missing credentials",
        )


def _make_git_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "main.py").write_text("line1\ndef target_fn():\n    return 42\nline4\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


@pytest.fixture
def ide_fixture(tmp_path: Path):
    proj_a = _make_git_project(tmp_path / "proj_a")
    proj_b = _make_git_project(tmp_path / "proj_b")
    (proj_b / "other.py").write_text("print('proj_b')\n", encoding="utf-8")

    llm_store = _MemoryLlmConfig()
    recent_repo = JsonRecentProjectsRepository(tmp_path / "recent.json")
    service = IdeService(
        project_root=proj_a,
        stats_repository=_FakeStats(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
        code_repository=GitCodeRepository(proj_a),
        search_repository=DiskCodeSearchRepository(),
        connection_monitor=_DynamicConnectionMonitor(llm_store),
        recent_projects_repository=recent_repo,
        llm_config_repository=llm_store,
        code_repository_factory=GitCodeRepository,
    )
    clipboard = MemoryClipboard()
    app = WorkspaceApp(fps=0, service=service, clipboard=clipboard)
    yield app, service, clipboard, proj_a, proj_b, llm_store
    pygame.quit()


def test_clipboard_selection_and_multiline_editing(ide_fixture) -> None:
    app, service, clipboard, _a, _b, _llm = ide_fixture
    service.select_panel("discover")
    app.run_frame(0.016)
    app.active_field = "discover_input"
    app.buffer = "hello world"
    app.cursor = len(app.buffer)

    clipboard.set_text("line one\nline two")
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, mod=pygame.KMOD_CTRL, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert clipboard.get_text() == "hello world"

    clipboard.set_text("first\nsecond")
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_v, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert app.buffer == "first\nsecond"
    assert app.cursor == len("first\nsecond")

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP, mod=0, unicode=""),
        ],
    )
    assert app.cursor == 5


def test_explore_find_goto_line_repo_search_and_surface_copy(ide_fixture) -> None:
    app, service, clipboard, proj_a, _b, _llm = ide_fixture
    service.explorer_open_file(str(proj_a / "main.py"))

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_f, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert service.explorer.explorer.in_file_search.open is True
    assert app.active_field == "explore_find"
    service.explorer_set_find_query("target_fn")
    assert len(service.explorer.explorer.in_file_search.matches) == 1
    assert service.explorer.explorer.selected_line_range == (1, 1)

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert clipboard.get_text() == "def target_fn():"

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_l, mod=pygame.KMOD_CTRL, unicode=""),
        ],
    )
    assert service.explorer.explorer.goto_line.open is True
    assert service.explorer_submit_goto_line("3") == 3
    assert service.explorer.explorer.selected_line_range == (2, 2)

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(
                pygame.KEYDOWN,
                key=pygame.K_f,
                mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                unicode="",
            ),
        ],
    )
    assert service.explorer.explorer.repo_search.open is True
    service.set_repo_search_query("return 42")
    assert len(service.explorer.explorer.repo_search.matches) == 1
    assert service.activate_repo_search_match(0) is True
    assert service.explorer.explorer.repo_search.open is False
    assert service.explorer.explorer.selected_line_range == (2, 2)


def test_live_file_reload_preserves_scroll(ide_fixture) -> None:
    _app, service, _clip, proj_a, _b, _llm = ide_fixture
    target = proj_a / "main.py"
    service.explorer_open_file(str(target))
    service.explorer.jump_to(2, animated=False)
    assert service.explorer.poll_active_file_reload() is False

    target.write_text("line1\ndef target_fn():\n    return 99\nline4\nline5\n", encoding="utf-8")
    assert service.explorer.poll_active_file_reload() is True
    assert "return 99" in service.explorer.explorer.content
    assert service.explorer.explorer.scroll_offset == 2.0
    assert service.explorer.explorer.reloaded_notice_remaining > 0.0


def test_plan_checkpoint_diff_and_two_step_rollback(ide_fixture) -> None:
    _app, service, _clip, proj_a, _b, _llm = ide_fixture
    spec = service.create_spec("Improve greeting")
    spec.complete_zero_state(["main.py returns 42"])
    spec.add_criterion("Works cleanly")
    plan = service.create_plan("Core change", "Update return value")
    sha = service.code.head_sha()
    assert sha is not None
    plan.checkpoint_sha = sha

    (proj_a / "main.py").write_text("modified = True\n", encoding="utf-8")
    assert service.view_plan_checkpoint_diff(plan.id) is True
    assert service.workspace.active_panel == "explore"
    assert service.explorer.explorer.is_showing_diff is True

    assert service.arm_plan_rollback(plan.id) is True
    assert service.workspace.pending_plan_rollback_id == plan.id
    assert service.confirm_plan_rollback(plan.id) is True
    assert service.workspace.pending_plan_rollback_id is None
    assert "def target_fn():" in (proj_a / "main.py").read_text(encoding="utf-8")


def test_project_switcher_and_in_app_llm_setup(ide_fixture) -> None:
    _app, service, _clip, proj_a, proj_b, llm_store = ide_fixture
    assert service.switch_project(str(proj_b)) is True
    assert Path(service.project.root).resolve() == proj_b.resolve()
    assert str(proj_a.resolve()) in service.recent_projects()

    assert service.toggle_connection_dropdown() is True
    assert service.workspace.connection_editing is True

    info = service.save_llm_config(
        host="https://api.example.com",
        api_key="sk-test-abcdef1234",
        default_model="gpt-fast",
        thinking_model="gpt-think",
    )
    assert info.status == ConnectionStatus.CONNECTED
    assert service.workspace.connection_editing is False
    assert llm_store.values.default_model == "gpt-fast"
    assert llm_store.values.thinking_model == "gpt-think"


def test_project_dropdown_remove_recent_project_keeps_dropdown_open(ide_fixture) -> None:
    app, service, _clip, proj_a, proj_b, _llm = ide_fixture
    proj_c = proj_a.parent / "project_c"
    proj_c.mkdir()
    (proj_c / "app.py").write_text("value = 1\n", encoding="utf-8")

    assert service.switch_project(str(proj_b)) is True
    assert service.switch_project(str(proj_c)) is True
    assert Path(service.project.root).resolve() == proj_c.resolve()
    assert str(proj_a.resolve()) in service.recent_projects()
    assert str(proj_b.resolve()) in service.recent_projects()

    service.toggle_project_dropdown()
    app.run_frame(0.016)
    assert app._last_layout is not None
    dropdown = app._last_layout["project_dropdown"]
    assert dropdown is not None
    remove_map = dict(dropdown["recent_remove_buttons"])
    assert str(proj_b.resolve()) in remove_map

    remove_pos = remove_map[str(proj_b.resolve())].center
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": remove_pos}))
    app.run_frame(0.016)

    assert service.workspace.project_dropdown_open is True
    assert Path(service.project.root).resolve() == proj_c.resolve()
    assert str(proj_b.resolve()) not in service.recent_projects()
    assert str(proj_a.resolve()) in service.recent_projects()

    updated_dropdown = app._last_layout["project_dropdown"]
    assert updated_dropdown is not None
    row_map = dict(updated_dropdown["recent_rows"])
    assert str(proj_b.resolve()) not in row_map
    assert str(proj_a.resolve()) in row_map

    row_rect = row_map[str(proj_a.resolve())]
    click_row_pos = (row_rect.left + 12, row_rect.centery)
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": click_row_pos})
    )
    app.run_frame(0.016)

    assert Path(service.project.root).resolve() == proj_a.resolve()
    assert service.workspace.project_dropdown_open is False


def test_discover_click_file_with_line_range_jumps_to_explore(ide_fixture) -> None:
    app, service, _clip, proj_a, _b, _llm = ide_fixture
    nested = proj_a / "pkg"
    nested.mkdir()
    target_file = nested / "helper.py"
    target_file.write_text(
        "\n".join(f"line_{i} = {i}" for i in range(1, 25)) + "\n", encoding="utf-8"
    )
    service.explorer.refresh()

    service.select_panel("discover")
    chat = service.discover.library.create_chat("File Links")
    chat.add_assistant_message(
        "The entry lives in `helper.py:10-14` and see pkg/helper.py:5."
    )
    app.run_frame(0.016)

    assert app._last_layout is not None
    link_buttons = app._last_layout["widgets"]["discover"]["link_buttons"]
    range_button = next(
        (rect for link, rect in link_buttons if link.line == 10 and link.end_line == 14),
        None,
    )
    assert range_button is not None

    outcome = app.route_click(range_button.center)
    app.apply_outcome(outcome)
    assert service.workspace.active_panel == "explore"
    assert Path(service.explorer.explorer.selected_file or "").resolve() == target_file.resolve()
    assert service.explorer.explorer.selected_line_range == (9, 13)
    assert service.explorer.explorer.focus_area == "viewer"
