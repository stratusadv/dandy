from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import (
    ActivityBeat,
    AgentResult,
    BotResult,
    GeneratedPlanDraft,
)
from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.workspace import PanelViewState, SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.workspace_renderer.layout import layout
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner, StubCodeRepository


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=28.0, processor_percent=15.0)


class FakeAgentRunner(StubAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self._runs: dict[str, AgentResult] = {}

    def start(
        self,
        prompt: str,
        working_directory: str = "",
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = "full",
    ) -> str:
        run_id = f"run-{len(self._runs) + 1}"
        self._runs[run_id] = AgentResult(success=True, output=f"Completed: {prompt[:40]}")
        return run_id

    def poll(self, run_id: str) -> AgentResult | None:
        return self._runs.pop(run_id, None)

    def stop(self) -> None:
        self._runs.clear()


class FakeBotRunner(StubBotRunner):
    def __init__(self, *, pending: bool = False) -> None:
        super().__init__()
        self._pending = pending
        self._jobs: dict[str, BotResult] = {}

    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        job_id = f"zero-{len(self._jobs) + 1}"
        self._jobs[job_id] = BotResult(
            success=True, kind="zero_state", facts=("Project fact",)
        )
        return job_id

    def start_plans_and_tasks(
        self,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = "",
    ) -> str:
        job_id = f"plans-{len(self._jobs) + 1}"
        self._jobs[job_id] = BotResult(
            success=True,
            kind="plans_and_tasks",
            plans=(
                GeneratedPlanDraft(
                    name="Core Plan",
                    planned_state="Build core",
                    tasks=("Implement feature",),
                ),
            ),
        )
        return job_id

    def start_plan_tasks(
        self,
        end_state: str,
        plan_name: str,
        planned_state: str,
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = "",
    ) -> str:
        job_id = f"tasks-{len(self._jobs) + 1}"
        self._jobs[job_id] = BotResult(
            success=True, kind="plan_tasks", tasks=("Generated task",)
        )
        return job_id

    def start_discover_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        ide_snapshot: dict[str, object] | None = None,
    ) -> str:
        job_id = f"discover-{len(self._jobs) + 1}"
        self._jobs[job_id] = BotResult(
            success=True, kind="discover", reply=f"Answer to: {message}"
        )
        return job_id

    def poll(self, job_id: str) -> BotResult | None:
        if self._pending:
            return None
        return self._jobs.pop(job_id, None)


@pytest.fixture
def workspace_app(tmp_path: Path):
    (tmp_path / "sample.py").write_text(
        "\n".join(f"line_{i} = {i}" for i in range(60)), encoding="utf-8"
    )
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    service.settings.animations = False
    app = WorkspaceApp(size=(1280, 800), fps=0, service=service)
    yield app
    pygame.quit()


def _post_key(key: int, unicode: str = "", mod: int = 0) -> None:
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN, key=key, mod=mod, unicode=unicode, scancode=0
        )
    )


def _post_click(position: tuple[int, int]) -> None:
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=position)
    )


def _post_text(text: str) -> None:
    for character in text:
        if character.isalpha():
            key = ord(character.lower())
        elif character.isdigit():
            key = pygame.K_0 + int(character)
        elif character == " ":
            key = pygame.K_SPACE
        else:
            key = ord(character)
        _post_key(key, character)


def test_panel_hotkeys_and_command_palette(workspace_app: WorkspaceApp) -> None:
    assert workspace_app.service.workspace.active_panel == "explore"

    _post_key(pygame.K_2, "2")
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.service.workspace.active_panel == "discover"
    assert workspace_app.active_field is None

    _post_key(pygame.K_3, "3")
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.service.workspace.active_panel == "spec"

    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.service.palette.palette.open

    _post_text("Focus Plan")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert not workspace_app.service.palette.palette.open
    assert workspace_app.service.workspace.active_panel == "plan"


def test_hands_first_keyboard_flow_across_panels(workspace_app: WorkspaceApp) -> None:
    assert workspace_app.service.explorer.explorer.focus_area == "tree"
    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.explorer.explorer.focus_area == "viewer"

    _post_key(pygame.K_RIGHTBRACKET, "]")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "discover"
    assert workspace_app.service.discover.library.focus_area == "sidebar"
    assert workspace_app.active_field is None

    workspace_app.run_frame(1.5)
    assert workspace_app.active_field is None
    assert workspace_app.service.discover.library.focus_area == "sidebar"

    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.discover.library.focus_area == "chat"
    assert workspace_app.active_field == "discover_input"

    _post_text("Quick question")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    chat = workspace_app.service.discover.library.selected_chat
    assert chat is not None
    assert chat.messages[0].content == "Quick question"
    assert workspace_app.active_field == "discover_input"
    assert workspace_app.buffer == ""

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert workspace_app.service.discover.library.focus_area == "sidebar"

    _post_key(pygame.K_RIGHTBRACKET, "]")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "spec"

    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"
    _post_text("Ship fast")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    workspace_app.run_frame(0.016)
    assert len(workspace_app.service.planning.library.specifications) == 1

    _post_key(pygame.K_c, "c")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_criterion"
    _post_text("Tests pass")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_criterion"
    assert workspace_app.buffer == ""
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    spec = workspace_app.service.planning.library.selected_spec
    assert spec is not None and spec.is_valid

    _post_key(pygame.K_RIGHTBRACKET, "]")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "plan"

    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    _post_text("Core")
    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "plan_new_state"
    _post_text("Clean domain")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    plan = workspace_app.service.planning.library.selected_plan
    assert (
        plan is not None
        and plan.name == "Core"
        and plan.planned_state == "Clean domain"
    )

    _post_key(pygame.K_t, "t")
    workspace_app.run_frame(0.016)
    _post_text("Write tests")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "plan_task_input"
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    task = workspace_app.service.planning.library.selected_task
    assert task is not None and task.instructions == "Write tests"

    workspace_app.service.record_deviation("Minor lint drift", task.id)
    assert len(task.unacknowledged_deviations) == 1
    _post_key(pygame.K_y, "y")
    workspace_app.run_frame(0.016)
    assert len(task.unacknowledged_deviations) == 0


def test_top_bar_buttons_and_splitter_resize(workspace_app: WorkspaceApp) -> None:
    rects = layout(workspace_app.screen.get_size(), workspace_app.service)

    _post_click(rects["connection_button"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.connection_dropdown_open

    _post_click(rects["activity_icon"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.system_dropdown_open
    assert not workspace_app.service.workspace.connection_dropdown_open

    open_rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    assert open_rects["system_dropdown"] is not None
    _post_click(open_rects["system_dropdown"]["refresh"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.system_dropdown_open

    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True
    assert not workspace_app.service.workspace.system_dropdown_open

    assert "help_button" not in rects
    assert "help" not in rects

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    splitter_pos = rects["widgets"]["explore"]["splitter"].center
    _post_click(splitter_pos)
    pygame.event.post(
        pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=(360, splitter_pos[1]),
            rel=(100, 0),
            buttons=(1, 0, 0),
        )
    )
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(360, splitter_pos[1]))
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.service.explorer.explorer.tree_width == 360


def test_spec_text_field_blurs_on_outside_click_and_restores_hotkeys(
    workspace_app: WorkspaceApp,
) -> None:
    _post_key(pygame.K_3, "3")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "spec"

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    end_state_center = rects["widgets"]["spec"]["end_state_field"].center
    _post_click(end_state_center)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"

    _post_text("Spec 123")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "spec"
    assert workspace_app.buffer == "Spec 123"

    _post_click(end_state_center)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"
    assert workspace_app.buffer == "Spec 123"

    _post_click(rects["headers"]["explore"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "explore"
    assert workspace_app.active_field is None
    assert workspace_app.buffer == ""

    _post_key(pygame.K_2, "2")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "discover"
    assert workspace_app.active_field is None

    _post_key(pygame.K_4, "4")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "plan"


def test_spec_submit_button_commits_and_background_click_blurs_criterion(
    workspace_app: WorkspaceApp,
) -> None:
    _post_key(pygame.K_3, "3")
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    _post_click(rects["widgets"]["spec"]["end_state_field"].center)
    workspace_app.run_frame(0.016)
    _post_text("Ship v2")
    workspace_app.run_frame(0.016)

    _post_click(rects["widgets"]["spec"]["submit_spec"].center)
    workspace_app.run_frame(0.016)
    workspace_app.run_frame(0.016)
    assert len(workspace_app.service.planning.library.specifications) == 1
    assert workspace_app.active_field is None

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    _post_click(rects["widgets"]["spec"]["criterion_field"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_criterion"

    spec_panel_rect = rects["panels"]["spec"]
    background_point = (spec_panel_rect.right - 8, spec_panel_rect.bottom - 8)
    _post_click(background_point)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None

    _post_key(pygame.K_1, "1")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.workspace.active_panel == "explore"


def test_programmatic_panel_switch_clears_stale_field_focus(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.service.select_panel("spec")
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    _post_click(rects["widgets"]["spec"]["end_state_field"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"

    workspace_app.service.select_panel("plan")
    _post_key(pygame.K_1, "1")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert workspace_app.service.workspace.active_panel == "explore"


def test_clicking_generating_spec_preview_card_returns_to_spec_panel(
    tmp_path: Path,
) -> None:
    (tmp_path / "sample.py").write_text("x = 1\n", encoding="utf-8")
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(pending=True),
    )
    service.settings.animations = False
    app = WorkspaceApp(size=(1280, 800), fps=0, service=service)
    try:
        service.select_panel("spec")
        spec = service.create_spec("Build realtime preview")
        assert spec.zero_state_working
        app.run_frame(0.016)

        rects = layout(app.screen.get_size(), app.service)
        _post_click(rects["headers"]["explore"].center)
        app.run_frame(0.016)
        assert service.workspace.active_panel == "explore"
        assert service.workspace.view_state("spec") == PanelViewState.COMPACT

        rects = layout(app.screen.get_size(), app.service)
        spec_rows = rects["widgets"]["spec"]["compact_rows"]
        assert len(spec_rows) == 1
        _post_click(spec_rows[0][1].center)
        app.run_frame(0.016)

        assert service.workspace.active_panel == "spec"
        assert service.workspace.view_state("spec") == PanelViewState.FULL
        assert service.planning.library.selected_spec is spec
        assert app.creating_spec is False
    finally:
        pygame.quit()


def test_clicking_info_cards_opens_plan_and_task_panels(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("End state")
    workspace_app.run_frame(0.016)
    service.add_criterion("Criterion passes", spec.id)
    plan = service.create_plan("Core Plan", "Planned state", spec.id)
    task = service.create_task("Implement core", plan.id)

    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    assert service.workspace.view_state("plan") == PanelViewState.INFO

    rects = layout(workspace_app.screen.get_size(), service)
    plan_cards = rects["widgets"]["plan"]["cards"]
    assert len(plan_cards) == 1
    _post_click(plan_cards[0][1].center)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "plan"
    assert service.planning.library.selected_plan is plan
    assert service.workspace.view_state("spec") == PanelViewState.INFO

    rects = layout(workspace_app.screen.get_size(), service)
    task_rows = rects["widgets"]["plan"]["task_rows"]
    assert len(task_rows) == 1
    _post_click(task_rows[0][1].center)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_task is task
    assert service.workspace.active_panel == "plan"
    assert service.planning.library.selected_task is task


def test_clicking_existing_spec_card_or_pressing_escape_exits_create_form(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Existing spec")
    service.select_panel("spec")
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    assert workspace_app.creating_spec is True

    rects = layout(
        workspace_app.screen.get_size(),
        service,
        creating_spec=workspace_app.creating_spec,
    )
    spec_cards = rects["widgets"]["spec"]["cards"]
    assert len(spec_cards) == 1
    _post_click(spec_cards[0][1].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.creating_spec is False
    assert service.planning.library.selected_spec is spec

    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    assert workspace_app.creating_spec is True
    assert workspace_app.active_field == "spec_end_state"

    spec_panel_rect = rects["panels"]["spec"]
    _post_click((spec_panel_rect.right - 8, spec_panel_rect.bottom - 8))
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert workspace_app.creating_spec is True

    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.creating_spec is False


def test_explorer_horizontal_scroll_via_keys_wheel_and_scrollbar(
    workspace_app: WorkspaceApp, tmp_path: Path
) -> None:
    long_file = tmp_path / "wide.py"
    long_file.write_text(
        "result = '" + ("abcdefghij" * 22) + "'\nshort = 1\n", encoding="utf-8"
    )
    workspace_app.service.explorer.refresh()
    assert workspace_app.service.explorer_open_file(str(long_file)) is True
    explorer = workspace_app.service.explorer.explorer
    explorer.focus_area = "viewer"
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 0

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 8

    _post_key(pygame.K_l, "l")
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 16

    _post_key(pygame.K_LEFT)
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 8
    assert explorer.focus_area == "viewer"

    _post_key(pygame.K_0, "0")
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 0

    _post_key(pygame.K_h, "h")
    workspace_app.run_frame(0.016)
    assert explorer.focus_area == "tree"

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    viewer_center = rects["widgets"]["explore"]["viewer_pane"].center
    workspace_app._mouse_pos = viewer_center
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=3, y=0))
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll == 18

    workspace_app.handle_scroll(-2, viewer_center, shift_held=True)
    assert explorer.horizontal_scroll == 30

    h_track = rects["widgets"]["explore"]["h_scrollbar"]
    drag_target = (h_track.right - 2, h_track.centery)
    _post_click(h_track.center)
    pygame.event.post(
        pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=drag_target,
            rel=(100, 0),
            buttons=(1, 0, 0),
        )
    )
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=drag_target)
    )
    workspace_app.run_frame(0.016)
    assert explorer.horizontal_scroll > 50
    assert explorer.focus_area == "viewer"


def test_agent_console_hotkey_click_filters_resize_scroll_and_escape(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Console GUI test")
    workspace_app.run_frame(0.016)
    service.add_criterion("Works via keys and mouse", spec.id)
    plan = service.create_plan("Console Plan", "Planned state", spec.id)
    task = service.create_task("Run checks", plan.id)
    service.run_task(task.id)
    workspace_app.run_frame(0.1)

    assert service.console.console.open is False
    _post_key(pygame.K_BACKQUOTE, "`")
    assert workspace_app.run_frame(0.016) is True
    assert service.console.console.open is True

    rects = layout(workspace_app.screen.get_size(), service)
    console_widgets = rects["agent_console"]
    assert console_widgets["expanded"] is True
    assert console_widgets["body"] is not None

    dev_pill = dict(console_widgets["filter_buttons"])["deviations"]
    _post_click(dev_pill.center)
    workspace_app.run_frame(0.016)
    assert service.console.console.active_filter == "deviations"

    splitter = console_widgets["splitter"]
    assert splitter is not None
    start_height = service.console.console.expanded_height
    _post_click(splitter.center)
    pygame.event.post(
        pygame.event.Event(
            pygame.MOUSEMOTION,
            pos=(splitter.centerx, splitter.centery - 70),
            rel=(0, -70),
            buttons=(1, 0, 0),
        )
    )
    pygame.event.post(
        pygame.event.Event(
            pygame.MOUSEBUTTONUP,
            button=1,
            pos=(splitter.centerx, splitter.centery - 70),
        )
    )
    workspace_app.run_frame(0.016)
    assert service.console.console.expanded_height > start_height

    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True
    assert service.console.console.open is False

    rects = layout(workspace_app.screen.get_size(), service)
    _post_click(rects["agent_console"]["header"].center)
    workspace_app.run_frame(0.016)
    assert service.console.console.open is True

    rects = layout(workspace_app.screen.get_size(), service)
    body = rects["agent_console"]["body"]
    assert body is not None
    _post_click(body.center)
    workspace_app.run_frame(0.016)
    assert service.console.console.open is True

    header = rects["agent_console"]["header"]
    _post_click((header.left + 80, header.centery + 2))
    workspace_app.run_frame(0.016)
    assert service.console.console.open is False


def test_declared_key_repeat_settings_drive_the_held_key_clock(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.run_frame(0.016)
    assert pygame.key.get_repeat() == (400, 33)

    workspace_app.service.settings.key_repeat_speed = "fast"
    workspace_app.run_frame(0.016)
    assert pygame.key.get_repeat() == (250, 16)

    workspace_app.service.settings.key_repeat = False
    workspace_app.run_frame(0.016)
    assert pygame.key.get_repeat() == (0, 0)


def test_idle_frames_skip_redundant_redraws_and_release_crt_when_disabled(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.run_frame(0.016)
    first_count = workspace_app.frames_rendered
    assert first_count == 1

    for _ in range(10):
        workspace_app.run_frame(0.016)
    assert workspace_app.frames_rendered == first_count

    _post_key(pygame.K_2, "2")
    workspace_app.run_frame(0.016)
    assert workspace_app.frames_rendered == first_count + 1

    workspace_app.service.settings.set("tube_tv", "normal")
    workspace_app.run_frame(0.016)
    assert workspace_app.presenter._tube_tv._bezel is not None
    assert workspace_app.frames_rendered == first_count + 2

    workspace_app.service.settings.set("tube_tv", "off")
    workspace_app.run_frame(0.016)
    assert workspace_app.presenter._tube_tv._bezel is None
    assert workspace_app.frames_rendered == first_count + 3


def test_explore_git_changes_keyboard_and_mouse_workflow(tmp_path: Path) -> None:
    import subprocess
    from dandy_ide.infrastructure.git_code_repository import GitCodeRepository

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")

    base_lines = [f"value_{index} = {index}" for index in range(30)]
    (tmp_path / "app.py").write_text("\n".join(base_lines) + "\n", encoding="utf-8")
    (tmp_path / "readme.md").write_text("# Demo\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "initial")

    (tmp_path / "readme.md").write_text("# Demo\nStaged update\n", encoding="utf-8")
    git("add", "readme.md")

    modified_lines = list(base_lines)
    modified_lines[1] = "value_1 = 100"
    modified_lines[25] = "value_25 = 250"
    (tmp_path / "app.py").write_text("\n".join(modified_lines) + "\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("todo item\n", encoding="utf-8")

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        code_repository=GitCodeRepository(tmp_path),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    service.settings.animations = False
    app = WorkspaceApp(size=(1280, 800), fps=0, service=service)
    try:
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert len(service.explorer.explorer.git_changes.items) == 3

        _post_key(pygame.K_g, "g")
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "changes"
        assert service.explorer.explorer.is_showing_diff is True
        assert service.explorer.explorer.git_changes.selected_item().key == "staged:readme.md"

        _post_key(pygame.K_DOWN)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.selected_item().key == "unstaged:app.py"
        assert len(service.explorer.explorer.git_changes.active_diff.hunk_indices) == 2

        _post_key(pygame.K_TAB)
        app.run_frame(0.016)
        assert service.explorer.explorer.focus_area == "viewer"

        _post_key(pygame.K_n, "n")
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.current_hunk_position() == (2, 2)

        _post_key(pygame.K_n, "N", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.current_hunk_position() == (1, 2)

        _post_key(pygame.K_v, "v")
        app.run_frame(0.016)
        assert service.explorer.explorer.is_showing_diff is False
        assert service.explorer.explorer.selected_file == str(tmp_path / "app.py")

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        _post_click(widgets["diff_view_toggle"].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_showing_diff is True

        _post_click(widgets["mode_files"].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert service.explorer.explorer.gutter_changes.kind_for_line(2) == "modified"
        assert service.explorer.explorer.gutter_changes.kind_for_line(26) == "modified"

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        _post_click(widgets["mode_changes"].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "changes"

        _post_key(pygame.K_SLASH, "/")
        app.run_frame(0.016)
        _post_text("notes")
        app.run_frame(0.016)
        assert [
            item.path for item in service.explorer.explorer.git_changes.filtered_items()
        ] == ["notes.txt"]

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        assert "refresh_changes" not in widgets
        assert len(service.explorer.explorer.git_changes.items) == 3
    finally:
        pygame.quit()


def test_deviation_inspector_click_scroll_step_acknowledge_and_escape(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.create_spec("Inspect deviations in Task panel")
    service.add_criterion("Full deviation text is readable")
    service.tick(0.1)
    plan = service.create_plan("Polish Deviations", "Full inspector works")
    task = service.create_task("Run checks", plan_id=plan.id)
    long_text = "\n".join(
        f"Line {idx}: detailed agent deviation explanation for review."
        for idx in range(1, 35)
    )
    dev_one = service.record_deviation(long_text, task_id=task.id)
    dev_two = service.record_deviation("Second deviation note", task_id=task.id)
    service.select_panel("plan")
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    plan_widgets = rects["widgets"]["plan"]
    assert "deviation_banner" not in plan_widgets
    dev_banner = plan_widgets["task_deviation_banners"][task.id]
    _post_click((dev_banner.left + 24, dev_banner.centery))
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id == dev_one.id

    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    assert service.workspace.deviation_inspector_scroll > 0

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id == dev_two.id
    assert service.workspace.deviation_inspector_scroll == 0

    _post_key(pygame.K_LEFT)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id == dev_one.id

    _post_key(pygame.K_a, "a")
    workspace_app.run_frame(0.016)
    assert dev_one.acknowledged is True
    assert service.workspace.inspected_deviation_id == dev_one.id
    workspace_app.run_frame(0.5)
    assert service.workspace.inspected_deviation_id == dev_two.id

    rects = layout(workspace_app.screen.get_size(), service)
    inspector = rects["deviation_inspector"]
    assert inspector is not None
    _post_click(inspector["acknowledge"].center)
    workspace_app.run_frame(0.016)
    assert dev_two.acknowledged is True

    _post_click(inspector["acknowledge"].center)
    workspace_app.run_frame(0.016)
    assert dev_two.acknowledged is False
    assert service.workspace.inspected_deviation_id == dev_two.id

    from dandy_ide.domain.planning import WorkStatus

    task.status = WorkStatus.COMPLETE
    plan.status = WorkStatus.ATTENTION
    _post_key(pygame.K_a, "a")
    workspace_app.run_frame(0.016)
    assert dev_two.acknowledged is True
    assert plan.status == WorkStatus.COMPLETE

    _post_key(pygame.K_u, "u")
    workspace_app.run_frame(0.016)
    assert dev_two.acknowledged is False
    assert plan.status == WorkStatus.ATTENTION

    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True
    assert service.workspace.inspected_deviation_id is None


def test_alt_enter_and_ctrl_alt_enter_toggle_maximize_and_fullscreen_cleanly(
    workspace_app: WorkspaceApp,
) -> None:
    assert pygame.key.get_repeat() == (400, 33)
    initial_size = workspace_app.screen.get_size()
    assert workspace_app.is_maximized is False
    assert workspace_app.is_fullscreen is False
    assert workspace_app.windowed_size == initial_size

    workspace_app.service.explorer.explorer.focus_area = "tree"
    before_file = workspace_app.service.explorer.explorer.selected_file
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is True
    assert workspace_app.is_fullscreen is False
    assert workspace_app.service.explorer.explorer.selected_file == before_file
    assert workspace_app.service.explorer.explorer.focus_area == "tree"

    _post_key(pygame.K_KP_ENTER, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is False
    assert workspace_app.is_fullscreen is False

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is False

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is True
    assert workspace_app.is_maximized is False
    assert workspace_app.screen.get_size() == (1024, 768)

    pygame.event.post(pygame.event.Event(pygame.VIDEORESIZE, w=1024, h=768))
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is True
    assert workspace_app.screen.get_size() == (1024, 768)

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is False
    assert workspace_app.is_maximized is False
    assert workspace_app.screen.get_size() == initial_size

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is True
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is True
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is False
    assert workspace_app.is_maximized is True

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is True
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is False
    assert workspace_app.is_maximized is True


def test_window_shortcuts_work_in_fields_palette_and_os_window_events(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.service.select_panel("spec")
    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    _post_text("ALT+ENTER SPEC")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"
    assert workspace_app.buffer == "ALT+ENTER SPEC"

    _post_key(pygame.K_RETURN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is True
    assert workspace_app.active_field == "spec_end_state"
    assert workspace_app.buffer == "ALT+ENTER SPEC"

    _post_key(pygame.K_BACKSPACE)
    _post_key(pygame.K_BACKSPACE, mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "ALT+ENTER SP"

    _post_key(pygame.K_BACKSPACE, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "ALT+ENTER "

    workspace_app.service.execute_command("toggle_full_screen")
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is True

    workspace_app.service.execute_command("toggle_full_screen")
    workspace_app.run_frame(0.016)
    assert workspace_app.is_fullscreen is False

    pygame.event.post(pygame.event.Event(pygame.WINDOWRESTORED))
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is False

    pygame.event.post(pygame.event.Event(pygame.WINDOWMAXIMIZED))
    workspace_app.run_frame(0.016)
    assert workspace_app.is_maximized is True


def test_held_keys_repeat_characters_cursor_and_deletions_in_text_editors(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.service.select_panel("spec")
    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"

    _post_text("hello world")
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "hello world"
    assert workspace_app.cursor == 11

    # verified-live: SDL key-repeat events may omit unicode, so fall back to cached unicode.
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN, key=pygame.K_EXCLAIM, mod=0, unicode="!", scancode=0
        )
    )
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_EXCLAIM,
            mod=0,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    pygame.event.post(
        pygame.event.Event(pygame.KEYUP, key=pygame.K_EXCLAIM, mod=0, scancode=0)
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "hello world!!"
    assert workspace_app.cursor == 13

    for is_repeat in (False, True):
        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN,
                key=pygame.K_LEFT,
                mod=0,
                unicode="",
                scancode=0,
                repeat=is_repeat,
            )
        )
    workspace_app.run_frame(0.016)
    assert workspace_app.cursor == 11

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_DELETE,
            mod=0,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "hello world!"
    assert workspace_app.cursor == 11

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_LEFT,
            mod=pygame.KMOD_CTRL,
            unicode="",
            scancode=0,
        )
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.cursor == 6

    _post_text("brave ")
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "hello brave world!"
    assert workspace_app.cursor == 12

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_DELETE,
            mod=pygame.KMOD_CTRL,
            unicode="",
            scancode=0,
        )
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "hello brave "
    assert workspace_app.cursor == 12

    pygame.event.post(
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_HOME, mod=0, unicode="", scancode=0)
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.cursor == 0

    pygame.event.post(
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, mod=0, unicode="", scancode=0)
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.cursor == len(workspace_app.buffer)


def test_command_palette_supports_cursor_movement_and_held_repeat_editing(
    workspace_app: WorkspaceApp,
) -> None:
    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert workspace_app.service.palette.palette.open is True

    _post_text("plan task")
    workspace_app.run_frame(0.016)
    assert workspace_app.service.palette.palette.query == "plan task"
    assert workspace_app.service.palette.palette.cursor == 9

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_LEFT,
            mod=pygame.KMOD_CTRL,
            unicode="",
            scancode=0,
        )
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.service.palette.palette.cursor == 5

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_DELETE,
            mod=0,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    workspace_app.run_frame(0.016)
    assert workspace_app.service.palette.palette.query == "plan ask"
    assert workspace_app.service.palette.palette.cursor == 5

    _post_key(pygame.K_ESCAPE)
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_ESCAPE,
            mod=0,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.service.palette.palette.open is False


def test_held_non_repeating_keys_cannot_quit_or_bounce_and_textinput_deduplicates(
    workspace_app: WorkspaceApp,
) -> None:
    workspace_app.service.select_panel("spec")
    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_end_state"

    _post_key(pygame.K_a, "a")
    pygame.event.post(pygame.event.Event(pygame.TEXTINPUT, text="a"))
    pygame.event.post(pygame.event.Event(pygame.TEXTINPUT, text="é"))
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "aé"

    _post_key(pygame.K_ESCAPE)
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_ESCAPE,
            mod=0,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.active_field is None

    _post_key(pygame.K_s, "s", mod=pygame.KMOD_ALT)
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_s,
            mod=pygame.KMOD_ALT,
            unicode="s",
            scancode=0,
            repeat=True,
        )
    )
    assert workspace_app.run_frame(0.016) is True
    assert workspace_app.service.settings.open is True

    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN,
            key=pygame.K_q,
            mod=pygame.KMOD_CTRL,
            unicode="",
            scancode=0,
            repeat=True,
        )
    )
    assert workspace_app.run_frame(0.016) is True



def test_compact_explore_lists_recent_files_scrolls_and_opens_clicked_file(
    tmp_path: Path,
) -> None:
    created_paths: list[str] = []
    for file_index in range(30):
        target = tmp_path / f"module_{file_index:02d}.py"
        target.write_text(f"value = {file_index}\n", encoding="utf-8")
        created_paths.append(str(target))

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    service.settings.animations = False
    for file_path in created_paths:
        assert service.explorer_open_file(file_path) is True

    app = WorkspaceApp(size=(1024, 640), fps=0, service=service)
    try:
        app.service.select_panel("spec")
        app.service.tick(1.0)
        app.run_frame(0.016)

        rects = layout(app.screen.get_size(), app.service)
        explore_widgets = rects["widgets"]["explore"]
        initial_rows = explore_widgets["compact_recent_rows"]
        assert len(initial_rows) < 30
        assert initial_rows[0][0] == created_paths[-1]

        compact_area = explore_widgets["compact_recent_area"]
        pygame.event.post(
            pygame.event.Event(pygame.MOUSEMOTION, pos=compact_area.center)
        )
        pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-4))
        app.run_frame(0.016)
        assert app.service.explorer.explorer.recent_files_scroll > 0

        scrolled_rects = layout(app.screen.get_size(), app.service)
        scrolled_rows = scrolled_rects["widgets"]["explore"]["compact_recent_rows"]
        target_path, target_rect = scrolled_rows[2]
        assert target_path != created_paths[-1]

        _post_click(target_rect.center)
        app.run_frame(0.016)

        assert app.service.workspace.active_panel == "explore"
        assert app.service.explorer.explorer.selected_file == target_path
        assert app.service.explorer.explorer.focus_area == "viewer"
        assert app.service.explorer.explorer.recent_files[0] == target_path
    finally:
        pygame.quit()


def test_compact_explore_changes_footer_opens_changes_mode(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.explorer import GitChangeItem

    workspace_app.service.explorer.explorer.git_changes.set_changes(
        (GitChangeItem(path="main.py", status_code="M", scope="unstaged"),),
        is_git_repo=True,
    )
    workspace_app.service.select_panel("spec")
    workspace_app.service.tick(1.0)
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), workspace_app.service)
    footer_rect = rects["widgets"]["explore"]["compact_changes_footer"]
    assert footer_rect is not None
    spec_footer = rects["footers"]["spec"]
    assert footer_rect.top == spec_footer.top
    assert footer_rect.height == spec_footer.height

    _post_click(footer_rect.center)
    workspace_app.run_frame(0.016)

    assert workspace_app.service.workspace.active_panel == "spec"
    assert workspace_app.service.explorer.explorer.is_changes_mode is True

    _post_click(footer_rect.center)
    workspace_app.run_frame(0.016)

    assert workspace_app.service.workspace.active_panel == "spec"
    assert workspace_app.service.explorer.explorer.is_changes_mode is False


def test_s_hotkey_cycles_status_across_spec_plan_and_task(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    service = workspace_app.service
    spec = service.create_spec("Status hotkey regression")
    service.add_criterion("Cycles cleanly", spec.id)
    service.tick(0.1)
    plan = service.create_plan("Status Plan", "Ready", spec_id=spec.id)
    task = service.create_task("Status Task", plan_id=plan.id)

    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_m, "m")
    workspace_app.run_frame(0.016)
    assert spec.status == WorkStatus.REVIEWING

    service.select_panel("plan")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_m, "m")
    workspace_app.run_frame(0.016)
    assert plan.status == WorkStatus.REVIEWING

    plan_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["plan"]
    _task_id, _row_rect, status_rect = plan_widgets["task_rows"][0]
    _post_click(status_rect.center)
    workspace_app.run_frame(0.016)
    assert task.status == WorkStatus.REVIEWING


def test_archive_workflow_hotkeys_and_buttons_across_spec_plan_and_task(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    service = workspace_app.service
    spec = service.create_spec("Archive GUI Spec")
    service.add_criterion("Preserves everything", spec.id)
    service.tick(0.1)
    service.set_spec_status(WorkStatus.APPROVED, spec.id)
    plan = service.create_plan("Archive GUI Plan", "State ready", spec_id=spec.id)
    service.set_plan_status(WorkStatus.REVIEWING, plan.id)
    task = service.create_task("Archive GUI Task", plan_id=plan.id)
    service.set_task_status(WorkStatus.HALTED, task.id)
    deviation = service.record_deviation("Keep me intact", task_id=task.id)

    service.select_panel("plan")
    workspace_app.run_frame(0.016)
    plan_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["plan"]
    assert "deviation_banner" not in plan_widgets
    _post_click(plan_widgets["task_deviation_acks"][task.id].center)
    workspace_app.run_frame(0.016)
    assert deviation.acknowledged is True
    assert task.archived is False

    service.set_task_archived(True, task.id)
    assert task.archived is True
    assert task.status == WorkStatus.HALTED
    assert len(task.deviations) == 1
    service.set_task_archived(False, task.id)
    assert task.archived is False

    plan_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["plan"]
    _post_click(plan_widgets["archive_btn"].center)
    workspace_app.run_frame(0.016)
    assert plan.archived is True
    assert plan.status == WorkStatus.REVIEWING

    plan_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["plan"]
    assert plan_widgets.get("all_archived") is True
    _post_click(plan_widgets["toggle_archived"].center)
    workspace_app.run_frame(0.016)
    assert service.workspace.show_archived_plans is True
    assert spec.selected_plan is plan

    _post_key(pygame.K_a, "a", mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert plan.archived is False
    assert plan.status == WorkStatus.REVIEWING

    _post_key(pygame.K_h, "h", mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.workspace.show_archived_plans is False

    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_a, "a")
    workspace_app.run_frame(0.016)
    assert spec.archived is False

    _post_key(pygame.K_a, "A", mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert spec.archived is True
    assert spec.status == WorkStatus.APPROVED
    assert service.planning.library.selected_spec is None

    _post_key(pygame.K_h, "h")
    workspace_app.run_frame(0.016)
    assert service.workspace.show_archived_specs is True
    assert service.planning.library.selected_spec is spec

    _post_key(pygame.K_a, "A", mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert spec.archived is False
    assert spec.status == WorkStatus.APPROVED


def test_plan_shows_inline_deviations_on_each_task_card_above_status(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Inline Task Deviations")
    service.add_criterion("Every task shows its own deviation inline", spec.id)
    service.tick(0.1)
    plan = service.create_plan("Multi-Task Plan", "Render deviations per task", spec_id=spec.id)
    task_a = service.create_task("First task with warning", plan_id=plan.id)
    task_b = service.create_task("Second task with warning", plan_id=plan.id)
    task_c = service.create_task("Clean task without deviation", plan_id=plan.id)
    dev_a = service.record_deviation("Adjusted retry timeout on task A", task_id=task_a.id)
    dev_b = service.record_deviation("Skipped optional cache migration on task B", task_id=task_b.id)
    service.select_task(task_a.id)
    service.select_panel("plan")
    workspace_app.run_frame(0.016)

    plan_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["plan"]
    assert "deviation_banner" not in plan_widgets
    banners = plan_widgets["task_deviation_banners"]
    acks = plan_widgets["task_deviation_acks"]
    assert task_a.id in banners
    assert task_b.id in banners
    assert task_c.id not in banners

    row_map = {tid: (row_r, status_r) for tid, row_r, status_r in plan_widgets["task_rows"]}
    for tid in (task_a.id, task_b.id):
        row_rect, status_rect = row_map[tid]
        assert row_rect.contains(banners[tid])
        assert banners[tid].bottom <= status_rect.top

    _post_click(acks[task_b.id].center)
    workspace_app.run_frame(0.016)
    assert dev_b.acknowledged is True
    assert dev_a.acknowledged is False
    assert plan.selected_task is task_b


def test_compact_explore_shows_recent_changes_in_changes_mode_scrolls_and_opens_clicked_change(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES

    porcelain_lines = "\n".join(
        f" M src/file_{index:02d}.py" for index in range(25)
    )

    class FakeCodeRepo(StubCodeRepository):
        def current_branch(self) -> str | None:
            return "main"

        def status(self) -> str:
            return ""

        def porcelain_status(self) -> str | None:
            return porcelain_lines + "\n"

        def diff(self, path: str | None = None, staged: bool = False) -> str:
            return "@@ -1,1 +1,1 @@\n-old\n+new\n"

        def diff_head(self, path: str) -> str:
            return "@@ -1,1 +1,1 @@\n-old\n+new\n"

        def read(self, path: str) -> str:
            return "new\n"

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=FakeCodeRepo(),
    )
    service.settings.animations = False
    service.explorer_set_mode(EXPLORE_MODE_CHANGES)
    changes = service.explorer.explorer.git_changes.items
    assert len(changes) == 25

    app = WorkspaceApp(size=(1024, 640), fps=0, service=service)
    try:
        app.service.select_panel("spec")
        app.service.tick(1.0)
        app.run_frame(0.016)

        rects = layout(app.screen.get_size(), app.service)
        explore_widgets = rects["widgets"]["explore"]
        assert explore_widgets["compact_recent_mode"] == EXPLORE_MODE_CHANGES
        assert explore_widgets["compact_changes_footer"] is not None
        initial_rows = explore_widgets["compact_recent_rows"]
        assert len(initial_rows) < len(changes)
        assert initial_rows[0][0] == changes[0].key

        compact_area = explore_widgets["compact_recent_area"]
        pygame.event.post(
            pygame.event.Event(pygame.MOUSEMOTION, pos=compact_area.center)
        )
        pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-4))
        app.run_frame(0.016)
        assert app.service.explorer.explorer.recent_changes_scroll > 0

        scrolled_rects = layout(app.screen.get_size(), app.service)
        scrolled_rows = scrolled_rects["widgets"]["explore"]["compact_recent_rows"]
        target_key, target_rect = scrolled_rows[2]
        assert target_key != changes[0].key

        _post_click(target_rect.center)
        app.run_frame(0.016)

        assert app.service.workspace.active_panel == "explore"
        assert app.service.explorer.explorer.is_changes_mode is True
        assert app.service.explorer.explorer.git_changes.selected_key == target_key
        assert app.service.explorer.explorer.focus_area == "viewer"
    finally:
        pygame.quit()


def test_escape_does_not_exit_application(workspace_app: WorkspaceApp) -> None:
    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True

    _post_key(pygame.K_ESCAPE)
    assert workspace_app.run_frame(0.016) is True

    pygame.event.post(pygame.event.Event(pygame.QUIT))
    assert workspace_app.run_frame(0.016) is False


def test_spec_end_state_and_zero_state_scroll_with_mouse_wheel_and_reset_on_switch(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    long_end_state = "\n".join(
        f"Desired end-state paragraph line {index} with enough detail to wrap cleanly."
        for index in range(12)
    )
    first_spec = service.create_spec(long_end_state)
    second_spec = service.create_spec("Second concise spec")
    service.select_spec(first_spec.id)
    service.select_panel("spec")
    service.tick(1.0)
    first_spec.complete_zero_state(
        [
            f"Discovered architecture fact #{index} describing a subsystem invariant."
            for index in range(18)
        ]
    )
    service.planning._zero_state_jobs.clear()
    workspace_app.run_frame(0.016)

    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    detail_viewport = spec_widgets["detail_viewport"]

    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=detail_viewport.center))
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-3))
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_detail_scroll > 0

    scrolled_detail = service.workspace.spec_detail_scroll
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-100))
    workspace_app.run_frame(0.016)
    max_detail = service.workspace.spec_detail_scroll
    assert max_detail >= scrolled_detail

    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_detail_scroll < max_detail

    service.select_spec(second_spec.id)
    assert service.workspace.spec_detail_scroll == 0


def test_clicking_discover_chat_link_chips_navigates_ide(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.discover import parse_ide_links

    service = workspace_app.service
    linked_file = Path(service.project.root) / "linked.py"
    linked_file.write_text(
        "\n".join(f"value_{index} = {index}" for index in range(1, 51)),
        encoding="utf-8",
    )
    service.explorer.refresh()

    spec = service.create_spec("Spec from link click test")
    service.add_criterion("Link click opens spec", spec.id)
    workspace_app.run_frame(0.016)
    plan = service.create_plan("Plan from link click test", "State", spec.id)
    task = service.create_task("Task from link click test", plan.id)
    deviation = service.record_deviation("Deviation from link click test", task.id)

    chat = service.create_discover_chat("Clickable Links")
    reply = (
        f"See [linked.py](ide://file/linked.py#L25), "
        f"[Changes](ide://changes), "
        f"[Spec](ide://spec/{spec.id}), "
        f"[Plan](ide://plan/{plan.id}), "
        f"[Deviation](ide://deviation/{deviation.id}), "
        f"[Theme](ide://setting/appearance.theme)."
    )
    chat.add_user_message("Show links")
    chat.add_assistant_message(reply, links=parse_ide_links(reply), mark_unread=False)
    service.select_discover_chat(chat.id)

    def _chip_center(kind: str) -> tuple[int, int]:
        service.select_panel("discover")
        workspace_app.run_frame(0.016)
        assert workspace_app._last_layout is not None
        chips = workspace_app._last_layout["widgets"]["discover"]["link_buttons"]
        for link, chip_rect in chips:
            if link.kind == kind:
                return chip_rect.center
        raise AssertionError(f"Missing rendered chip for link kind {kind!r}")

    _post_click(_chip_center("file"))
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"
    assert service.explorer.explorer.selected_file == str(linked_file.resolve())
    assert service.explorer.explorer.target_scroll_offset == 24.0

    _post_click(_chip_center("changes"))
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"
    assert service.explorer.explorer.is_changes_mode is True

    _post_click(_chip_center("spec"))
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"
    assert service.planning.library.selected_spec is spec

    _post_click(_chip_center("plan"))
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "plan"
    assert service.planning.library.selected_plan is plan

    _post_click(_chip_center("deviation"))
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id == deviation.id
    service.close_deviation_inspector()

    previous_theme = service.settings.theme_mode
    _post_click(_chip_center("setting"))
    workspace_app.run_frame(0.016)
    assert service.settings.open is True
    assert service.settings.is_open("appearance") is True
    assert service.settings.theme_mode == previous_theme


def test_discover_chat_auto_scrolls_to_newest_message_and_respects_manual_scroll_up(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    chat = service.create_discover_chat("Long Conversation")
    for turn_index in range(10):
        chat.add_user_message(f"Question {turn_index}: explain subsystem {turn_index}")
        chat.add_assistant_message(
            f"Detailed architectural explanation for turn {turn_index} covering modules and data flow.",
            mark_unread=False,
        )
    service.select_discover_chat(chat.id)
    service.select_panel("discover")
    workspace_app.run_frame(0.016)

    assert workspace_app._last_layout is not None
    discover_widgets = workspace_app._last_layout["widgets"]["discover"]
    initial_max_scroll = discover_widgets["messages_max_scroll"]
    assert initial_max_scroll > 0
    assert chat.follow_tail is True
    assert chat.scroll_offset == float(initial_max_scroll)

    messages_area = discover_widgets["messages_area"]
    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=messages_area.center))
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=4))
    workspace_app.run_frame(0.016)
    assert chat.follow_tail is False
    assert chat.scroll_offset < float(initial_max_scroll)
    scrolled_up_offset = chat.scroll_offset

    chat.add_assistant_message("Background reply while user reads earlier history.", mark_unread=False)
    workspace_app.run_frame(0.016)
    assert chat.scroll_offset == scrolled_up_offset

    service.send_discover_message("Latest follow-up question", chat_id=chat.id)
    workspace_app.run_frame(0.016)
    new_max_scroll = workspace_app._last_layout["widgets"]["discover"]["messages_max_scroll"]
    assert chat.follow_tail is True
    assert new_max_scroll > initial_max_scroll
    assert chat.scroll_offset == float(new_max_scroll)


def test_clicking_compact_discover_chat_opens_chat_and_focuses_input(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    first_chat = service.create_discover_chat("First Topic")
    second_chat = service.create_discover_chat("Second Topic")
    service.select_panel("explore")
    workspace_app.run_frame(1.0)

    assert workspace_app._last_layout is not None
    compact_rows = workspace_app._last_layout["widgets"]["discover"]["chat_rows"]
    target_row = next(
        row_rect for chat_id, row_rect in compact_rows if chat_id == first_chat.id
    )
    _post_click(target_row.center)
    workspace_app.run_frame(0.016)

    assert service.workspace.active_panel == "discover"
    assert service.discover.library.selected_chat is first_chat
    assert service.discover.library.focus_area == "chat"
    assert workspace_app.active_field == "discover_input"
    assert second_chat.id != first_chat.id


def test_clicking_inline_markdown_ide_link_navigates_to_file_and_line(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.discover import parse_ide_links

    service = workspace_app.service
    target_file = Path(service.project.root) / "inline_target.py"
    target_file.write_text(
        "\n".join(f"line_{number} = {number}" for number in range(1, 30)) + "\n",
        encoding="utf-8",
    )
    service.explorer.refresh()

    chat = service.create_discover_chat("Inline Markdown Link")
    reply = "Check **definition** in [`inline_target.py`](ide://file/inline_target.py#L14) now."
    chat.add_user_message("Where is it?")
    chat.add_assistant_message(reply, links=parse_ide_links(reply), mark_unread=False)
    service.select_discover_chat(chat.id)
    service.select_panel("discover")
    workspace_app.run_frame(0.016)

    assert workspace_app._last_layout is not None
    file_rects = [
        rect
        for link, rect in workspace_app._last_layout["widgets"]["discover"]["link_buttons"]
        if link.kind == "file" and link.line == 14
    ]
    assert len(file_rects) >= 2
    inline_rect = min(file_rects, key=lambda rect: rect.top)
    pygame.event.post(
        pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=inline_rect.center
        )
    )
    workspace_app.run_frame(0.016)

    assert service.workspace.active_panel == "explore"
    assert service.explorer.explorer.selected_file == str(target_file.resolve())
    assert service.explorer.explorer.target_scroll_offset == 13.0


def test_spec_inline_edit_name_end_state_regenerate_remake_and_shift_enter(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.select_panel("spec")
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_n, unicode="n")
    workspace_app.run_frame(0.016)
    assert workspace_app.creating_spec is True
    assert workspace_app.active_field == "spec_end_state"

    for ch in "First line":
        _post_key(ord(ch.lower()), unicode=ch)
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_SHIFT)
    for ch in "Second line":
        _post_key(ord(ch.lower()), unicode=ch)
    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_new_name"
    for ch in "Multi Spec":
        _post_key(ord(ch.lower()), unicode=ch)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)

    spec = service.planning.library.selected_spec
    assert spec is not None
    assert workspace_app.creating_spec is False
    assert spec.end_state == "First line\nSecond line"
    assert spec.name == "Multi Spec"
    assert spec.can_revise is True

    _post_key(pygame.K_r, unicode="r")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_edit_name"
    assert workspace_app.buffer == "Multi Spec"
    for ch in " v2":
        _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert spec.name == "Multi Spec v2"

    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    assert "remake_btn" in spec_widgets
    assert "regenerate_zero_state" in spec_widgets
    _post_click(spec_widgets["end_state_box"].center)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_edit_end_state"
    assert workspace_app.buffer == "First line\nSecond line"
    for ch in " extended":
        _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert spec.end_state == "First line\nSecond line extended"
    assert any(
        "Regenerating zero state after editing" in entry.message
        for entry in service.console.console.entries
    )
    assert spec.zero_state_ready is True

    spec.complete_zero_state(["Old fact"])
    workspace_app.run_frame(0.016)
    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    _post_click(spec_widgets["regenerate_zero_state"].center)
    workspace_app.run_frame(0.016)
    assert any(
        "Regenerating zero state and spec name" in entry.message
        for entry in service.console.console.entries
    )
    assert spec.zero_state != ["Old fact"]
    assert spec.zero_state_ready is True

    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    _post_click(spec_widgets["remake_btn"].center)
    workspace_app.run_frame(0.016)
    assert service.planning.library.specifications == []
    assert workspace_app.creating_spec is True
    assert workspace_app.active_field == "spec_end_state"
    assert workspace_app.buffer == "First line\nSecond line extended"
    assert workspace_app._spec_draft_name == "Multi Spec v2"

    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    recreated = service.planning.library.selected_spec
    assert recreated is not None
    recreated.complete_zero_state(["Fresh fact"])
    service.add_criterion("Criteria ready", recreated.id)
    service.create_plan("Plan One", "Done", spec_id=recreated.id)
    workspace_app.run_frame(0.016)
    assert recreated.can_revise is False
    locked_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    assert "remake_btn" not in locked_widgets
    assert "regenerate_zero_state" not in locked_widgets

    _post_key(pygame.K_u, unicode="u")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert "locked" in service.notice.lower()


def test_window_title_includes_package_version(workspace_app: WorkspaceApp) -> None:
    from importlib.metadata import version

    import dandy
    from dandy_ide import __version__

    assert __version__ == dandy.__version__
    assert __version__ == version("dandy-ide")
    assert workspace_app.window.title == f"Dandy IDE v{__version__}"


def test_smoke_run_never_touches_workspace_state_file(
    tmp_path: Path, monkeypatch
) -> None:
    from dandy_ide.presentation.smoke import run_smoke

    state_dir = tmp_path / ".dandy" / "ide"
    state_dir.mkdir(parents=True)
    state_file = state_dir / "workspace.json"
    original_payload = (
        '{"last_project": "'
        + str(tmp_path)
        + '", "projects": {"'
        + str(tmp_path)
        + '": {"specifications": [{"id": "s1", "end_state": "Keep untouched", '
        '"status": "in_progress", "criteria": ["Safe"], "zero_state": ["Fact"], '
        '"zero_state_ready": true, "plans": [{"id": "p1", "name": "Live Plan", '
        '"planned_state": "Running", "status": "approved", "tasks": '
        '[{"id": "t1", "instructions": "Do work", "status": "approved"}]}]}]}}}'
    )
    state_file.write_text(original_payload, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    run_smoke(tmp_path)
    assert state_file.read_text(encoding="utf-8") == original_payload


def test_render_fingerprint_redraws_when_non_selected_plan_or_task_halts(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    service = workspace_app.service
    spec = service.create_spec("Redraw background status transitions")
    spec.complete_zero_state(["Fact"])
    service.add_criterion("Non-selected updates redraw", spec.id)
    plan_one = service.create_plan("Plan One", "First", spec.id)
    plan_two = service.create_plan("Plan Two", "Second", spec.id)
    task_one = service.create_task("Task One", plan_one.id)
    task_two = service.create_task("Task Two", plan_one.id)
    service.select_plan(plan_one.id)
    service.select_task(task_one.id)
    service.select_panel("plan")
    service.tick(6.0)
    workspace_app.run_frame(0.016)
    settled_renders = workspace_app.frames_rendered

    workspace_app.run_frame(0.016)
    assert workspace_app.frames_rendered == settled_renders

    task_two.status = WorkStatus.HALTED
    workspace_app.run_frame(0.016)
    assert workspace_app.frames_rendered == settled_renders + 1

    plan_two.status = WorkStatus.HALTED
    workspace_app.run_frame(0.016)
    assert workspace_app.frames_rendered == settled_renders + 2


def test_single_card_settings_modal_categories_scrolling_keymap_and_no_top_bar_keymap(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.settings import WorkspaceSettings

    service = workspace_app.service
    initial_rects = layout(workspace_app.screen.get_size(), service)
    assert "keymap_button_top" not in initial_rects

    _post_click(initial_rects["settings_button"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.open is True
    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    assert settings_w["active_category"] == "appearance"
    assert settings_w["sidebar"].width < settings_w["content_pane"].width

    app_controls_rect = dict(settings_w["categories"])["app_controls"]
    _post_click(app_controls_rect.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    assert rects["settings"] is not None
    assert rects["settings"]["active_category"] == "app_controls"

    keybindings_rect = dict(settings_w["categories"])["keybindings"]
    _post_click(keybindings_rect.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    assert rects["settings"] is not None
    assert rects["settings"]["active_category"] == "keybindings"
    assert rects["settings"]["reset_keymap_button"] is not None
    assert service.keymap_open is True
    assert service.settings.open is True
    service.close_keymap_panel()

    from dandy_ide.domain.settings.defaults import DEFAULT_SCHEMA

    overflow_props = {
        f"flag_{index}": {
            "type": "boolean",
            "default": index % 2 == 0,
            "title": f"Flag {index}",
        }
        for index in range(14)
    }
    service.workspace_service.settings = WorkspaceSettings(
        schema={
            "general": {
                "type": "object",
                "title": "General",
                "properties": overflow_props,
            },
            **DEFAULT_SCHEMA,
        }
    )
    service.toggle_settings()
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    assert settings_w["max_scroll"] > 0
    assert settings_w["scrollbar_thumb"] is not None

    workspace_app.handle_scroll(-2, settings_w["viewport"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_offset > 0

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.settings.open is False
    assert service.settings.scroll_offset == 0


def test_settings_alt_s_hotkey_height_and_keyboard_controls(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    assert service.settings.open is False

    _post_key(pygame.K_s, "s", mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.settings.open is True
    assert service.settings.focus_area == "categories"

    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    assert settings_w["rect"].height >= int(workspace_app.screen.get_height() * 0.75)

    categories = service.settings.top_categories()
    controls_idx = categories.index("app_controls")
    for _ in range(controls_idx):
        _post_key(pygame.K_DOWN)
        workspace_app.run_frame(0.016)
    assert service.settings.active_category() == "app_controls"
    assert service.settings.focus_area == "categories"

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.settings.focus_area == "rows"
    assert service.settings.focused_key == "app_controls.key_repeat"
    initial_repeat = service.settings.key_repeat
    _post_key(pygame.K_SPACE, " ")
    workspace_app.run_frame(0.016)
    assert service.settings.key_repeat is (not initial_repeat)
    _post_key(pygame.K_SPACE, " ")
    workspace_app.run_frame(0.016)
    assert service.settings.key_repeat is initial_repeat

    for _ in range(2):
        _post_key(pygame.K_DOWN)
        workspace_app.run_frame(0.016)
    assert service.settings.focused_key == "app_controls.scroll_speed"
    assert service.settings.scroll_speed == "normal"

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_speed == "fast"
    _post_key(pygame.K_LEFT)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_speed == "normal"

    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert service.settings.focus_area == "categories"

    # Step down to Keybindings category and start in-place rebind via keyboard.
    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    assert service.settings.active_category() == "keybindings"
    assert service.keymap_open is True

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.settings.focus_area == "rows"
    assert service.settings.focused_key == "keybindings.panel_explore"
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.keymap.capturing == "panel_explore"
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.keymap.capturing is None
    assert service.settings.open is True

    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert service.settings.focus_area == "categories"

    for _ in range(controls_idx + 1):
        _post_key(pygame.K_UP)
        workspace_app.run_frame(0.016)
    assert service.settings.active_category() == "appearance"

    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.settings.focus_area == "rows"
    assert service.settings.focused_key == "appearance.theme"

    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.settings.open_dropdown == "appearance.theme"
    initial_theme = str(service.settings.get("appearance.theme"))
    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.settings.open_dropdown is None
    assert str(service.settings.get("appearance.theme")) != initial_theme

    _post_key(pygame.K_s, "s", mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.settings.open is False


def test_settings_dropdown_toggle_switch_and_segmented_controls(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.toggle_settings()
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    theme_trigger = settings_w["control_rects"]["appearance.theme"]
    _post_click(theme_trigger.center)
    workspace_app.run_frame(0.016)
    assert service.settings.open_dropdown == "appearance.theme"

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.settings.open_dropdown is None
    assert service.settings.open is True

    _post_click(theme_trigger.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    dropdown = rects["settings"]["dropdown"]
    assert dropdown is not None
    one_dark_rect = dict(dropdown["items"])["one_dark"]
    _post_click(one_dark_rect.center)
    workspace_app.run_frame(0.016)
    assert service.settings.theme_choice == "one_dark"
    assert service.settings.open_dropdown is None

    animations_before = service.settings.animations
    animations_rect = rects["settings"]["control_rects"]["appearance.animations"]
    _post_click(animations_rect.center)
    workspace_app.run_frame(0.016)
    assert service.settings.animations is (not animations_before)

    typography_cat = dict(rects["settings"]["categories"])["typography"]
    _post_click(typography_cat.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    font_trigger = rects["settings"]["control_rects"]["typography.interface_font"]
    _post_click(font_trigger.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    font_dd = rects["settings"]["dropdown"]
    assert font_dd is not None
    assert font_dd["max_scroll"] > 0
    workspace_app.handle_scroll(-3, font_dd["menu_rect"].center)
    for _ in range(30):
        workspace_app.run_frame(0.03)
    assert service.settings.dropdown_scroll > 0
    rects = layout(workspace_app.screen.get_size(), service)
    scrolled_items = dict(rects["settings"]["dropdown"]["items"])
    assert "System Serif" in scrolled_items
    _post_click(scrolled_items["System Serif"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.interface_font == "System Serif"
    assert service.settings.open_dropdown is None

    app_ctrl_cat = dict(rects["settings"]["categories"])["app_controls"]
    _post_click(app_ctrl_cat.center)
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    speed_segments = dict(rects["settings"]["segmented_options"]["app_controls.key_repeat_speed"])
    _post_click(speed_segments["fast"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.key_repeat_speed == "fast"
    _post_click(speed_segments["slow"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.key_repeat_speed == "slow"

    scroll_segments = dict(
        rects["settings"]["segmented_options"]["app_controls.scroll_speed"]
    )
    _post_click(scroll_segments["fast"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_speed == "fast"
    _post_click(scroll_segments["slow"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_speed == "slow"
    _post_click(scroll_segments["normal"].center)
    workspace_app.run_frame(0.016)
    assert service.settings.scroll_speed == "normal"


def test_unified_smooth_wheel_scroll_speed_across_panels_and_setting(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.infrastructure.workspace_renderer.code_view import code_line_height

    service = workspace_app.service
    expected_px = code_line_height(workspace_app.renderer.painter) * 3.5

    chat = service.create_discover_chat("Smooth scroll chat")
    for idx in range(12):
        chat.add_user_message(f"Question {idx}: explain scroll consistency.")
        chat.add_assistant_message(
            f"Detailed reply {idx} verifying unified wheel scrolling speed and easing.",
            mark_unread=False,
        )
    service.select_discover_chat(chat.id)
    service.select_panel("discover")
    workspace_app.run_frame(0.016)
    assert workspace_app._last_layout is not None
    discover_area = workspace_app._last_layout["widgets"]["discover"]["messages_area"]
    start_offset = chat.scroll_offset
    assert start_offset > expected_px * 2

    service.settings.scroll_speed = "normal"
    workspace_app.handle_scroll(1, discover_area.center)
    normal_delta = start_offset - chat.scroll_offset
    assert normal_delta == pytest.approx(expected_px, abs=1.0)

    service.settings.scroll_speed = "slow"
    before_slow = chat.scroll_offset
    workspace_app.handle_scroll(1, discover_area.center)
    slow_delta = before_slow - chat.scroll_offset
    assert slow_delta == pytest.approx(expected_px * 0.6, abs=1.0)
    assert slow_delta < normal_delta

    service.settings.scroll_speed = "fast"
    before_fast = chat.scroll_offset
    workspace_app.handle_scroll(1, discover_area.center)
    fast_delta = before_fast - chat.scroll_offset
    assert fast_delta == pytest.approx(expected_px * 1.65, abs=1.0)
    assert fast_delta > normal_delta

    service.settings.scroll_speed = "normal"
    spec = service.create_spec("Smooth criteria scroll", name="Smooth Spec")
    spec.complete_zero_state(["Ready"])
    for idx in range(16):
        service.add_criterion(
            f"Criterion {idx + 1}: smooth mouse-wheel scrolling at unified speed.",
            spec.id,
        )
    service.select_spec(spec.id)
    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    detail_viewport = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"][
        "detail_viewport"
    ]

    service.settings.animations = True
    workspace_app.handle_scroll(-1, detail_viewport.center)
    assert service.workspace.spec_detail_scroll == 0
    assert service.has_active_motion() is True
    workspace_app.run_frame(0.016)
    mid_scroll = service.workspace.spec_detail_scroll
    assert 0 < mid_scroll < int(round(expected_px))
    for _ in range(40):
        workspace_app.run_frame(0.03)
    assert service.workspace.spec_detail_scroll == pytest.approx(
        int(round(expected_px)), abs=1
    )
    assert service.workspace._smooth_scrolls["spec_detail"].is_animating is False

    service.settings.animations = False
    service.select_panel("explore")
    service.explorer_open_file(str(Path(service.project.root) / "sample.py"))
    workspace_app.run_frame(0.016)
    viewer_center = layout(workspace_app.screen.get_size(), service)["widgets"][
        "explore"
    ]["viewer_pane"].center
    service.explorer.jump_to(0, animated=False)
    service.settings.scroll_speed = "slow"
    workspace_app.handle_scroll(-1, viewer_center)
    slow_lines = service.explorer.explorer.scroll_offset
    service.explorer.jump_to(0, animated=False)
    service.settings.scroll_speed = "fast"
    workspace_app.handle_scroll(-1, viewer_center)
    fast_lines = service.explorer.explorer.scroll_offset
    assert slow_lines == pytest.approx(3.5 * 0.6, abs=0.05)
    assert fast_lines == pytest.approx(3.5 * 1.65, abs=0.05)


def test_settings_performance_tab_renders_only_the_frame_rate_row(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.toggle_settings()
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    performance_cat = dict(rects["settings"]["categories"])["performance"]
    _post_click(performance_cat.center)
    workspace_app.run_frame(0.016)
    settings_w = layout(workspace_app.screen.get_size(), service)["settings"]
    assert settings_w is not None
    assert settings_w["active_category"] == "performance"
    assert [key for key, _row_rect in settings_w["rows"]] == ["performance.frame_rate"]


def test_settings_sounds_tab_preview_play_and_individual_toggles(
    workspace_app: WorkspaceApp,
) -> None:
    played: list[FeedbackEvent] = []

    class _RecordingSound:
        def play(self, event: FeedbackEvent) -> None:
            played.append(event)

    service = workspace_app.service
    service._sound_player = _RecordingSound()
    service.toggle_settings()
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    sounds_cat = dict(rects["settings"]["categories"])["sounds"]
    _post_click(sounds_cat.center)
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    assert settings_w["active_category"] == "sounds"
    assert "sounds.sound" not in settings_w["sound_play_buttons"]
    spec_play = settings_w["sound_play_buttons"]["sounds.spec_complete"]
    spec_toggle = settings_w["control_rects"]["sounds.spec_complete"]
    assert spec_play.right < spec_toggle.left

    played.clear()
    _post_click(spec_play.center)
    workspace_app.run_frame(0.016)
    assert played == [FeedbackEvent.SPEC_COMPLETE]
    assert service.settings.get("sounds.spec_complete") is True

    _post_click(spec_toggle.center)
    workspace_app.run_frame(0.016)
    assert service.settings.get("sounds.spec_complete") is False

    played.clear()
    service.emit(FeedbackEvent.SPEC_COMPLETE)
    service.emit(FeedbackEvent.CREATE)
    assert played == [FeedbackEvent.CREATE]

    played.clear()
    _post_click(spec_play.center)
    workspace_app.run_frame(0.016)
    assert played == [FeedbackEvent.SPEC_COMPLETE]
    assert service.settings.get("sounds.spec_complete") is False

    master_toggle = settings_w["control_rects"]["sounds.sound"]
    _post_click(master_toggle.center)
    workspace_app.run_frame(0.016)
    assert service.settings.sound is False

    played.clear()
    service.emit(FeedbackEvent.CREATE)
    _post_click(spec_play.center)
    _post_click(spec_toggle.center)
    workspace_app.run_frame(0.016)
    assert played == []
    assert service.settings.get("sounds.spec_complete") is False


def test_settings_notifications_category_test_button_and_window_focus_events(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.events import Notification, NotificationKind

    delivered: list[Notification] = []

    class _RecordingNotifier:
        def notify(self, notification: Notification) -> None:
            delivered.append(notification)

    service = workspace_app.service
    service._desktop_notifier = _RecordingNotifier()

    focus_lost = getattr(pygame, "WINDOWFOCUSLOST", None)
    focus_gained = getattr(pygame, "WINDOWFOCUSGAINED", None)
    if focus_lost is not None and focus_gained is not None:
        pygame.event.post(pygame.event.Event(focus_lost))
        workspace_app.run_frame(0.016)
        assert service.window_focused is False

        pygame.event.post(pygame.event.Event(focus_gained))
        workspace_app.run_frame(0.016)
        assert service.window_focused is True

    service.toggle_settings()
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    notif_cat = dict(rects["settings"]["categories"])["notifications"]
    _post_click(notif_cat.center)
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    settings_w = rects["settings"]
    assert settings_w is not None
    assert settings_w["active_category"] == "notifications"
    assert "notifications.enabled" not in settings_w["notification_test_buttons"]
    assert "notifications.when" not in settings_w["notification_test_buttons"]
    test_btn = settings_w["notification_test_buttons"]["notifications.spec_complete"]
    toggle_btn = settings_w["control_rects"]["notifications.spec_complete"]
    assert test_btn.right < toggle_btn.left

    delivered.clear()
    _post_click(test_btn.center)
    workspace_app.run_frame(0.016)
    assert len(delivered) == 1
    assert delivered[0].kind is NotificationKind.SPEC_COMPLETE
    assert service.settings.get("notifications.spec_complete") is True


def test_explore_tree_backspace_edits_active_search_and_focuses_search_field(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.select_panel("explore")
    service.explorer.explorer.focus_area = "tree"
    service.explorer.set_search("alpha_beta")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None

    _post_key(pygame.K_BACKSPACE)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.search_query == "alpha_bet"
    assert workspace_app.active_field == "explore_search"
    assert workspace_app.buffer == "alpha_bet"

    _post_key(pygame.K_BACKSPACE)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.search_query == "alpha_be"

    workspace_app._blur_field()
    service.explorer.set_search("foo bar")
    _post_key(pygame.K_BACKSPACE, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.search_query == "foo "
    assert workspace_app.active_field == "explore_search"

    workspace_app._blur_field()
    service.explorer.explorer.focus_area = "viewer"
    _post_key(pygame.K_BACKSPACE)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.search_query == "foo "
    assert workspace_app.active_field is None

    service.explorer.explorer.focus_area = "tree"
    service.explorer.clear_search()
    _post_key(pygame.K_BACKSPACE)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None


def test_project_title_dropdown_reset_workspace_confirmation_flow(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Spec to clear on reset")
    service.create_discover_chat("Chat to clear on reset")
    service.select_panel("spec")
    service.tick(1.0)
    workspace_app.run_frame(0.016)

    assert len(service.planning.library.specifications) == 1
    assert len(service.discover.library.chats) == 1

    rects = layout(workspace_app.screen.get_size(), service)
    _post_click(rects["project_button"].center)
    workspace_app.run_frame(0.016)
    assert service.workspace.project_dropdown_open is True
    assert service.workspace.project_reset_confirming is False

    open_rects = layout(workspace_app.screen.get_size(), service)
    dropdown = open_rects["project_dropdown"]
    assert dropdown is not None
    assert dropdown["reset"] is not None
    _post_click(dropdown["reset"].center)
    workspace_app.run_frame(0.016)
    assert service.workspace.project_dropdown_open is True
    assert service.workspace.project_reset_confirming is True
    assert len(service.planning.library.specifications) == 1

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.workspace.project_dropdown_open is True
    assert service.workspace.project_reset_confirming is False

    open_rects = layout(workspace_app.screen.get_size(), service)
    assert open_rects["project_dropdown"] is not None
    assert open_rects["project_dropdown"]["reset"] is not None
    _post_click(open_rects["project_dropdown"]["reset"].center)
    workspace_app.run_frame(0.016)
    confirm_rects = layout(workspace_app.screen.get_size(), service)
    assert confirm_rects["project_dropdown"] is not None
    assert confirm_rects["project_dropdown"]["cancel_reset"] is not None
    _post_click(confirm_rects["project_dropdown"]["cancel_reset"].center)
    workspace_app.run_frame(0.016)
    assert service.workspace.project_reset_confirming is False
    assert len(service.planning.library.specifications) == 1

    open_rects = layout(workspace_app.screen.get_size(), service)
    assert open_rects["project_dropdown"] is not None
    assert open_rects["project_dropdown"]["reset"] is not None
    _post_click(open_rects["project_dropdown"]["reset"].center)
    workspace_app.run_frame(0.016)
    confirm_rects = layout(workspace_app.screen.get_size(), service)
    assert confirm_rects["project_dropdown"] is not None
    assert confirm_rects["project_dropdown"]["confirm_reset"] is not None
    _post_click(confirm_rects["project_dropdown"]["confirm_reset"].center)
    workspace_app.run_frame(0.016)

    assert service.workspace.project_dropdown_open is False
    assert service.workspace.project_reset_confirming is False
    assert service.workspace.active_panel == "explore"
    assert service.planning.library.specifications == []
    assert service.discover.library.chats == []
    assert service.notice == "Workspace reset"



def test_plan_tab_focus_task_controls_approve_cancel_and_two_way_drafts(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    service = workspace_app.service
    spec = service.create_spec("Unified planning ergonomics")
    service.add_criterion("Tasks are keyboard navigable", spec.id)
    spec.complete_zero_state(["Pure Python domain"])
    service.planning._zero_state_jobs.clear()
    plan = service.create_plan("Alpha", "First planned state", spec_id=spec.id)
    first = service.create_task("First task", plan_id=plan.id)
    second = service.create_task("Second task", plan_id=plan.id)
    service.select_task(first.id)

    service.select_panel("spec")
    service.set_spec_focus_area("detail")
    service.tick(1.0)
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "plan"

    service.tick(1.0)
    _post_key(pygame.K_SPACE, " ")
    workspace_app.run_frame(0.016)
    assert plan.status == WorkStatus.APPROVED
    assert plan.approval_countdown > 0.0
    _post_key(pygame.K_SPACE, " ")
    workspace_app.run_frame(0.016)
    assert plan.status == WorkStatus.PLANNING
    assert plan.approval_countdown == 0.0

    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert service.workspace.plan_focus_area == "tasks"
    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    assert plan.selected_task is second
    _post_key(pygame.K_u, "u")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "plan_edit_task"
    _post_text(" updated")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert second.instructions == "Second task updated"
    _post_key(pygame.K_UP, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert plan.tasks[0].id == second.id
    _post_key(pygame.K_a, "a")
    workspace_app.run_frame(0.016)
    assert second.archived is False
    _post_key(pygame.K_a, "A", mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert second.archived is True
    assert plan.archived is False
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.workspace.plan_focus_area == "plans"

    _post_key(pygame.K_n, "n")
    workspace_app.run_frame(0.016)
    _post_text("Beta")
    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "plan_new_state"
    _post_text("Beta state")
    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "plan_new_name"
    assert workspace_app.buffer == "Beta"
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    created = spec.selected_plan
    assert created is not None and created.name == "Beta" and created.planned_state == "Beta state"



def test_deviation_inspector_slide_animation_on_step_and_acknowledge(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.settings.animations = True
    spec = service.create_spec("Slide deviation inspector")
    service.add_criterion("Transitions smoothly", spec.id)
    spec.complete_zero_state(["Domain layer ready"])
    service.planning._zero_state_jobs.clear()
    plan = service.create_plan("Polish", "Animated deviations", spec_id=spec.id)
    task = service.create_task("Record deviations", plan_id=plan.id)
    first = service.record_deviation("First deviation summary", task_id=task.id)
    second = service.record_deviation("Second deviation summary", task_id=task.id)
    third = service.record_deviation("Third deviation summary", task_id=task.id)

    service.inspect_deviation(first.id)
    assert service.workspace.deviation_slide.active is False

    service.step_inspected_deviation(1)
    slide = service.workspace.deviation_slide
    assert slide.active is True
    assert slide.direction == 1
    assert slide.outgoing_id == first.id
    assert slide.outgoing_acknowledged is False
    assert service.has_active_motion() is True
    workspace_app.run_frame(0.05)
    assert 0.0 < slide.progress < 1.0

    service.step_inspected_deviation(-1)
    assert slide.active is True
    assert slide.direction == -1
    assert slide.outgoing_id == second.id

    service.tick(1.0)
    assert slide.active is False
    assert slide.outgoing_id is None

    service.acknowledge_inspected_deviation(advance=True)
    # Waits 500ms on the acknowledged item before sliding to the next deviation.
    assert service.workspace.inspected_deviation_id == first.id
    assert slide.active is False
    assert service.next_idle_wake_seconds() <= 0.5
    service.tick(0.25)
    assert service.workspace.inspected_deviation_id == first.id
    service.tick(0.25)
    assert service.workspace.inspected_deviation_id == second.id
    assert slide.active is True
    assert slide.direction == 1
    assert slide.outgoing_id == first.id
    assert slide.outgoing_acknowledged is True

    service.settings.animations = False
    service.acknowledge_inspected_deviation(advance=True)
    assert service.workspace.inspected_deviation_id == second.id
    service.tick(0.5)
    assert service.workspace.inspected_deviation_id == third.id
    assert slide.active is False

    # Unacknowledging during the 500ms hold cancels the pending advance.
    service.settings.animations = True
    service.step_inspected_deviation(-1)
    assert slide.active is True
    service.tick(1.0)
    service.unacknowledge_inspected_deviation()
    service.acknowledge_inspected_deviation(advance=True)
    assert service.workspace.pending_deviation_advance is not None
    service.unacknowledge_inspected_deviation()
    assert service.workspace.pending_deviation_advance is None
    service.tick(0.6)
    assert service.workspace.inspected_deviation_id == second.id

    service.step_inspected_deviation(-1)
    assert slide.active is True
    service.close_deviation_inspector()
    assert slide.active is False


def test_plan_panel_q_hotkey_opens_deviation_inspector_and_v_no_longer_opens_it(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Q hotkey deviations")
    service.add_criterion("Deviations open on q", spec.id)
    spec.complete_zero_state(["Plan panel ready"])
    service.planning._zero_state_jobs.clear()
    plan = service.create_plan("Hotkeys", "Deviations on q", spec_id=spec.id)
    task = service.create_task("Record deviations", plan_id=plan.id)
    recorded = service.record_deviation("Shifted binding from v to q", task_id=task.id)
    service.select_panel("plan")
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_v, "v")
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id is None

    _post_key(pygame.K_q, "q")
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id == recorded.id

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_deviation_id is None


def test_git_branch_dropdown_and_explore_changes_commit_and_history_ui(
    tmp_path: Path,
) -> None:
    import subprocess

    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
    from dandy_ide.infrastructure.git_code_repository import GitCodeRepository

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (tmp_path / "app.py").write_text("a = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "initial")

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
    )
    app = WorkspaceApp(fps=0, service=service)
    try:
        app.run_frame(0.016)
        rects = layout(app.screen.get_size(), service)
        assert rects["branch_button"] is not None

        _post_click(rects["branch_button"].center)
        app.run_frame(0.016)
        assert service.workspace.branch_dropdown_open is True

        rects = layout(app.screen.get_size(), service)
        bd = rects["branch_dropdown"]
        assert bd is not None and bd["new_branch_input"] is not None
        _post_click(bd["new_branch_input"].center)
        app.run_frame(0.016)
        assert app.active_field == "git_new_branch"
        _post_text("feat/ui-git")
        _post_key(pygame.K_RETURN)
        app.run_frame(0.016)
        assert service.project.git_branch == "feat/ui-git"
        assert service.workspace.branch_dropdown_open is False

        (tmp_path / "app.py").write_text("a = 2\n", encoding="utf-8")
        service.explorer_set_mode("changes")
        app.run_frame(0.016)
        assert len(service.explorer.explorer.git_changes.items) == 1

        _post_key(pygame.K_SPACE, " ")
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.staged_count == 1

        _post_key(pygame.K_c, "c")
        app.run_frame(0.016)
        assert app.active_field == "git_commit_message"
        _post_text("Update a to 2")
        _post_key(pygame.K_RETURN)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.items == ()

        rects = layout(app.screen.get_size(), service)
        explore_header = rects["headers"]["explore"]
        history_btn = rects["widgets"]["explore"].get("mode_history")
        assert history_btn is not None
        assert history_btn.width == history_btn.height == explore_header.height
        assert explore_header.contains(history_btn)

        _post_click(history_btn.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is True
        assert service.explorer.explorer.git_changes.commits[0].subject == "Update a to 2"

        _post_click(history_btn.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is False
        assert service.explorer.explorer.is_changes_mode is True

        # 'H' (Shift+H) toggles History and returns to whichever Explore mode & focus area we came from.
        _post_key(pygame.K_h, "H", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is True
        _post_key(pygame.K_h, "H", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is False
        assert service.explorer.explorer.is_changes_mode is True

        service.explorer_set_mode("files")
        service.explorer.explorer.focus_area = "viewer"
        app.run_frame(0.016)
        _post_key(pygame.K_h, "H", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is True
        assert service.explorer.explorer.focus_area == "tree"
        _post_key(pygame.K_h, "H", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert service.explorer.explorer.focus_area == "viewer"

        # 'f' jumps straight to the file tree from viewer, changes, or history.
        _post_key(pygame.K_f, "f")
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert service.explorer.explorer.focus_area == "tree"

        service.explorer_set_mode("changes")
        service.explorer.explorer.focus_area = "viewer"
        app.run_frame(0.016)
        _post_key(pygame.K_f, "f")
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert service.explorer.explorer.focus_area == "tree"

        service.explorer_toggle_history()
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is True
        _post_key(pygame.K_f, "f")
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == "files"
        assert service.explorer.explorer.focus_area == "tree"

        (tmp_path / "app.py").write_text("a = 3\n", encoding="utf-8")
        service.explorer_set_mode("changes")
        service.explorer.explorer.focus_area = "tree"
        app.run_frame(0.016)
        _post_key(pygame.K_x, "x")
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.pending_discard_key == "unstaged:app.py"
        _post_key(pygame.K_ESCAPE)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.pending_discard_key is None
        assert (tmp_path / "app.py").read_text(encoding="utf-8") == "a = 3\n"
    finally:
        pygame.quit()


def test_clicking_side_panel_footer_focuses_that_panel(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.select_panel("explore")
    workspace_app.run_frame(0.016)

    for target_panel in ("discover", "spec", "plan"):
        service.select_panel("explore")
        service.tick(1.0)
        workspace_app.run_frame(0.016)
        rects = layout(workspace_app.screen.get_size(), service)
        footer = rects["footers"].get(target_panel)
        assert footer is not None
        _post_click(footer.center)
        workspace_app.run_frame(0.016)
        assert service.workspace.active_panel == target_panel


def test_agent_console_halt_and_resume_button_restarts_plan(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service

    class PendingAgentRunner(FakeAgentRunner):
        def __init__(self) -> None:
            super().__init__()
            self.release = False

        def poll(self, run_id: str) -> AgentResult | None:
            if not self.release:
                return None
            return super().poll(run_id)

    pending_agent = PendingAgentRunner()
    service._agent = pending_agent
    service.planning._agent = pending_agent

    spec = service.create_spec("Tighten sidebar spacing", mode="quick")
    plan = spec.plans[0]
    service.select_panel("plan")
    service.run_plan(plan.id)
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service)
    console_w = rects["agent_console"]
    assert console_w["halt"] is not None
    assert console_w["resume"] is None

    _post_click(console_w["halt"].center)
    workspace_app.run_frame(0.016)
    assert service.planning.is_agent_running is False
    assert plan.status.value == "halted"

    rects = layout(workspace_app.screen.get_size(), service)
    console_w = rects["agent_console"]
    assert console_w["halt"] is None
    assert console_w["resume"] is not None

    _post_click(console_w["resume"].center)
    workspace_app.run_frame(0.016)
    assert service.planning.is_agent_running is True
    assert plan.status.value == "in_progress"

    pending_agent.release = True
    workspace_app.run_frame(0.016)
    assert service.planning.is_agent_running is False
    assert plan.status.value == "complete"



def test_command_palette_category_chips_scroll_and_task_focus(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.palette import PaletteCategory

    service = workspace_app.service
    spec = service.create_spec("Palette integration")
    service.add_criterion("Palette jumps cleanly", spec.id)
    spec.complete_zero_state(["Domain pure"])
    service.planning._zero_state_jobs.clear()
    plan = service.create_plan("Palette Plan", "Clean UI", spec_id=spec.id)
    for index in range(12):
        service.create_task(f"Task item {index}", plan_id=plan.id)

    service.open_command_palette()
    workspace_app.run_frame(0.016)
    rects = layout(workspace_app.screen.get_size(), service)
    pal_w = rects["palette"]
    assert pal_w is not None

    task_chip = next(
        chip_rect
        for cat_key, _label, chip_rect in pal_w["category_chips"]
        if cat_key == "task"
    )
    _post_click(task_chip.center)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PaletteCategory.TASK
    assert len(service.palette.filtered()) == 12

    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=pal_w["list_area"].center))
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-1))
    workspace_app.run_frame(0.016)
    assert service.palette.palette.scroll_offset > 0

    _post_key(pygame.K_PAGEDOWN)
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is False
    assert service.workspace.active_panel == "plan"
    assert service.workspace.plan_focus_area == "tasks"


def test_command_palette_tab_double_ctrl_p_and_ctrl_shift_p_filtering(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.palette import PALETTE_FILTER_ORDER, PaletteCategory

    service = workspace_app.service

    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is True
    assert service.palette.palette.category_filter is None

    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PaletteCategory.FILE

    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PaletteCategory.CHAT

    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PaletteCategory.SPEC

    _post_key(pygame.K_TAB, mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PaletteCategory.CHAT

    for _ in range(2):
        _post_key(pygame.K_TAB, mod=pygame.KMOD_SHIFT)
        workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter is None

    _post_key(pygame.K_TAB, mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.category_filter == PALETTE_FILTER_ORDER[-1]

    _post_key(pygame.K_p, "P", mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is True
    assert service.palette.palette.category_filter == PaletteCategory.COMMAND

    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.selected_index == 1
    _post_key(pygame.K_UP)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.selected_index == 0

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is False

    _post_key(pygame.K_p, "P", mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is True
    assert service.palette.palette.category_filter == PaletteCategory.COMMAND

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_SLASH, "/")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "explore_search"

    _post_key(pygame.K_p, "P", mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert service.palette.palette.open is True
    assert service.palette.palette.category_filter == PaletteCategory.COMMAND


def test_panel_letter_hotkeys_switch_panels_and_ignore_modifiers_fields_and_overlays(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.select_panel("explore")
    service.explorer.explorer.focus_area = "tree"
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_d, "d")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "discover"
    assert workspace_app.active_field is None

    _post_key(pygame.K_s, "s")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"

    _post_key(pygame.K_p, "p")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "plan"

    _post_key(pygame.K_e, "e")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"

    for key, expected in (
        (pygame.K_2, "discover"),
        (pygame.K_3, "spec"),
        (pygame.K_4, "plan"),
        (pygame.K_1, "explore"),
    ):
        _post_key(key)
        workspace_app.run_frame(0.016)
        assert service.workspace.active_panel == expected

    for mod in (
        pygame.KMOD_SHIFT,
        pygame.KMOD_CTRL,
        pygame.KMOD_ALT,
        pygame.KMOD_META,
    ):
        for key, char in (
            (pygame.K_d, "d"),
            (pygame.K_s, "s"),
            (pygame.K_p, "p"),
        ):
            if mod == pygame.KMOD_CTRL and key == pygame.K_p:
                continue
            _post_key(key, char, mod=mod)
            workspace_app.run_frame(0.016)
            assert service.workspace.active_panel == "explore", f"switched on {mod=}, {char=}"

    _post_key(pygame.K_p, "p", mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.palette.palette.open is True
    assert service.workspace.active_panel == "explore"
    service.close_command_palette()
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_SLASH, "/")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "explore_search"
    for key, ch in (
        (pygame.K_e, "e"),
        (pygame.K_d, "d"),
        (pygame.K_s, "s"),
        (pygame.K_p, "p"),
    ):
        _post_key(key, ch)
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "edsp"
    assert service.workspace.active_panel == "explore"
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None

    service.toggle_settings()
    workspace_app.run_frame(0.016)
    assert service.settings.open is True
    _post_key(pygame.K_p, "p")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"


def test_g_toggles_explore_changes_and_shift_g_runs_generate_actions(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    workspace_app.run_frame(0.016)

    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"
    _post_key(pygame.K_g, "g")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"
    assert service.explorer.explorer.mode == "changes"

    _post_key(pygame.K_g, "g")
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.mode == "files"

    _post_key(pygame.K_SLASH, "/")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "explore_search"
    _post_key(pygame.K_g, "g")
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "g"
    assert service.explorer.explorer.mode == "files"
    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)

    service.toggle_settings()
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_g, "g")
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.mode == "files"
    service.toggle_settings()
    workspace_app.run_frame(0.016)

    spec = service.create_spec("Build feature")
    service.add_criterion("Works cleanly")
    service.tick(0.1)
    assert len(spec.plans) == 0
    service.select_panel("spec")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_g, "G", mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"
    assert service.explorer.explorer.mode == "files"
    assert len(spec.plans) > 0

    plan = service.create_plan("Plan A", "Deliver Plan A")
    assert len(plan.tasks) == 0
    service.select_panel("plan")
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_g, "G", mod=pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "plan"
    assert service.explorer.explorer.mode == "files"
    assert len(plan.tasks) > 0


def test_spec_question_inspector_keyboard_and_click_flow(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec = service.create_spec("Build sync engine", mode="full")
    spec.complete_zero_state(["Uses JSON persistence"])
    spec.add_criterion("Sync works offline")
    q1 = spec.add_question(
        "Which merge strategy?",
        context="Concurrent edits happen offline.",
        options=("Three-way merge", "Last-write-wins"),
    )
    q2 = spec.add_question(
        "Custom sync interval?",
        context="Balance freshness and battery.",
        options=("Every 30 seconds", "Manual only"),
    )
    service.select_panel("spec")
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_q, "q")
    pygame.event.post(pygame.event.Event(pygame.TEXTINPUT, text="q"))
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_question_id == q1.id
    assert workspace_app.active_field == "question_answer"
    assert workspace_app.buffer == ""

    _post_text("1, with conflict prompt")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert q1.answer == "Three-way merge, with conflict prompt"
    assert service.workspace.inspected_question_id == q1.id
    workspace_app.run_frame(0.5)
    assert service.workspace.inspected_question_id == q2.id
    assert workspace_app.active_field == "question_answer"
    assert workspace_app.buffer == ""

    _post_text("Every 2 minutes")
    _post_key(pygame.K_RETURN, mod=pygame.KMOD_SHIFT)
    _post_text("Plus manual refresh button")
    _post_key(pygame.K_RETURN)
    workspace_app.run_frame(0.016)
    assert q2.answer == "Every 2 minutes\nPlus manual refresh button"
    assert service.workspace.inspected_question_id == q2.id
    workspace_app.run_frame(0.5)
    assert service.workspace.inspected_question_id is None
    assert workspace_app.active_field is None

    rects = layout(workspace_app.screen.get_size(), service)
    banner_rect = rects["widgets"]["spec"]["question_banner"]
    _post_click(banner_rect.center)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_question_id == q1.id
    assert workspace_app.active_field == "question_answer"

    _post_key(pygame.K_TAB)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_question_id == q2.id
    assert workspace_app.active_field == "question_answer"

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert service.workspace.inspected_question_id is None
    assert workspace_app.active_field is None


def test_workspace_app_tracks_performance_frame_rate_setting_live(tmp_path):
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        detected_refresh_rate=144,
    )
    app = WorkspaceApp(size=(1024, 640), service=service)
    try:
        assert app.fps == 144

        service.select_setting("performance.frame_rate")
        assert service.settings.frame_rate_choice == "60"
        assert app.fps == 60

        service.settings.frame_rate_choice = "240"
        assert app.fps == 240

        service.settings.frame_rate_choice = "unlimited"
        assert app.fps == 0

        app.fps = 0
        service.settings.frame_rate_choice = "120"
        assert app.fps == 0
    finally:
        app.presenter.release()
        pygame.quit()


def test_workspace_app_zoom_hotkeys_and_palette_commands(tmp_path):
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        detected_scale_factor=1.25,
    )
    app = WorkspaceApp(size=(1024, 640), fps=0, service=service)
    try:
        assert service.settings.ui_scale == 1.25
        assert service.settings.ui_scale_choice == "auto"

        initial_size = tuple(app.window.size)
        _post_key(pygame.K_EQUALS, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.settings.ui_scale == 1.5
        assert service.settings.ui_scale_choice == "1.5"
        assert tuple(app.window.size) == initial_size

        app.active_field = "explore_search"
        _post_key(pygame.K_EQUALS, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.settings.ui_scale == 1.75

        _post_key(pygame.K_MINUS, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.settings.ui_scale == 1.5

        _post_key(pygame.K_0, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.settings.ui_scale_choice == "auto"
        assert service.settings.ui_scale == 1.25

        assert service.execute_command("ui_zoom_in") == "UI Scale: 150%"
        assert service.settings.ui_scale == 1.5
        assert service.execute_command("ui_zoom_out") == "UI Scale: 125%"
        assert service.settings.ui_scale == 1.25
        assert service.execute_command("ui_zoom_reset") == "UI Scale: Auto (125%)"
        assert service.settings.ui_scale_choice == "auto"
    finally:
        app.presenter.release()
        pygame.quit()


def test_workspace_app_updates_scale_refresh_and_clamps_window_on_monitor_change(tmp_path):
    from dandy_ide.infrastructure.display_scale import DisplaySnapshot, MonitorGeometry

    laptop = MonitorGeometry(
        name="eDP-1", x=0, y=0, width=2880, height=1800, scale=1.75, refresh_rate=120, primary=True
    )
    external = MonitorGeometry(
        name="HDMI-1", x=0, y=0, width=1600, height=900, scale=1.0, refresh_rate=60, primary=False
    )
    active_snapshot = [
        DisplaySnapshot(scale_factor=1.75, refresh_rate=120, monitor=laptop)
    ]

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        detected_scale_factor=1.75,
        detected_refresh_rate=120,
    )
    app = WorkspaceApp(
        size=(1100, 700),
        service=service,
        display_probe=lambda _pos, _size, _idx: active_snapshot[0],
    )
    try:
        assert service.settings.ui_scale == 1.75
        assert app.fps == 120
        assert tuple(app.window.size) == (1925, 1225)

        active_snapshot[0] = DisplaySnapshot(
            scale_factor=1.0, refresh_rate=60, monitor=external
        )
        display_changed = getattr(pygame, "WINDOWDISPLAYCHANGED", None)
        assert display_changed is not None
        pygame.event.post(pygame.event.Event(display_changed, {"display_index": 1}))
        app.run_frame(0.016)

        assert service.settings.ui_scale == 1.0
        assert app.fps == 60
        assert "100%" in (service.notice or "")
        assert tuple(app.window.size) == (1100, 700)
        assert app.screen.get_size() == (1100, 700)
    finally:
        app.presenter.release()
        pygame.quit()


def test_workspace_app_spec_discovery_context_edit_and_open_source_chat(tmp_path):
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    chat = service.create_discover_chat("Architecture discussion")
    spec = service.planning.create_spec(
        "Use Code Font in console output",
        str(tmp_path),
        name="Console Code Font",
        mode="quick",
        context="Agreed fix: pass font=painter.code_font in console.py.",
        source_chat_id=chat.id,
    )
    service.select_spec(spec.id)
    service.select_panel("spec")
    service.tick(1.0)

    app = WorkspaceApp(size=(1280, 800), fps=0, service=service)
    try:
        app.run_frame(0.016)
        rects = layout(app.screen.get_size(), service)
        spec_widgets = rects["widgets"]["spec"]
        assert "context_box" in spec_widgets
        assert "source_chat_btn" in spec_widgets

        _post_click(spec_widgets["context_box"].center)
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONUP, button=1, pos=spec_widgets["context_box"].center
            )
        )
        app.run_frame(0.016)
        assert app.active_field == "spec_edit_context"
        app.buffer = "Updated fix: also scale row height in layout_console.py."
        app.cursor = len(app.buffer)
        _post_key(pygame.K_RETURN)
        app.run_frame(0.016)
        assert spec.context == "Updated fix: also scale row height in layout_console.py."

        rects = layout(app.screen.get_size(), service)
        _post_click(rects["widgets"]["spec"]["source_chat_btn"].center)
        app.run_frame(0.016)
        assert service.workspace.active_panel == "discover"
        assert service.discover.library.selected_chat is not None
        assert service.discover.library.selected_chat.id == chat.id
    finally:
        app.presenter.release()
        pygame.quit()


def test_spec_panel_reorders_specs_via_ctrl_arrows_and_row_buttons(
    workspace_app: WorkspaceApp,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    service = workspace_app.service
    service.planning.library.specifications.clear()
    service.planning.library.selected_spec_id = None

    done_spec = service.create_spec("Done feature", name="Done Feature")
    service.set_spec_status(WorkStatus.COMPLETE, done_spec.id)
    first_open = service.create_spec("Lower priority spec", name="Lower Spec")
    second_open = service.create_spec("Higher priority spec", name="Higher Spec")

    service.select_panel("spec")
    service.select_spec(first_open.id)
    workspace_app.run_frame(0.016)

    assert [spec.id for spec in service.planning.library.active_specs] == [
        second_open.id,
        first_open.id,
        done_spec.id,
    ]

    _post_key(pygame.K_UP, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert [spec.id for spec in service.planning.library.open_specs] == [
        first_open.id,
        second_open.id,
    ]

    _post_key(pygame.K_DOWN, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert [spec.id for spec in service.planning.library.open_specs] == [
        second_open.id,
        first_open.id,
    ]

    _post_key(pygame.K_UP, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert [spec.id for spec in service.planning.library.open_specs] == [
        second_open.id,
        first_open.id,
    ]

    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    first_row = next(
        row for row in spec_widgets["spec_rows"] if row[0] == first_open.id
    )
    _post_click(first_row[2].center)
    workspace_app.run_frame(0.016)
    assert [spec.id for spec in service.planning.library.open_specs] == [
        first_open.id,
        second_open.id,
    ]

    spec_widgets = layout(workspace_app.screen.get_size(), service)["widgets"]["spec"]
    done_row = next(row for row in spec_widgets["spec_rows"] if row[0] == done_spec.id)
    _post_click(done_row[3].center)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == done_spec.id
    assert [spec.id for spec in service.planning.library.open_specs] == [
        first_open.id,
        second_open.id,
    ]


def test_alt_left_right_switches_panels_while_ctrl_left_right_does_not(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.select_panel("explore")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"

    _post_key(pygame.K_RIGHT, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"

    _post_key(pygame.K_RIGHT, mod=pygame.KMOD_ALT | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "explore"

    for expected in ("discover", "spec", "plan"):
        _post_key(pygame.K_RIGHT, mod=pygame.KMOD_ALT)
        workspace_app.run_frame(0.016)
        assert service.workspace.active_panel == expected

    for expected in ("spec", "discover", "explore"):
        _post_key(pygame.K_LEFT, mod=pygame.KMOD_ALT)
        workspace_app.run_frame(0.016)
        assert service.workspace.active_panel == expected


def test_plan_panel_alt_up_down_switches_selected_spec_and_ctrl_reorders_plans(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.planning.library.specifications.clear()
    service.planning.library.selected_spec_id = None

    spec_one = service.create_spec("First spec end state", name="Spec One")
    spec_one.complete_zero_state(["Fact 1"])
    service.add_criterion("Criterion 1", spec_one.id)
    service.create_plan("Plan One", "State 1", spec_id=spec_one.id)

    spec_two = service.create_spec("Second spec end state", name="Spec Two")
    spec_two.complete_zero_state(["Fact 2"])
    service.add_criterion("Criterion 2", spec_two.id)
    plan_a = service.create_plan("Plan Two A", "State 2A", spec_id=spec_two.id)
    plan_b = service.create_plan("Plan Two B", "State 2B", spec_id=spec_two.id)

    spec_draft = service.create_spec("Draft spec end state", name="Spec Draft")

    visible_order = [spec.id for spec in service.planning.library.visible_specs()]
    assert visible_order == [spec_draft.id, spec_two.id, spec_one.id]

    service.select_panel("plan")
    service.select_spec(spec_draft.id)
    service.workspace.plan_detail_scroll = 120
    workspace_app.run_frame(0.016)

    _post_key(pygame.K_DOWN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_two.id
    assert service.workspace.plan_detail_scroll == 0

    service.select_plan(plan_b.id)
    workspace_app.run_frame(0.016)
    _post_key(pygame.K_UP, mod=pygame.KMOD_CTRL)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_two.id
    assert [plan.id for plan in spec_two.active_plans] == [plan_b.id, plan_a.id]

    service.set_plan_focus_area("tasks")
    _post_key(pygame.K_DOWN, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_one.id

    _post_key(pygame.K_UP, mod=pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_two.id

    _post_key(pygame.K_DOWN, mod=pygame.KMOD_ALT | pygame.KMOD_SHIFT)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_two.id

    _post_key(pygame.K_DOWN, mod=pygame.KMOD_CTRL | pygame.KMOD_ALT)
    workspace_app.run_frame(0.016)
    assert service.planning.library.selected_spec_id == spec_two.id


def test_back_hotkey_jumps_to_previous_panel_and_item_and_yields_to_typing(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    spec_a = service.create_spec("Alpha Spec", "Alpha end state")
    spec_b = service.create_spec("Beta Spec", "Beta end state")
    chat = service.create_discover_chat("Design Chat")

    service.select_panel("spec")
    service.select_spec(spec_a.id)
    service.select_spec(spec_b.id)
    service.select_panel("discover")
    service.select_discover_chat(chat.id)
    workspace_app.run_frame(0.016)

    assert service.workspace.active_panel == "discover"
    assert service.discover.library.selected_chat is chat

    _post_key(pygame.K_b, unicode="b")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"
    assert service.planning.library.selected_spec_id == spec_b.id

    _post_key(pygame.K_b, unicode="b")
    workspace_app.run_frame(0.016)
    assert service.workspace.active_panel == "spec"
    assert service.planning.library.selected_spec_id == spec_a.id

    _post_key(pygame.K_c, unicode="c")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "spec_criterion"
    _post_key(pygame.K_b, unicode="b")
    workspace_app.run_frame(0.016)
    assert workspace_app.buffer == "b"
    assert service.workspace.active_panel == "spec"
    assert service.planning.library.selected_spec_id == spec_a.id


def test_plan_task_keyboard_navigation_auto_scrolls_into_view(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.settings.set("animations", False)
    spec = service.create_spec("Scrollable tasks spec", name="Task Scroll Spec")
    spec.complete_zero_state(["Verified fact"])
    service.add_criterion("Tasks scroll cleanly", spec.id)
    plan = service.create_plan("Scroll Plan", "Planned state", spec_id=spec.id)
    tasks = [
        service.create_task(f"Task {index}: verify keyboard auto-scroll behavior", plan.id)
        for index in range(18)
    ]

    service.select_panel("plan")
    service.select_plan(plan.id)
    service.select_task(tasks[0].id)
    service.set_plan_focus_area("tasks")
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service, painter=workspace_app.renderer.painter)
    plan_widgets = rects["widgets"]["plan"]
    assert plan_widgets["detail_total"] > plan_widgets["detail_capacity"]
    assert service.workspace.plan_detail_scroll == 0

    for step in range(1, len(tasks)):
        _post_key(pygame.K_DOWN)
        workspace_app.run_frame(0.016)
        assert plan.selected_task_id == tasks[step].id
        rects = layout(
            workspace_app.screen.get_size(), service, painter=workspace_app.renderer.painter
        )
        plan_widgets = rects["widgets"]["plan"]
        viewport = plan_widgets["detail_viewport"]
        rows_by_id = {task_id: row_rect for task_id, row_rect, _status in plan_widgets["task_rows"]}
        assert tasks[step].id in rows_by_id
        selected_rect = rows_by_id[tasks[step].id]
        assert selected_rect.top >= viewport.top
        assert selected_rect.bottom <= viewport.bottom

    assert service.workspace.plan_detail_scroll > 0

    _post_key(pygame.K_HOME)
    workspace_app.run_frame(0.016)
    assert service.workspace.plan_detail_scroll == 0

    _post_key(pygame.K_END)
    workspace_app.run_frame(0.016)
    assert service.workspace.plan_detail_scroll > 0

    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    assert plan.selected_task_id == tasks[0].id
    rects = layout(workspace_app.screen.get_size(), service, painter=workspace_app.renderer.painter)
    first_rect = dict(
        (task_id, row_rect) for task_id, row_rect, _status in rects["widgets"]["plan"]["task_rows"]
    )[tasks[0].id]
    assert first_rect.top >= rects["widgets"]["plan"]["detail_viewport"].top

    _post_key(pygame.K_UP)
    workspace_app.run_frame(0.016)
    assert plan.selected_task_id == tasks[-1].id
    assert service.workspace.plan_detail_scroll > 0

    saved_scroll = service.workspace.plan_detail_scroll
    service.workspace.plan_detail_scroll = 0
    workspace_app.run_frame(0.016)
    assert service.workspace.plan_detail_scroll == 0
    assert saved_scroll > 0

    _post_key(pygame.K_UP)
    workspace_app.run_frame(0.016)
    assert plan.selected_task_id == tasks[-2].id
    assert service.workspace.plan_detail_scroll > 0


def test_discover_chat_keyboard_scrolling_and_composer_page_keys(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.settings.set("animations", False)
    chat = service.create_discover_chat("Long Scrollable Chat")
    for index in range(18):
        chat.add_user_message(f"Question {index + 1}: explain module {index + 1} in detail.")
        chat.add_assistant_message(
            f"Answer {index + 1}:\n" + "\n".join(f"- Detail line {j}" for j in range(1, 5))
        )

    service.select_panel("discover")
    service.discover.set_focus_area("sidebar")
    workspace_app.run_frame(0.016)
    assert chat.follow_tail is True

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.discover.library.focus_area == "chat"

    _post_key(pygame.K_UP)
    workspace_app.run_frame(0.016)
    assert chat.follow_tail is False
    after_up = chat.scroll_offset

    _post_key(pygame.K_PAGEUP)
    workspace_app.run_frame(0.016)
    assert chat.scroll_offset < after_up

    _post_key(pygame.K_HOME)
    workspace_app.run_frame(0.016)
    assert chat.scroll_offset == 0.0

    _post_key(pygame.K_END)
    workspace_app.run_frame(0.016)
    assert chat.follow_tail is True

    _post_key(pygame.K_i, "i")
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "discover_input"

    _post_key(pygame.K_PAGEUP)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field == "discover_input"
    assert chat.follow_tail is False

    _post_key(pygame.K_ESCAPE)
    workspace_app.run_frame(0.016)
    assert workspace_app.active_field is None
    assert service.discover.library.focus_area == "sidebar"


def test_spec_unified_detail_keyboard_scrolling_and_context_at_bottom(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.settings.set("animations", False)
    chat = service.create_discover_chat("Context Source")
    spec = service.planning.create_spec(
        "\n".join(f"End state requirement line #{i}" for i in range(1, 14)),
        service.project.root,
        name="Unified Spec",
        mode="full",
        context="\n".join(f"Discovery context note #{i}" for i in range(1, 10)),
        source_chat_id=chat.id,
    )
    spec.complete_zero_state([f"Zero state fact #{i}" for i in range(1, 14)])
    for index in range(10):
        service.add_criterion(f"Criterion #{index + 1} verified automatically", spec.id)

    service.select_spec(spec.id)
    service.select_panel("spec")
    service.set_spec_focus_area("list")
    workspace_app.run_frame(0.016)

    rects = layout(workspace_app.screen.get_size(), service, painter=workspace_app.renderer.painter)
    spec_widgets = rects["widgets"]["spec"]
    assert spec_widgets["end_state_box"].bottom < spec_widgets["zero_state_box"].top
    assert spec_widgets["zero_state_box"].bottom < spec_widgets["criteria_box"].top
    assert spec_widgets["criteria_box"].bottom < spec_widgets["context_box"].top
    assert spec_widgets["detail_total"] > spec_widgets["detail_capacity"]

    _post_key(pygame.K_RIGHT)
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_focus_area == "detail"

    _post_key(pygame.K_DOWN)
    workspace_app.run_frame(0.016)
    after_down = service.workspace.spec_detail_scroll
    assert after_down > 0

    _post_key(pygame.K_PAGEDOWN)
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_detail_scroll > after_down

    _post_key(pygame.K_END)
    workspace_app.run_frame(0.016)
    at_bottom = service.workspace.spec_detail_scroll
    assert at_bottom > 0

    _post_key(pygame.K_HOME)
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_detail_scroll == 0

    _post_key(pygame.K_LEFT)
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_focus_area == "list"


def test_agent_console_follow_survives_close_reopen_and_downward_wheel(
    workspace_app: WorkspaceApp,
) -> None:
    service = workspace_app.service
    service.settings.set("animations", True)
    console = service.console.console
    for index in range(40):
        service.console.log(ConsoleEntryKind.SYSTEM, "Agent", f"Log entry #{index}")

    service.toggle_agent_console(open_state=True)
    workspace_app.run_frame(0.30)
    assert console.open is True
    assert console.height_fraction() == 1.0
    assert console.follow_tail is True

    # Start collapsing the console; wheel events over the shrinking body must not disable follow.
    service.toggle_agent_console(open_state=False)
    workspace_app.run_frame(0.05)
    assert console.open is False
    assert console.is_visible_expanded() is True
    assert workspace_app._last_layout is not None
    closing_body = workspace_app._last_layout["agent_console"]["body"]
    assert closing_body is not None and closing_body.height > 0

    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=closing_body.center))
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=3))
    workspace_app.run_frame(0.05)
    assert console.follow_tail is True

    # More logs arrive while closed; reopening and scrolling down must keep follow enabled at tail.
    workspace_app.run_frame(0.30)
    for index in range(40, 65):
        service.console.log(ConsoleEntryKind.SYSTEM, "Agent", f"Log entry #{index}")

    service.toggle_agent_console(open_state=True)
    workspace_app.run_frame(0.30)
    assert workspace_app._last_layout is not None
    open_widgets = workspace_app._last_layout["agent_console"]
    open_body = open_widgets["body"]
    assert open_body is not None
    visible_rows = max(1, open_widgets["visible_rows"])

    pygame.event.post(pygame.event.Event(pygame.MOUSEMOTION, pos=open_body.center))
    pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=-3))
    workspace_app.run_frame(0.016)
    assert console.follow_tail is True
    assert console.effective_scroll(visible_rows) == console.max_scroll(visible_rows)

    # Clicking Follow off must keep the viewport anchored at the tail.
    follow_rect = open_widgets["follow"]
    assert follow_rect is not None
    tail_before_pause = console.max_scroll(visible_rows)
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=follow_rect.center))
    workspace_app.run_frame(0.016)
    assert console.follow_tail is False
    assert console.effective_scroll(visible_rows) == tail_before_pause


def test_page_scroll_scales_to_sixty_percent_of_visible_viewport(
    workspace_app: WorkspaceApp, tmp_path: Path
) -> None:
    from dandy_ide.infrastructure.workspace_renderer.code_view import code_line_height
    from dandy_ide.presentation.input_routing import (
        PAGE_SCROLL_VIEWPORT_FRACTION,
        page_step_for_capacity,
    )

    service = workspace_app.service
    service.settings.set("animations", False)

    # 1. Explore viewer: PageDown jumps ~60% of visible lines and shrinks when Agent Console opens.
    long_file = Path(service.project.root) / "long_page_test.py"
    long_file.write_text("\n".join(f"line_{i} = {i}" for i in range(300)), encoding="utf-8")
    service.explorer_open_file(str(long_file))
    service.select_panel("explore")
    service.explorer.jump_to(0, animated=False)
    workspace_app.run_frame(0.016)
    assert workspace_app._last_layout is not None

    line_h = max(1, code_line_height(workspace_app.renderer.painter))
    closed_body = workspace_app._last_layout["widgets"]["explore"]["viewer_body"]
    expected_closed_step = page_step_for_capacity(closed_body.height // line_h, minimum=4)
    _post_key(pygame.K_PAGEDOWN)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.scroll_offset == pytest.approx(float(expected_closed_step), abs=0.5)

    service.explorer.jump_to(0, animated=False)
    service.toggle_agent_console(open_state=True)
    workspace_app.run_frame(0.016)
    open_body = workspace_app._last_layout["widgets"]["explore"]["viewer_body"]
    expected_open_step = page_step_for_capacity(open_body.height // line_h, minimum=4)
    assert expected_open_step < expected_closed_step
    _post_key(pygame.K_PAGEDOWN)
    workspace_app.run_frame(0.016)
    assert service.explorer.explorer.scroll_offset == pytest.approx(float(expected_open_step), abs=0.5)
    service.toggle_agent_console(open_state=False)

    # 2. Spec detail: PageDown jumps 60% of detail viewport capacity.
    spec = service.planning.create_spec(
        "\n".join(f"Requirement line #{i}" for i in range(1, 50)),
        service.project.root,
        name="Long Spec",
        mode="full",
    )
    spec.complete_zero_state([f"Fact #{i}" for i in range(1, 30)])
    service.select_spec(spec.id)
    service.select_panel("spec")
    service.set_spec_focus_area("detail")
    workspace_app.run_frame(0.016)
    spec_capacity = int(workspace_app._last_layout["widgets"]["spec"]["detail_capacity"])
    expected_spec_jump = round(spec_capacity * PAGE_SCROLL_VIEWPORT_FRACTION)
    _post_key(pygame.K_PAGEDOWN)
    workspace_app.run_frame(0.016)
    assert service.workspace.spec_detail_scroll == pytest.approx(expected_spec_jump, abs=2)


def test_discover_and_new_spec_image_upload_picker_drop_and_paste(tmp_path) -> None:
    import base64
    from dandy_ide.infrastructure.clipboard import MemoryClipboard
    from dandy_ide.infrastructure.file_picker import MemoryFilePicker
    from dandy_ide.infrastructure.image_attachment_store import DiskImageAttachmentStore

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    picked_img = tmp_path / "picked.png"
    picked_img.write_bytes(png_bytes)
    dropped_img = tmp_path / "dropped.png"
    dropped_img.write_bytes(png_bytes)

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
        attachment_store=DiskImageAttachmentStore(),
    )
    service.settings.animations = False
    picker = MemoryFilePicker(paths=(str(picked_img),))
    clipboard = MemoryClipboard(initial="", image_bytes=(png_bytes, ".png"))
    app = WorkspaceApp(
        fps=0, service=service, clipboard=clipboard, file_picker=picker
    )
    try:
        # 1. Discover: click attach button -> picker stages image -> DROPFILE stages second -> remove first.
        service.select_panel("discover")
        app.run_frame(0.016)
        discover_widgets = app._last_layout["widgets"]["discover"]
        _post_click(discover_widgets["attach_image"].center)
        app.run_frame(0.016)
        assert len(service.discover.library.pending_images) == 1

        pygame.event.post(pygame.event.Event(pygame.DROPFILE, file=str(dropped_img)))
        app.run_frame(0.016)
        assert len(service.discover.library.pending_images) == 2

        remove_buttons = app._last_layout["widgets"]["discover"]["remove_pending_image_buttons"]
        assert len(remove_buttons) == 2
        _post_click(remove_buttons[0][1].center)
        app.run_frame(0.016)
        assert len(service.discover.library.pending_images) == 1

        # 2. New Spec: click attach button -> Ctrl+V paste image -> submit creates Spec with both images.
        service.select_panel("spec")
        app.creating_spec = True
        app.active_field = "spec_end_state"
        app.buffer = "Implement visual polish"
        app._spec_draft_end_state = app.buffer
        app.run_frame(0.016)

        spec_widgets = app._last_layout["widgets"]["spec"]
        _post_click(spec_widgets["attach_spec_image"].center)
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_images) == 1

        _post_key(pygame.K_v, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_images) == 2

        _post_click(spec_widgets["submit_spec"].center)
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_images) == 0
        assert len(service.planning.library.specifications[0].image_paths) == 2

        # 3. Discover user bubble renders thumbnail preview card for real attached image and opens it on click.
        big_img = tmp_path / "preview.png"
        surf = pygame.Surface((160, 100), pygame.SRCALPHA)
        surf.fill((80, 140, 220, 255))
        pygame.image.save(surf, str(big_img))
        service.select_panel("discover")
        staged_preview = service.attach_discover_image(str(big_img))
        assert staged_preview is not None
        service.send_discover_message("Check this screenshot")
        app.run_frame(0.016)
        link_buttons = app._last_layout["widgets"]["discover"]["link_buttons"]
        preview_entry = next(
            (rect for link, rect in link_buttons if link.target == staged_preview), None
        )
        assert preview_entry is not None
        assert preview_entry.height > 60
        _post_click(preview_entry.center)
        app.run_frame(0.016)
        assert service.workspace.active_panel == "explore"
    finally:
        app.close()
        pygame.quit()


def test_large_paste_auto_attaches_and_single_line_fields_cap_pasted_text(tmp_path) -> None:
    from dandy_ide.infrastructure.clipboard import MemoryClipboard
    from dandy_ide.infrastructure.file_picker import MemoryFilePicker
    from dandy_ide.infrastructure.image_attachment_store import DiskImageAttachmentStore
    from dandy_ide.presentation.input_routing.text_entry import SINGLE_LINE_PASTE_MAX_CHARS

    huge_paste = "\n".join(f"traceback line {i}: value={i * 13}" for i in range(80))
    dropped_log = tmp_path / "server.log"
    dropped_log.write_text("INFO startup complete\nERROR timeout\n", encoding="utf-8")

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
        attachment_store=DiskImageAttachmentStore(),
    )
    service.settings.animations = False
    clipboard = MemoryClipboard(initial=huge_paste)
    picked_notes = tmp_path / "notes.md"
    picked_notes.write_text("# Notes\nCheck timeout retry behavior.\n", encoding="utf-8")
    picker = MemoryFilePicker(paths=(str(picked_notes),))
    app = WorkspaceApp(fps=0, service=service, clipboard=clipboard, file_picker=picker)
    try:
        # 0. Discover paperclip button opens file picker and stages non-image text files.
        service.select_panel("discover")
        app.run_frame(0.016)
        discover_widgets = app._last_layout["widgets"]["discover"]
        _post_click(discover_widgets["attach_image"].center)
        app.run_frame(0.016)
        assert len(service.discover.library.pending_files) == 1
        assert service.discover.library.pending_files[0].endswith("__notes.md")
        service.discover.library.clear_pending_files()

        # 0b. New Spec Attach Files button also opens file picker and stages non-image text files.
        service.select_panel("spec")
        app.creating_spec = True
        app.run_frame(0.016)
        spec_widgets = app._last_layout["widgets"]["spec"]
        _post_click(spec_widgets["attach_spec_image"].center)
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_files) == 1
        assert "__notes" in service.workspace.pending_spec_files[0]
        assert service.workspace.pending_spec_files[0].endswith(".md")
        service.workspace.clear_pending_spec_files()
        app.creating_spec = False

        # 1. Discover: Ctrl+V large paste auto-attaches file chip without bloating input buffer.
        service.select_panel("discover")
        app.active_field = "discover_input"
        app.buffer = ""
        app.cursor = 0
        app.run_frame(0.016)

        _post_key(pygame.K_v, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert app.buffer == ""
        assert len(service.discover.library.pending_files) == 1
        pasted_rel = service.discover.library.pending_files[0]
        assert pasted_rel.endswith("_80lines.txt")

        # Drop a text log file -> stages second file chip, then remove the second via its × button.
        pygame.event.post(pygame.event.Event(pygame.DROPFILE, file=str(dropped_log)))
        app.run_frame(0.016)
        assert len(service.discover.library.pending_files) == 2

        remove_file_btns = app._last_layout["widgets"]["discover"]["remove_pending_file_buttons"]
        assert len(remove_file_btns) == 2
        _post_click(remove_file_btns[1][1].center)
        app.run_frame(0.016)
        assert service.discover.library.pending_files == [pasted_rel]

        # Send with empty text (clicking Send) -> sends attached file and renders clickable file chip in bubble.
        discover_widgets = app._last_layout["widgets"]["discover"]
        _post_click(discover_widgets["send"].center)
        app.run_frame(0.016)
        assert service.discover.library.pending_files == []
        selected_chat = service.discover.library.selected_chat
        assert selected_chat is not None
        assert selected_chat.messages[-1].file_paths == (pasted_rel,)

        link_buttons = app._last_layout["widgets"]["discover"]["link_buttons"]
        file_chip = next((rect for link, rect in link_buttons if link.target == pasted_rel), None)
        assert file_chip is not None
        _post_click(file_chip.center)
        app.run_frame(0.016)
        assert service.workspace.active_panel == "explore"

        # 2. New Spec: Ctrl+V large paste auto-attaches to spec without bloating end-state box.
        service.select_panel("spec")
        app.creating_spec = True
        app.active_field = "spec_end_state"
        app.buffer = "Fix crash shown in pasted log"
        app.cursor = len(app.buffer)
        app._spec_draft_end_state = app.buffer
        app.run_frame(0.016)

        _post_key(pygame.K_v, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert app.buffer == "Fix crash shown in pasted log"
        assert len(service.workspace.pending_spec_files) == 1

        pygame.event.post(pygame.event.Event(pygame.DROPFILE, file=str(dropped_log)))
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_files) == 2

        spec_rm_btns = app._last_layout["widgets"]["spec"]["remove_spec_file_buttons"]
        assert len(spec_rm_btns) == 2
        _post_click(spec_rm_btns[1][1].center)
        app.run_frame(0.016)
        assert len(service.workspace.pending_spec_files) == 1

        spec_widgets = app._last_layout["widgets"]["spec"]
        _post_click(spec_widgets["submit_spec"].center)
        app.run_frame(0.016)
        assert service.workspace.pending_spec_files == []
        assert len(service.planning.library.specifications[0].file_paths) == 1

        # 3. Single-line utility field (discover_search): huge paste is cleanly capped.
        clipboard.set_text("z" * 10_000)
        service.select_panel("discover")
        app.active_field = "discover_search"
        app.buffer = ""
        app.cursor = 0
        app.run_frame(0.016)
        _post_key(pygame.K_v, mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert len(app.buffer) == SINGLE_LINE_PASTE_MAX_CHARS
    finally:
        app.close()
        pygame.quit()


def test_deviation_inspector_plan_fix_button_and_shift_p_hotkey(tmp_path) -> None:
    from dandy_ide.domain.agent import BotJobKind, BotResult, GeneratedPlanDraft

    class FixBotRunner(StubBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self._results: dict[str, BotResult] = {}
            self.counter = 0
            self.mode = "fix"

        def start_deviation_fix_plan(
            self,
            spec_end_state: str,
            plan_name: str,
            plan_planned_state: str,
            task_instructions: str,
            deviation_summary: str,
            project_root: str,
            *,
            task_output: str = "",
            zero_state: list[str] | None = None,
            decisions: list[tuple[str, str]] | None = None,
            spec_context: str = "",
            image_paths: tuple[str, ...] = (),
        ) -> str | None:
            self.counter += 1
            job_id = f"dev-fix-{self.counter}"
            if self.mode == "fix":
                self._results[job_id] = BotResult(
                    success=True,
                    kind=BotJobKind.DEVIATION_FIX_PLAN,
                    plans=(
                        GeneratedPlanDraft(
                            name=f"Fix Deviation {self.counter}",
                            planned_state="Deviation corrected cleanly",
                            tasks=("Correct implementation", "Verify with tests"),
                        ),
                    ),
                )
            else:
                self._results[job_id] = BotResult(
                    success=False,
                    kind=BotJobKind.DEVIATION_FIX_PLAN,
                    error="Nothing to fix for this deviation",
                )
            return job_id

        def poll(self, job_id: str) -> BotResult | None:
            return self._results.pop(job_id, None)

    bot = FixBotRunner()
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=bot,
    )
    service.settings.animations = False
    spec = service.create_spec("Clean audio envelopes", name="Audio Spec", mode="full")
    spec.complete_zero_state(["Audio synthesizer lives in infrastructure/sound.py."])
    service.add_criterion("Audio onset uses cosine-smoothed attack ramp", spec.id)
    plan = service.create_plan("Envelope Tuning", "Zero click pops", spec_id=spec.id)
    task = service.create_task("Adjust attack ramp", plan_id=plan.id)
    dev = service.record_deviation("Used linear ramp instead of cosine ramp", task_id=task.id)
    service.select_panel("plan")
    service.inspect_deviation(dev.id)

    app = WorkspaceApp(fps=0, service=service)
    try:
        app.run_frame(0.016)
        inspector = app._last_layout["deviation_inspector"]
        assert inspector is not None
        assert "plan_fix" in inspector

        # 1. Click Plan Fix button -> creates fix plan in the spec.
        _post_click(inspector["plan_fix"].center)
        app.run_frame(0.016)
        assert len(spec.plans) == 2
        assert spec.plans[-1].name == "Fix Deviation 1"

        # 2. Press Shift+P hotkey when bot reports nothing to fix -> error notice, no new plan.
        bot.mode = "nothing"
        _post_key(pygame.K_p, mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert len(spec.plans) == 2
        assert "Nothing to fix" in service.notice
    finally:
        app.close()
        pygame.quit()


def test_deviation_inspector_explain_button_and_e_hotkey(tmp_path) -> None:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )
    service.settings.animations = False
    spec = service.create_spec("Clean audio envelopes", name="Audio Spec", mode="full")
    spec.complete_zero_state(["Audio synthesizer lives in infrastructure/sound.py."])
    service.add_criterion("Audio onset uses cosine-smoothed attack ramp", spec.id)
    plan = service.create_plan("Envelope Tuning", "Zero click pops", spec_id=spec.id)
    task = service.create_task("Adjust attack ramp", plan_id=plan.id)
    first_deviation = service.record_deviation(
        "Used linear ramp instead of cosine ramp", task_id=task.id
    )
    second_deviation = service.record_deviation(
        "Clamped gain ceiling at 0.9 instead of 1.0", task_id=task.id
    )
    service.discover.library.add_pending_file(".dandy/attachments/user_note.txt")
    service.select_panel("plan")
    service.inspect_deviation(first_deviation.id)

    app = WorkspaceApp(fps=0, service=service)
    try:
        app.run_frame(0.016)
        inspector = app._last_layout["deviation_inspector"]
        assert inspector is not None
        assert "explain" in inspector

        _post_click(inspector["explain"].center)
        app.run_frame(0.016)
        assert service.workspace.inspected_deviation_id is None
        assert service.workspace.active_panel == "discover"
        first_chat = service.discover.library.selected_chat
        assert first_chat is not None
        assert len(first_chat.messages) >= 1
        assert first_deviation.summary in first_chat.messages[0].content
        assert service.discover.library.pending_files == [".dandy/attachments/user_note.txt"]

        service.select_panel("plan")
        service.inspect_deviation(second_deviation.id)
        app.run_frame(0.016)
        _post_key(pygame.K_e, unicode="e")
        app.run_frame(0.016)
        assert service.workspace.inspected_deviation_id is None
        assert service.workspace.active_panel == "discover"
        second_chat = service.discover.library.selected_chat
        assert second_chat is not None
        assert second_chat.id != first_chat.id
        assert second_deviation.summary in second_chat.messages[0].content
    finally:
        app.close()
        pygame.quit()


def test_drafts_and_attachments_preserved_across_panel_switches(tmp_path) -> None:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )
    service.settings.animations = False
    existing_spec = service.create_spec("Existing spec", name="Existing", mode="full")
    existing_spec.complete_zero_state(["Baseline ready"])
    service.add_criterion("Works cleanly", existing_spec.id)

    app = WorkspaceApp(fps=0, service=service)
    try:
        # 1. Discover draft text + pending attachment survive switching panels and Escape.
        service.select_panel("discover")
        service.create_discover_chat("Draft Chat")
        app.run_frame(0.016)
        discover_input = app._last_layout["widgets"]["discover"]["input"]
        _post_click(discover_input.center)
        app.run_frame(0.016)
        assert app.active_field == "discover_input"
        for ch in "Keep this draft":
            _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
        app.run_frame(0.016)
        service.discover.library.add_pending_file(".dandy/attachments/draft_log.txt")

        service.select_panel("explore")
        app.run_frame(0.016)
        assert app.active_field is None

        # 2. Spec creation draft + pending attachments survive switching to Discover/Plan and back.
        service.select_panel("spec")
        app.run_frame(0.016)
        _post_key(pygame.K_n, unicode="n")
        app.run_frame(0.016)
        assert app.creating_spec is True
        assert app.active_field == "spec_end_state"
        for ch in "Draft end state":
            _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
        _post_key(pygame.K_TAB)
        app.run_frame(0.016)
        assert app.active_field == "spec_new_name"
        for ch in "Draft Spec":
            _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
        service.workspace.add_pending_spec_image(".dandy/attachments/mock.png")
        service.workspace.add_pending_spec_file(".dandy/attachments/notes.txt")
        app.run_frame(0.016)

        # 3. Plan creation draft survives switching panels.
        service.select_panel("plan")
        app.run_frame(0.016)
        _post_key(pygame.K_n, unicode="n")
        app.run_frame(0.016)
        assert app.creating_plan is True
        assert app.active_field == "plan_new_name"
        for ch in "Draft Plan":
            _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
        _post_key(pygame.K_TAB)
        app.run_frame(0.016)
        assert app.active_field == "plan_new_state"
        for ch in "Draft state":
            _post_key(ord(ch.lower()) if ch.isalpha() else pygame.K_SPACE, unicode=ch)
        app.run_frame(0.016)

        # Switch back to Discover -> verify Discover draft & attachment intact, and clicking input restores it.
        service.select_panel("discover")
        app.run_frame(0.016)
        assert app._current_discover_draft() == "Keep this draft"
        assert service.discover.library.pending_files == [".dandy/attachments/draft_log.txt"]
        discover_input = app._last_layout["widgets"]["discover"]["input"]
        _post_click(discover_input.center)
        app.run_frame(0.016)
        assert app.active_field == "discover_input"
        assert app.buffer == "Keep this draft"
        # Pressing Escape blurs discover_input without discarding draft or Spec/Plan drafts.
        _post_key(pygame.K_ESCAPE)
        app.run_frame(0.016)
        assert app.active_field is None
        assert app._current_discover_draft() == "Keep this draft"

        # Switch back to Spec -> creating_spec, text drafts, and attachments are all intact.
        service.select_panel("spec")
        app.run_frame(0.016)
        assert app.creating_spec is True
        assert app._spec_draft_end_state == "Draft end state"
        assert app._spec_draft_name == "Draft Spec"
        assert service.workspace.pending_spec_images == [".dandy/attachments/mock.png"]
        assert service.workspace.pending_spec_files == [".dandy/attachments/notes.txt"]

        # Switch back to Plan -> creating_plan and both fields are intact.
        service.select_panel("plan")
        app.run_frame(0.016)
        assert app.creating_plan is True
        assert app._plan_draft_name == "Draft Plan"
        assert app._plan_draft_state == "Draft state"

        # Explicit Escape on Plan cancels only Plan creation, leaving Spec & Discover drafts intact.
        _post_key(pygame.K_ESCAPE)
        app.run_frame(0.016)
        assert app.creating_plan is False
        assert app.creating_spec is True
        assert app._spec_draft_end_state == "Draft end state"
        assert app._current_discover_draft() == "Keep this draft"
    finally:
        app.close()
        pygame.quit()






