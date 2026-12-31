from pathlib import Path

import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import (
    ActivityBeat,
    AgentResult,
    BotResult,
    GeneratedPlanDraft,
    GeneratedSpecDraft,
)
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import (
    DeviationUnacknowledgedUsageError,
    InvalidPlanUsageError,
    InvalidSpecificationUsageError,
)
from dandy_ide.domain.explorer import FileNode
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.domain.serialization import JsonObject
from dandy_ide.domain.workspace import SystemStats
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubCodeRepository,
    StubDocumentRepository,
    StubFileTreeRepository,
    StubStateRepository,
    StubUsageMonitor,
)


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=40.0, processor_percent=25.0)


class FakeTreeRepo(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(
            name=Path(path).name or "proj",
            path=path,
            is_dir=True,
            children=(
                FileNode(name="README.md", path=f"{path}/README.md", is_dir=False),
                FileNode(name="app.py", path=f"{path}/app.py", is_dir=False),
            ),
        )


class FakeDocRepo(StubDocumentRepository):
    def __init__(self) -> None:
        self.files: dict[str, str] = {}

    def load(self, path: str) -> str:
        return self.files.get(path, "print('hello')\n")

    def save(self, path: str, text: str) -> None:
        self.files[path] = text


class FakeAgentRunner(StubAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self.runs: dict[str, str] = {}
        self.prompts: list[str] = []
        self.session_keys: list[str | None] = []
        self.deviations_by_prompt: dict[str, tuple[str, ...]] = {}
        self.errors_by_prompt: dict[str, str] = {}
        self.stopped_by_prompt: dict[str, str] = {}
        self.stopped = False

    def start(
        self,
        prompt: str,
        working_directory: str = "",
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = "full",
    ) -> str:
        run_id = f"run-{len(self.session_keys) + 1}"
        self.runs[run_id] = prompt
        self.prompts.append(prompt)
        self.session_keys.append(session_key)
        return run_id

    def poll(self, run_id: str) -> AgentResult | None:
        prompt = self.runs.pop(run_id, None)
        if prompt is None:
            return None
        for needle, stop_text in self.stopped_by_prompt.items():
            if needle in prompt:
                return AgentResult(success=False, output=stop_text, stopped=True)
        for needle, error_text in self.errors_by_prompt.items():
            if needle in prompt:
                return AgentResult(success=False, output=error_text)
        devs = ()
        for needle, summary in self.deviations_by_prompt.items():
            if needle in prompt:
                devs = summary
                break
        return AgentResult(success=True, output="Done", deviations=devs)

    def drain_activity(self) -> list[ActivityBeat]:
        return [ActivityBeat(label="Tool", description="Edited file")]

    def stop(self) -> None:
        self.stopped = True


class FakeBotRunner(StubBotRunner):
    def __init__(self) -> None:
        super().__init__()
        self.jobs: dict[str, BotResult] = {}
        self.next_validation_result: BotResult | None = None
        self.next_discover_result: BotResult | None = None
        self.next_title_result: BotResult | None = None
        self.title_requests: list[tuple[str, str, str]] = []
        self.pending_activity: list[ActivityBeat] = []

    def start_discover_title(
        self,
        user_message: str,
        assistant_reply: str,
        current_title: str,
    ) -> str:
        self.title_requests.append((user_message, assistant_reply, current_title))
        jid = f"dt-{len(self.jobs) + 1}"
        if self.next_title_result is not None:
            self.jobs[jid] = self.next_title_result
            self.next_title_result = None
        else:
            self.jobs[jid] = BotResult(
                success=True,
                kind="discover_title",
                reply="Review project architecture and locate main entry point",
            )
        return jid

    def drain_activity(self, channel: str | None = None) -> list[ActivityBeat]:
        if channel not in (None, "discover"):
            return []
        beats = list(self.pending_activity)
        self.pending_activity.clear()
        return beats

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
        jid = f"d-{len(self.jobs) + 1}"
        if self.next_discover_result is not None:
            self.jobs[jid] = self.next_discover_result
            self.next_discover_result = None
        else:
            self.jobs[jid] = BotResult(
                success=True, kind="discover", reply=f"Discover answer to: {message}"
            )
        return jid

    def start_validate_criteria(
        self,
        end_state: str,
        criteria: list[str],
        completed_plan_summaries: list[str],
        project_root: str,
        *,
        completed_criteria: list[int] | None = None,
        baseline_checkpoint_sha: str = "",
    ) -> str:
        jid = f"vc-{len(self.jobs) + 1}"
        if self.next_validation_result is not None:
            self.jobs[jid] = self.next_validation_result
            self.next_validation_result = None
        else:
            self.jobs[jid] = BotResult(
                success=True,
                kind="validate_criteria",
                validated_criteria=tuple(range(len(criteria))),
            )
        return jid

    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        jid = f"z-{len(self.jobs) + 1}"
        self.jobs[jid] = BotResult(
            success=True, kind="zero_state", facts=("Python 3.13", "Tests present")
        )
        return jid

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
        jid = f"pt-{len(self.jobs) + 1}"
        self.jobs[jid] = BotResult(
            success=True,
            kind="plans_and_tasks",
            plans=(
                GeneratedPlanDraft("Plan Alpha", "Alpha state", ("Task A1", "Task A2")),
                GeneratedPlanDraft("Plan Beta", "Beta state", ("Task B1",)),
            ),
        )
        return jid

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
        jid = f"t-{len(self.jobs) + 1}"
        self.jobs[jid] = BotResult(
            success=True,
            kind="plan_tasks",
            tasks=("Generated step 1", "Generated step 2"),
        )
        return jid

    def poll(self, job_id: str) -> BotResult | None:
        return self.jobs.pop(job_id, None)


class InMemoryStateRepo(StubStateRepository):
    def __init__(self) -> None:
        self.data: JsonObject = {}

    def load(self) -> JsonObject:
        return dict(self.data)

    def save(self, state: JsonObject) -> None:
        self.data = dict(state)


class RecordingSoundPlayer:
    def __init__(self) -> None:
        self.events: list[FeedbackEvent] = []

    def play(self, event: FeedbackEvent) -> None:
        self.events.append(event)


def _make_ide(
    tmp_path: Path,
) -> tuple[IdeService, FakeAgentRunner, RecordingSoundPlayer, InMemoryStateRepo]:
    agent = FakeAgentRunner()
    bot = FakeBotRunner()
    sound = RecordingSoundPlayer()
    state = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=agent,
        bot_runner=bot,
        state_repository=state,
        sound_player=sound,
    )
    return ide, agent, sound, state


def test_full_spec_to_plan_to_task_and_deviation_workflow(tmp_path: Path) -> None:
    ide, agent, sound, _state = _make_ide(tmp_path)

    spec = ide.create_spec("Add smooth search and back-planning")
    assert spec.zero_state_working
    assert not spec.is_valid

    ide.add_criterion("Zero state gathers facts automatically")
    ide.tick(0.1)
    assert spec.zero_state_ready
    assert spec.is_valid
    assert spec.status == WorkStatus.REVIEWING
    assert spec.plans == []

    ide.generate_plans_and_tasks()
    ide.tick(0.1)
    assert len(spec.plans) == 2
    assert spec.plans[0].name == "Plan Alpha"
    assert len(spec.plans[0].tasks) == 2

    second_id = spec.plans[1].id
    assert ide.promote_plan(second_id) is True
    assert spec.plans[0].id == second_id
    assert FeedbackEvent.REORDER_UP in sound.events
    assert ide.demote_plan(second_id) is True
    assert spec.plans[1].id == second_id

    agent.deviations_by_prompt["Current Task Instructions:\nTask A1"] = (
        "Unexpected dependency version",
    )
    plan_alpha = spec.plans[0]
    started = ide.run_plan(plan_alpha.id)
    assert started == 2
    assert plan_alpha.tasks[0].status == WorkStatus.IN_PROGRESS

    ide.tick(0.1)
    assert plan_alpha.tasks[0].status == WorkStatus.COMPLETE
    assert len(plan_alpha.tasks[0].deviations) == 1
    assert plan_alpha.tasks[1].status == WorkStatus.IN_PROGRESS
    assert agent.session_keys == [f"spec-{spec.id}", f"spec-{spec.id}"]

    ide.tick(0.1)
    assert plan_alpha.tasks[1].status == WorkStatus.COMPLETE
    assert plan_alpha.status == WorkStatus.ATTENTION
    assert spec.status == WorkStatus.ATTENTION
    with pytest.raises(DeviationUnacknowledgedUsageError):
        ide.set_plan_status(WorkStatus.COMPLETE, plan_alpha.id)

    dev_id = plan_alpha.tasks[0].deviations[0].id
    ide.acknowledge_deviation(dev_id)
    assert plan_alpha.status == WorkStatus.COMPLETE
    # Acknowledging the last deviation auto-chains into the remaining incomplete plan.
    assert spec.status == WorkStatus.IN_PROGRESS
    assert spec.plans[1].status == WorkStatus.IN_PROGRESS
    ide.set_plan_status(WorkStatus.COMPLETE, plan_alpha.id)
    assert plan_alpha.status == WorkStatus.COMPLETE


def test_plan_error_surfaces_notice_and_stops_remaining_plan_tasks(
    tmp_path: Path,
) -> None:
    ide, agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Build reliable plan execution")
    ide.add_criterion("Errors stop cascading failures")
    ide.tick(0.1)
    ide.generate_plans_and_tasks()
    ide.tick(0.1)

    plan_alpha = spec.plans[0]
    agent.errors_by_prompt["Current Task Instructions:\nTask A1"] = (
        "HttpConnectorError: 503 service unavailable"
    )
    started = ide.run_plan(plan_alpha.id)
    assert started == 2

    ide.tick(0.1)
    assert plan_alpha.tasks[0].status == WorkStatus.ERRORED
    assert plan_alpha.status == WorkStatus.ERRORED
    assert "503 service unavailable" in ide.notice
    assert plan_alpha.tasks[1].status != WorkStatus.IN_PROGRESS
    assert len(agent.session_keys) == 1


def test_command_palette_search_and_execution(tmp_path: Path) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Build command palette")
    ide.add_criterion("Searches all objects")
    ide.tick(0.1)
    ide.generate_plans_and_tasks()
    ide.tick(0.1)
    ide.record_deviation("Minor naming change")

    ide.open_command_palette()
    categories = {item.category for item in ide.palette.palette.items}
    assert {
        PaletteCategory.FILE,
        PaletteCategory.SPEC,
        PaletteCategory.PLAN,
        PaletteCategory.TASK,
        PaletteCategory.DEVIATION,
        PaletteCategory.SETTING,
        PaletteCategory.COMMAND,
    }.issubset(categories)

    ide.palette_set_query("Plan Beta")
    chosen = ide.palette.selected_item()
    assert chosen is not None and chosen.category == PaletteCategory.PLAN
    ide.execute_palette_item(chosen)
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True
    assert ide.planning.library.selected_plan is not None
    assert ide.planning.library.selected_plan.name == "Plan Beta"


def test_agent_console_records_lifecycle_and_jumps_to_task(tmp_path: Path) -> None:
    ide, _agent, _sound, state_repo = _make_ide(tmp_path)
    spec = ide.create_spec("Stream live execution into Agent Console")
    ide.add_criterion("Every agent and bot step is visible")
    ide.tick(0.1)
    ide.generate_plans_and_tasks()
    ide.tick(0.1)

    plan = spec.plans[0]
    task = plan.tasks[0]
    ide.run_task(task.id)
    ide.tick(0.1)

    entries = ide.console.console.entries
    assert any(entry.source == "Zero State" for entry in entries)
    assert any(entry.source == "Planner" for entry in entries)
    assert any(entry.task_id == task.id for entry in entries)
    assert ide.console.console.unread_count > 0

    assert ide.toggle_agent_console() is True
    assert ide.console.console.unread_count == 0
    assert ide.snapshot()["agent_console"]["open"] is True

    ide.select_panel("explore")
    task_entry = next(entry for entry in entries if entry.task_id == task.id)
    assert ide.jump_to_console_entry(task_entry) is True
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True
    assert ide.planning.library.selected_task is task

    ide.set_agent_console_height(300)
    saved = state_repo.load()["projects"][ide.project.root]
    assert saved["console_height"] == 300


def test_deviation_inspector_navigation_scroll_and_auto_advance(
    tmp_path: Path,
) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Review long deviations smoothly")
    ide.add_criterion("Every deviation is readable before ack")
    ide.tick(0.1)
    plan = ide.create_plan("Deviation Plan", "All deviations inspected")
    task_one = ide.create_task("First task", plan_id=plan.id)
    task_two = ide.create_task("Second task", plan_id=plan.id)

    dev_one = ide.record_deviation("First long deviation details", task_id=task_one.id)
    dev_two = ide.record_deviation("Second deviation on task two", task_id=task_two.id)

    ide.select_task(task_one.id)
    opened = ide.inspect_deviation()
    assert opened is not None
    assert opened.id == dev_one.id
    assert ide.workspace.inspected_deviation_id == dev_one.id
    assert ide.snapshot()["workspace"]["inspected_deviation_id"] == dev_one.id

    ctx = ide.inspected_deviation_context()
    assert ctx is not None
    assert ctx[3].id == dev_one.id
    assert ctx[4] == 0
    assert ctx[5] == 2

    ide.scroll_deviation_inspector(6)
    assert ide.workspace.deviation_inspector_scroll == 6
    ide.scroll_deviation_inspector(-10)
    assert ide.workspace.deviation_inspector_scroll == 0

    stepped = ide.step_inspected_deviation(1)
    assert stepped is not None
    assert stepped.id == dev_two.id
    assert ide.planning.library.selected_task is not None
    assert ide.planning.library.selected_task.id == task_two.id

    ide.step_inspected_deviation(-1)
    assert ide.workspace.inspected_deviation_id == dev_one.id

    ide.acknowledge_inspected_deviation(advance=True)
    assert dev_one.acknowledged is True
    # Holds 500ms on dev_one so the user sees the acknowledged feedback before advancing.
    assert ide.workspace.inspected_deviation_id == dev_one.id
    ide.tick(0.25)
    assert ide.workspace.inspected_deviation_id == dev_one.id
    ide.tick(0.25)
    assert ide.workspace.inspected_deviation_id == dev_two.id

    ide.acknowledge_inspected_deviation(advance=True)
    assert dev_two.acknowledged is True
    assert ide.workspace.inspected_deviation_id == dev_two.id

    ide.close_deviation_inspector()
    assert ide.workspace.inspected_deviation_id is None


def test_recent_files_persist_prune_deleted_and_open_from_compact_list(
    tmp_path: Path,
) -> None:
    root = str(tmp_path)
    alpha = f"{root}/alpha.py"
    beta = f"{root}/beta.py"
    gamma = f"{root}/gamma.py"
    visible_files = [alpha, beta, gamma]

    class DynamicTreeRepo(StubFileTreeRepository):
        def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
            return FileNode(
                name=Path(path).name or "proj",
                path=path,
                is_dir=True,
                children=tuple(
                    FileNode(name=Path(file_path).name, path=file_path, is_dir=False)
                    for file_path in visible_files
                ),
            )

    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DynamicTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
        sound_player=RecordingSoundPlayer(),
    )
    assert ide.explorer_open_file(alpha) is True
    assert ide.explorer_open_file(beta) is True
    assert ide.explorer_open_file(gamma) is True

    saved_recent = state_repo.load()["projects"][ide.project.root]["recent_files"]
    assert saved_recent[:3] == [gamma, beta, alpha]

    ide.select_panel("spec")
    ide.explorer_set_mode("changes")
    assert ide.explorer_open_recent_file(alpha) is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.is_changes_mode is False
    assert ide.explorer.explorer.selected_file == alpha
    assert ide.explorer.explorer.focus_area == "viewer"
    assert ide.explorer.explorer.recent_files[0] == alpha

    visible_files.remove(beta)
    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DynamicTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
        sound_player=RecordingSoundPlayer(),
    )
    assert beta not in reloaded.explorer.explorer.recent_files
    assert reloaded.explorer.explorer.recent_files == (alpha, gamma)
    assert reloaded.explorer.explorer.selected_file == alpha


def test_cycle_status_methods_advance_spec_plan_and_task(tmp_path: Path) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Cycle status regression")
    ide.add_criterion("Status cycles without error")
    ide.tick(0.1)
    plan = ide.create_plan("Status Plan", "Ready")
    task = ide.create_task("Status Task", plan_id=plan.id)

    assert spec.status == WorkStatus.REVIEWING
    assert ide.cycle_spec_status() is spec
    assert spec.status == WorkStatus.APPROVED
    assert ide.cycle_plan_status() is plan
    assert plan.status == WorkStatus.REVIEWING
    assert ide.cycle_task_status() is task
    assert task.status == WorkStatus.REVIEWING


def test_archive_workflow_preserves_state_guards_running_and_reveals_from_palette(
    tmp_path: Path,
) -> None:
    ide, _agent, _sound, state_repo = _make_ide(tmp_path)
    spec_one = ide.create_spec("Primary Spec")
    ide.add_criterion("Primary ready", spec_one.id)
    ide.tick(0.1)
    spec_one.plans.clear()
    plan_one = ide.create_plan("Active Plan", "Active state", spec_id=spec_one.id)
    plan_two = ide.create_plan("Backup Plan", "Backup state", spec_id=spec_one.id)
    ide.select_plan(plan_one.id, spec_id=spec_one.id)
    task_one = ide.create_task("Run me", plan_id=plan_one.id)
    task_two = ide.create_task("Archive me", plan_id=plan_one.id)
    ide.set_task_status(WorkStatus.APPROVED, task_two.id)
    deviation = ide.record_deviation("Preserved note", task_id=task_two.id)

    ide.set_task_archived(True, task_two.id)
    assert task_two.archived is True
    assert task_two.status == WorkStatus.APPROVED
    assert task_two.deviations[0].id == deviation.id
    assert plan_one.selected_task_id == task_one.id
    assert ide.step_task(1) is task_one

    with pytest.raises(InvalidPlanUsageError):
        ide.run_task(task_two.id)

    started = ide.run_plan(plan_one.id)
    assert started == 1
    assert task_one.status == WorkStatus.IN_PROGRESS
    assert task_two.status == WorkStatus.APPROVED

    with pytest.raises(InvalidPlanUsageError):
        ide.set_task_archived(True, task_one.id)
    with pytest.raises(InvalidPlanUsageError):
        ide.set_plan_archived(True, plan_one.id)
    with pytest.raises(InvalidSpecificationUsageError):
        ide.set_spec_archived(True, spec_one.id)

    ide.tick(0.1)
    assert task_one.status == WorkStatus.COMPLETE

    from dandy_ide.domain.exceptions import UnknownPanelUsageError

    with pytest.raises(UnknownPanelUsageError):
        ide.set_show_archived("plan", True)

    ide.set_plan_status(WorkStatus.REVIEWING, plan_two.id)
    ide.set_plan_archived(True, plan_two.id)
    assert plan_two.archived is True
    assert plan_two.status == WorkStatus.REVIEWING

    ide.open_command_palette()
    ide.palette_set_query("Backup Plan")
    chosen = ide.palette.selected_item()
    assert chosen is not None and chosen.category == PaletteCategory.PLAN
    assert "Archived" in chosen.subtitle
    ide.execute_palette_item(chosen)
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True
    assert ide.planning.library.selected_plan is plan_two

    ide.set_plan_archived(False, plan_two.id)
    assert plan_two.archived is False
    assert plan_two.status == WorkStatus.REVIEWING

    saved = state_repo.load()["projects"][ide.project.root]
    saved_tasks = saved["specifications"][0]["plans"][0]["tasks"]
    saved_archived_task = next(
        item for item in saved_tasks if item["id"] == task_two.id
    )
    assert saved_archived_task["archived"] is True
    assert saved_archived_task["status"] == "approved"


def test_startup_reconciles_hidden_archived_spec_plans_and_tasks(
    tmp_path: Path,
) -> None:
    ide, _agent, _sound, state_repo = _make_ide(tmp_path)
    spec = ide.create_spec("Archive everything before restarting")
    ide.add_criterion("Hidden archived specs do not leak plans or tasks on restart")
    ide.tick(0.1)
    plan = ide.create_plan("Child Plan", "Unarchived child plan")
    ide.create_task("Unarchived child task", plan.id)

    ide.set_show_archived("spec", True)
    ide.set_spec_archived(True, spec.id)
    ide.select_spec(spec.id)
    assert ide.planning.library.selected_spec_id == spec.id

    restarted = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert restarted.workspace.show_archived_specs is False
    assert restarted.planning.library.selected_spec is None
    assert restarted.planning.library.selected_plan is None
    assert restarted.planning.library.selected_task is None

    restarted.set_show_archived("spec", True)
    assert restarted.planning.library.selected_spec is not None
    assert restarted.planning.library.selected_spec.id == spec.id
    assert restarted.planning.library.selected_plan is not None
    assert restarted.planning.library.selected_task is not None

    restarted.set_show_archived("spec", False)
    assert restarted.planning.library.selected_spec is None
    assert restarted.planning.library.selected_plan is None
    assert restarted.planning.library.selected_task is None


def test_plan_approval_five_second_auto_start_and_live_steering(
    tmp_path: Path,
) -> None:
    ide, agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Auto-run approved plan after 5s countdown")
    ide.add_criterion("Tasks execute automatically after approval")
    ide.tick(0.1)
    plan = ide.create_plan("Auto Plan", "Runs on approval", spec.id)
    task = ide.create_task("Execute step one", plan.id)

    ide.set_plan_status(WorkStatus.APPROVED, plan.id)
    assert plan.approval_countdown == 5.0
    assert task.status == WorkStatus.PLANNING

    ide.steer_plan("Prefer pure Python helpers", plan.id)
    ide.tick(3.0)
    assert plan.approval_countdown == 2.0
    assert task.status == WorkStatus.PLANNING

    ide.tick(2.1)
    assert plan.approval_countdown == 0.0
    assert task.status == WorkStatus.COMPLETE
    assert plan.status == WorkStatus.COMPLETE
    assert any("Prefer pure Python helpers" in prompt for prompt in agent.prompts)


def test_spec_auto_validates_criteria_and_creates_followup_plan_when_missing(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    agent = FakeAgentRunner()
    sound = RecordingSoundPlayer()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=agent,
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=sound,
    )
    spec = ide.create_spec("Ship feature with verified criteria")
    ide.add_criterion("API returns 200", spec.id)
    ide.add_criterion("Metrics exported", spec.id)
    ide.tick(0.1)
    spec.plans.clear()

    plan = ide.create_plan("Initial Plan", "Implement API", spec.id)
    ide.create_task("Build endpoint", plan.id)

    bot.next_validation_result = BotResult(
        success=True,
        kind="validate_criteria",
        validated_criteria=(0,),
        plans=(
            GeneratedPlanDraft(
                "Export Metrics",
                "Metrics endpoint wired",
                ("Add /metrics handler",),
            ),
        ),
    )

    ide.set_plan_status(WorkStatus.APPROVED, plan.id)
    ide.tick(5.1)
    assert plan.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is True

    # Follow-up plan created by criteria validation auto-runs immediately and triggers the next validation round.
    bot.next_validation_result = BotResult(
        success=True,
        kind="validate_criteria",
        validated_criteria=(0, 1),
    )
    ide.tick(0.1)
    assert spec.is_criterion_complete(0) is True
    assert len(spec.plans) == 2
    followup = spec.plans[1]
    assert followup.name == "Export Metrics"
    assert len(followup.tasks) == 1
    assert followup.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is True

    sound.events.clear()
    ide.tick(0.1)
    assert spec.validating_criteria is False
    assert spec.all_criteria_complete is True
    assert spec.status == WorkStatus.COMPLETE
    assert FeedbackEvent.SPEC_COMPLETE in sound.events


def test_quick_spec_auto_completion_emits_celebration_and_respects_per_sound_toggles(
    tmp_path: Path,
) -> None:
    ide, _agent, sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Fix typo in README", name="Fix Typo", mode="quick")
    plan = spec.plans[0]
    sound.events.clear()

    ide.run_plan(plan.id)
    ide.tick(0.1)
    assert plan.status == WorkStatus.COMPLETE
    assert spec.status == WorkStatus.COMPLETE
    assert FeedbackEvent.SPEC_COMPLETE in sound.events

    sound.events.clear()
    ide.settings.set("sounds.spec_complete", False)
    ide.emit(FeedbackEvent.SPEC_COMPLETE)
    ide.emit(FeedbackEvent.COMPLETE)
    assert sound.events == [FeedbackEvent.COMPLETE]

    ide.preview_sound(FeedbackEvent.SPEC_COMPLETE)
    assert sound.events == [FeedbackEvent.COMPLETE, FeedbackEvent.SPEC_COMPLETE]

    sound.events.clear()
    ide.settings.sound = False
    ide.emit(FeedbackEvent.COMPLETE)
    ide.emit(FeedbackEvent.CREATE)
    assert sound.events == []


def test_partial_criteria_validation_without_follow_up_plans_logs_notice_and_summary(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("Partial validation reporting")
    ide.add_criterion("First check", spec.id)
    ide.add_criterion("Second check", spec.id)
    ide.tick(0.1)
    spec.plans.clear()

    plan = ide.create_plan("Only Plan", "Implement first check", spec.id)
    bot.next_validation_result = BotResult(
        success=True,
        kind="validate_criteria",
        validated_criteria=(0,),
        plans=(),
        reply="First check passed; second check still requires manual review.",
    )
    ide.set_plan_status(WorkStatus.COMPLETE, plan.id)
    assert spec.validating_criteria is True

    ide.tick(0.1)
    assert spec.validating_criteria is False
    assert spec.is_criterion_complete(0) is True
    assert spec.is_criterion_complete(1) is False
    assert spec.status != WorkStatus.COMPLETE
    assert "1/2 verified" in ide.notice
    assert any(
        "second check still requires manual review" in entry.message
        for entry in ide.console.console.entries
    )


def test_concurrent_approved_plans_and_deviation_review_triggers_validation(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    agent = FakeAgentRunner()
    agent.deviations_by_prompt["Task two"] = ("Used fallback parser",)
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=agent,
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("Concurrent approved plans")
    ide.add_criterion("Both plans finish cleanly", spec.id)
    ide.tick(0.1)
    spec.plans.clear()

    p1 = ide.create_plan("Plan One", "First", spec.id)
    ide.create_task("Task one", p1.id)
    p2 = ide.create_plan("Plan Two", "Second", spec.id)
    t2 = ide.create_task("Task two", p2.id)

    ide.set_plan_status(WorkStatus.APPROVED, p1.id)
    ide.set_plan_status(WorkStatus.APPROVED, p2.id)

    ide.tick(5.1)
    assert p1.status == WorkStatus.COMPLETE
    ide.tick(0.1)
    assert t2.status == WorkStatus.COMPLETE
    assert p2.status == WorkStatus.ATTENTION
    assert spec.status == WorkStatus.ATTENTION
    assert len(t2.unacknowledged_deviations) == 1

    ide.acknowledge_deviation(t2.unacknowledged_deviations[0].id)
    assert p2.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is True
    assert spec.status == WorkStatus.IN_PROGRESS
    ide.tick(0.1)
    assert spec.all_criteria_complete is True
    assert spec.status == WorkStatus.COMPLETE


def test_discover_chat_read_only_links_and_spec_plan_creation(
    tmp_path: Path,
) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    chat = ide.create_discover_chat("Architecture Review")
    ide.send_discover_message("Where is the entry point?", chat_id=chat.id)
    assert chat.running is True

    ide.tick(0.1)
    assert chat.running is False
    assert chat.has_new_output is True

    ide.select_panel("discover")
    assert chat.has_new_output is False

    created_spec = ide.create_spec_from_discover(chat.id)
    assert created_spec is not None
    assert ide.workspace.active_panel == "spec"
    ide.add_criterion("Ship cleanly", created_spec.id)
    ide.tick(0.1)

    created_plan = ide.create_plan_from_discover(chat.id, created_spec.id)
    assert created_plan is not None
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True

    from dandy_ide.domain.discover import IdeLink

    assert ide.open_ide_link(IdeLink(label="Changes", kind="changes")) is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.is_changes_mode is True


def test_discover_agent_creates_spec_and_plan_when_instructed(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    chat = ide.create_discover_chat("Auth Refactor")
    bot.next_discover_result = BotResult(
        success=True,
        kind="discover",
        reply="I drafted the Auth Spec and initial Plan for your review.",
        specs=(
            GeneratedSpecDraft(
                end_state="Rotate refresh tokens automatically",
                criteria=("Expired tokens are rejected", "Tests cover rotation"),
            ),
        ),
        plans=(
            GeneratedPlanDraft(
                name="Token Rotation",
                planned_state="Refresh endpoint rotates tokens",
                tasks=("Add rotation helper", "Add unit tests"),
            ),
        ),
    )

    ide.send_discover_message(
        "Make a spec and a plan for automatic refresh token rotation", chat_id=chat.id
    )
    ide.tick(0.1)

    assert len(ide.planning.library.specifications) == 1
    spec = ide.planning.library.specifications[0]
    assert spec.end_state == "Rotate refresh tokens automatically"
    assert len(spec.criteria) == 2
    assert len(spec.plans) == 1
    plan = spec.plans[0]
    assert plan.name == "Token Rotation"
    assert plan.status == WorkStatus.PLANNING
    assert len(plan.tasks) == 2

    assistant_message = chat.messages[-1]
    assert assistant_message.role == "assistant"
    link_kinds = {(link.kind, link.target) for link in assistant_message.links}
    assert ("spec", spec.id) in link_kinds
    assert ("plan", plan.id) in link_kinds


def test_discover_in_chat_links_open_every_ide_destination(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.discover import IdeLink, parse_ide_links

    doc_repo = FakeDocRepo()
    app_py_path = str((tmp_path / "app.py").resolve())
    doc_repo.files[app_py_path] = "\n".join(f"line_{i} = {i}" for i in range(1, 61))
    bot = FakeBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=doc_repo,
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("End state for link test")
    ide.add_criterion("Links work everywhere", spec.id)
    ide.tick(0.1)
    plan = ide.create_plan("Link Plan", "Planned state", spec.id)
    task = ide.create_task("Implement link jumps", plan.id)
    deviation = ide.record_deviation("Used absolute path normalization", task.id)

    archived_chat = ide.create_discover_chat("Archived Reference")
    archived_chat.archived = True
    active_chat = ide.create_discover_chat("Main Investigation")

    reply = (
        f"Inspect [app.py](ide://file/app.py#L42), "
        f"check [Changes](ide://changes), "
        f"revisit [Old Chat](ide://chat/{archived_chat.id}), "
        f"open [Spec](ide://spec/{spec.id}), "
        f"review [Plan](ide://plan/{plan.id}), "
        f"jump to [Task](ide://task/{task.id}), "
        f"read [Deviation](ide://deviation/{deviation.id}), "
        f"or view [Theme](ide://setting/appearance.theme)."
    )
    parsed = parse_ide_links(reply)
    assert len(parsed) == 8

    bot.pending_activity.append(
        ActivityBeat(label="Reading", description="app.py", kind="tool")
    )
    bot.next_discover_result = BotResult(
        success=True, kind="discover", reply=reply
    )
    ide.send_discover_message("Where is everything?", chat_id=active_chat.id)
    ide.tick(0.1)

    assert any(
        entry.message == "Reading: app.py" or "app.py" in entry.message
        for entry in ide.console.console.entries
    )
    assert len(active_chat.messages[-1].links) == 8
    by_kind = {link.kind: link for link in active_chat.messages[-1].links}

    assert ide.open_ide_link(by_kind["file"]) is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.selected_file == app_py_path
    assert ide.explorer.explorer.focus_area == "viewer"
    assert ide.explorer.explorer.target_scroll_offset == 41.0

    assert ide.open_ide_link(IdeLink(label="Escape", kind="file", target="../../etc/passwd")) is False

    assert ide.open_ide_link(by_kind["changes"]) is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.is_changes_mode is True

    assert ide.open_ide_link(by_kind["chat"]) is True
    assert ide.workspace.active_panel == "discover"
    assert ide.discover.library.selected_chat_id == archived_chat.id
    assert ide.workspace.show_archived_chats is True

    assert ide.open_ide_link(by_kind["spec"]) is True
    assert ide.workspace.active_panel == "spec"
    assert ide.planning.library.selected_spec is spec

    assert ide.open_ide_link(by_kind["plan"]) is True
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True
    assert ide.planning.library.selected_plan is plan

    assert ide.open_ide_link(by_kind["task"]) is True
    assert ide.workspace.active_panel == "spec"
    assert ide.workspace.spec_plans_expanded is True
    assert ide.planning.library.selected_task is task

    assert ide.open_ide_link(by_kind["deviation"]) is True
    assert ide.workspace.inspected_deviation_id == deviation.id
    ide.close_deviation_inspector()

    previous_theme = ide.settings.theme_mode
    assert ide.open_ide_link(by_kind["setting"]) is True
    assert ide.settings.open is True
    assert ide.settings.is_open("appearance") is True
    assert ide.settings.theme_mode == previous_theme


def test_discover_chat_title_updates_automatically_from_latest_turn(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    state = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=state,
        sound_player=RecordingSoundPlayer(),
    )
    chat = ide.create_discover_chat()

    bot.next_discover_result = BotResult(
        success=True,
        kind="discover",
        reply="The GPU presenter uploads a 32-bit surface directly to moderngl.",
    )
    bot.next_title_result = BotResult(
        success=True,
        kind="discover_title",
        reply="Inspect OpenGL zero copy surface upload pipeline",
    )
    ide.send_discover_message("How does GPU presentation work?", chat_id=chat.id)
    ide.tick(0.1)
    assert len(bot.title_requests) == 1
    assert bot.title_requests[0][0] == "How does GPU presentation work?"
    assert "32-bit surface" in bot.title_requests[0][1]
    assert chat.title == "Inspect OpenGL zero copy surface upload pipeline"

    bot.next_discover_result = BotResult(
        success=True,
        kind="discover",
        reply="Criteria validation runs automatically once all plans complete.",
    )
    bot.next_title_result = BotResult(
        success=True,
        kind="discover_title",
        reply="Explain automatic spec completion criteria validation workflow",
    )
    ide.send_discover_message("How does spec criteria validation trigger?", chat_id=chat.id)
    ide.tick(0.1)
    assert len(bot.title_requests) == 2
    assert bot.title_requests[1][2] == "Inspect OpenGL zero copy surface upload pipeline"
    assert chat.title == "Explain automatic spec completion criteria validation workflow"
    assert state.data["projects"][str(tmp_path)]["discover"]["chats"][0]["title"] == (
        "Explain automatic spec completion criteria validation workflow"
    )


def test_git_changes_refresh_on_enter_mode_switch_and_four_second_interval(
    tmp_path: Path,
) -> None:
    class FakeCodeRepo(StubCodeRepository):
        def __init__(self) -> None:
            self.porcelain = " M main.py\n"
            self.porcelain_calls = 0

        def current_branch(self) -> str | None:
            return "main"

        def status(self) -> str:
            return ""

        def porcelain_status(self) -> str | None:
            self.porcelain_calls += 1
            return self.porcelain

        def diff(self, path: str | None = None, staged: bool = False) -> str:
            return "@@ -1,1 +1,1 @@\n-old\n+new\n"

        def diff_head(self, path: str) -> str:
            return "@@ -1,1 +1,1 @@\n-old\n+new\n"

        def read(self, path: str) -> str:
            return "new\n"

    code_repo = FakeCodeRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=code_repo,
    )
    initial_calls = code_repo.porcelain_calls

    ide.tick(4.5)
    assert code_repo.porcelain_calls == initial_calls

    code_repo.porcelain = " M main.py\n?? notes.txt\n"
    ide.explorer_set_mode("changes")
    assert code_repo.porcelain_calls == initial_calls + 1
    assert len(ide.explorer.explorer.git_changes.items) == 2

    assert ide.next_idle_wake_seconds() <= 4.0
    ide.tick(3.5)
    assert code_repo.porcelain_calls == initial_calls + 1
    code_repo.porcelain = " M main.py\n?? notes.txt\n?? extra.py\n"
    ide.tick(0.5)
    assert code_repo.porcelain_calls == initial_calls + 2
    assert len(ide.explorer.explorer.git_changes.items) == 3

    ide.select_panel("spec")
    after_spec_switch = code_repo.porcelain_calls
    assert ide.next_idle_wake_seconds() <= 4.0
    code_repo.porcelain = " M main.py\n?? notes.txt\n?? extra.py\n?? compact.py\n"
    ide.tick(4.0)
    assert code_repo.porcelain_calls == after_spec_switch + 1
    assert len(ide.explorer.explorer.git_changes.items) == 4

    code_repo.porcelain = " M main.py\n"
    ide.select_panel("explore")
    assert code_repo.porcelain_calls == after_spec_switch + 2
    assert len(ide.explorer.explorer.git_changes.items) == 1

    ide.select_panel("discover")
    after_discover_switch = code_repo.porcelain_calls
    code_repo.porcelain = " M main.py\n?? added.py\n"
    assert ide.explorer_open_recent_change("untracked:added.py") is True
    assert ide.workspace.active_panel == "explore"
    assert ide.explorer.explorer.is_changes_mode is True
    assert ide.explorer.explorer.git_changes.selected_key == "untracked:added.py"
    assert ide.explorer.explorer.focus_area == "viewer"
    assert code_repo.porcelain_calls == after_discover_switch + 1

    ide.explorer_set_mode("files")
    calls_in_files = code_repo.porcelain_calls
    ide.tick(5.0)
    assert code_repo.porcelain_calls == calls_in_files


def test_compact_recent_changes_orders_files_by_disk_mtime_descending(
    tmp_path: Path,
) -> None:
    import os

    alpha = tmp_path / "alpha.py"
    middle = tmp_path / "middle.py"
    zebra = tmp_path / "zebra.py"
    alpha.write_text("a = 1\n", encoding="utf-8")
    middle.write_text("m = 2\n", encoding="utf-8")
    zebra.write_text("z = 3\n", encoding="utf-8")
    os.utime(alpha, (1_700_000_100, 1_700_000_100))
    os.utime(middle, (1_700_000_250, 1_700_000_250))
    os.utime(zebra, (1_700_000_500, 1_700_000_500))

    class FakeCodeRepo(StubCodeRepository):
        def current_branch(self) -> str | None:
            return "main"

        def status(self) -> str:
            return ""

        def porcelain_status(self) -> str | None:
            return " M alpha.py\n D removed.py\n M middle.py\n?? zebra.py\n"

        def diff(self, path: str | None = None, staged: bool = False) -> str:
            return ""

        def diff_head(self, path: str) -> str:
            return ""

        def read(self, path: str) -> str:
            return ""

    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=FakeCodeRepo(),
    )
    ide.explorer_set_mode("changes")
    assert [item.path for item in ide.explorer.explorer.git_changes.recent_items()] == [
        "zebra.py",
        "middle.py",
        "alpha.py",
        "removed.py",
    ]


def test_git_changes_refresh_preserves_scroll_in_diff_and_file_views(
    tmp_path: Path,
) -> None:
    long_diff = "@@ -1,30 +1,30 @@\n" + "\n".join(
        f"+line {index} with some wider content to scroll horizontally"
        for index in range(1, 31)
    )
    long_file = "\n".join(
        f"value_{index} = 'long line content for horizontal scrolling'"
        for index in range(1, 41)
    )

    class FakeCodeRepo(StubCodeRepository):
        def current_branch(self) -> str | None:
            return "main"

        def status(self) -> str:
            return ""

        def porcelain_status(self) -> str | None:
            return " M main.py\n M other.py\n"

        def diff(self, path: str | None = None, staged: bool = False) -> str:
            return long_diff

        def diff_head(self, path: str) -> str:
            return long_diff

        def read(self, path: str) -> str:
            return long_file

    class LongDocRepo(StubDocumentRepository):
        def load(self, path: str) -> str:
            return long_file

        def save(self, path: str, text: str) -> None:
            return None

    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=LongDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=FakeCodeRepo(),
    )
    ide.explorer_set_mode("changes")
    ide.explorer.scroll_content(12.0, animated=False)
    ide.explorer.scroll_horizontal(8.0, animated=False)
    assert ide.explorer.explorer.git_changes.diff_scroll_offset == 12.0
    assert ide.explorer.explorer.git_changes.diff_horizontal_scroll_offset == 8.0

    ide.tick(4.0)
    assert ide.explorer.explorer.git_changes.diff_scroll_offset == 12.0
    assert ide.explorer.explorer.git_changes.diff_horizontal_scroll_offset == 8.0

    ide.select_panel("spec")
    ide.select_panel("explore")
    assert ide.explorer.explorer.git_changes.diff_scroll_offset == 12.0
    assert ide.explorer.explorer.git_changes.diff_horizontal_scroll_offset == 8.0

    ide.explorer_toggle_change_view()
    ide.explorer.scroll_content(15.0, animated=False)
    ide.explorer.scroll_horizontal(6.0, animated=False)
    assert ide.explorer.explorer.scroll_offset == 15.0
    assert ide.explorer.explorer.horizontal_scroll_offset == 6.0

    ide.tick(4.0)
    assert ide.explorer.explorer.scroll_offset == 15.0
    assert ide.explorer.explorer.horizontal_scroll_offset == 6.0

    ide.explorer_select_change("unstaged:other.py")
    assert ide.explorer.explorer.scroll_offset == 0.0


def test_spec_edit_end_state_regenerate_zero_state_and_remake_before_plans(
    tmp_path: Path,
) -> None:
    class QueuedZeroStateBot(FakeBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.zero_state_prompts: list[str] = []
            self.zero_state_queue: list[BotResult | None] = []
            self.deferred_jobs: set[str] = set()
            self._counter = 0

        def start_zero_state(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            self._counter += 1
            self.zero_state_prompts.append(end_state)
            jid = f"z-seq-{self._counter}"
            if self.zero_state_queue:
                result = self.zero_state_queue.pop(0)
                if result is None:
                    self.deferred_jobs.add(jid)
                else:
                    self.jobs[jid] = result
            else:
                self.jobs[jid] = BotResult(
                    success=True,
                    kind="zero_state",
                    facts=(f"Fact for {end_state}",),
                    spec_name="Generated Name",
                )
            return jid

        def poll(self, job_id: str) -> BotResult | None:
            if job_id in self.deferred_jobs:
                return None
            return super().poll(job_id)

    bot = QueuedZeroStateBot()
    bot.zero_state_queue = [
        None,
        BotResult(
            success=True,
            kind="zero_state",
            facts=("Updated architecture fact", "Pygame renderer ready"),
            spec_name="Inline Spec Editing",
        ),
        BotResult(
            success=True,
            kind="zero_state",
            facts=("Freshly regenerated zero state",),
            spec_name="Refreshed Spec Title",
        ),
    ]
    state = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=state,
        sound_player=RecordingSoundPlayer(),
    )

    spec = ide.create_spec("Build inline spec")
    assert spec.zero_state_working is True
    assert len(ide.planning._zero_state_jobs) == 1
    first_job_id = next(iter(ide.planning._zero_state_jobs))

    ide.update_spec(
        end_state="Build inline spec editing before plans exist", spec_id=spec.id
    )
    assert first_job_id not in ide.planning._zero_state_jobs
    assert len(ide.planning._zero_state_jobs) == 1
    assert spec.zero_state_working is True

    bot.deferred_jobs.discard(first_job_id)
    bot.jobs[first_job_id] = BotResult(
        success=True,
        kind="zero_state",
        facts=("Stale partial fact",),
        spec_name="Stale Name",
    )
    ide.tick(0.1)
    assert spec.zero_state == ["Updated architecture fact", "Pygame renderer ready"]
    assert spec.name == "Inline Spec Editing"
    assert spec.title == "Inline Spec Editing"
    assert spec.name_customized is False

    ide.update_spec(name="My Handcrafted Name", spec_id=spec.id)
    assert spec.name == "My Handcrafted Name"
    assert spec.name_customized is True

    ide.regenerate_spec_zero_state(spec.id, regenerate_name=True)
    assert spec.zero_state_working is True
    assert spec.zero_state == []
    ide.tick(0.1)
    assert spec.zero_state == ["Freshly regenerated zero state"]
    assert spec.name == "Refreshed Spec Title"
    assert spec.name_customized is False

    removed = ide.remake_spec(spec.id)
    assert removed.id == spec.id
    assert removed.end_state == "Build inline spec editing before plans exist"
    assert ide.planning.library.specifications == []

    locked_spec = ide.create_spec("Locked once planned", name="Initial Custom Name")
    ide.add_criterion("Criterion ready", locked_spec.id)
    ide.tick(0.1)
    ide.create_plan("Step One", "Step one complete", spec_id=locked_spec.id)
    assert locked_spec.can_revise is False

    with pytest.raises(InvalidSpecificationUsageError):
        ide.update_spec(end_state="Changed too late", spec_id=locked_spec.id)
    with pytest.raises(InvalidSpecificationUsageError):
        ide.regenerate_spec_zero_state(locked_spec.id)
    with pytest.raises(InvalidSpecificationUsageError):
        ide.remake_spec(locked_spec.id)

    ide.update_spec(name="Renamed After Plans", spec_id=locked_spec.id)
    assert locked_spec.title == "Renamed After Plans"


def test_stopped_agent_result_notifies_user_logs_error_and_close_saves_halt(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.console import ConsoleEntryKind

    ide, agent, sound, state = _make_ide(tmp_path)
    spec = ide.create_spec("Surface halted runs loudly")
    ide.add_criterion("Halts notify the user", spec.id)
    ide.tick(0.1)
    spec.plans.clear()
    plan = ide.create_plan("Icon Sweep", "Normalize icons", spec.id)
    first_task = ide.create_task("Update manifest", plan.id)
    second_task = ide.create_task("Run lint", plan.id)

    agent.stopped_by_prompt["Update manifest"] = "Run stopped by user."
    ide.run_plan(plan.id)
    assert first_task.status == WorkStatus.IN_PROGRESS
    assert second_task.status == WorkStatus.APPROVED

    ide.tick(0.05)

    assert first_task.status == WorkStatus.HALTED
    assert plan.status == WorkStatus.HALTED
    assert ide.planning.queued_task_count == 0
    assert "Icon Sweep" in ide.notice
    assert "halted" in ide.notice.lower()
    assert "Run stopped by user." in ide.notice
    assert FeedbackEvent.ERROR in sound.events
    assert any(
        entry.kind == ConsoleEntryKind.ERROR and "Run stopped by user." in entry.message
        for entry in ide.console.console.entries
    )

    ide.run_task(second_task.id)
    assert second_task.status == WorkStatus.IN_PROGRESS
    ide.close()
    assert second_task.status == WorkStatus.HALTED
    assert plan.status == WorkStatus.HALTED
    project_state = state.data["projects"][str(tmp_path)]
    saved_plan = project_state["specifications"][0]["plans"][0]
    assert saved_plan["status"] == "halted"
    assert saved_plan["tasks"][1]["status"] == "halted"


def test_archiving_discover_chat_selects_next_chat_below(tmp_path: Path) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    for idx in range(4):
        chat = ide.create_discover_chat(f"Chat {idx}")
        chat.updated_at = 200.0 + idx
    ide.select_panel("discover")

    visible = ide.discover.library.visible_chats(include_archived=False)
    assert [c.title for c in visible] == ["Chat 3", "Chat 2", "Chat 1", "Chat 0"]

    ide.select_discover_chat(visible[1].id)
    assert ide.toggle_archive_selected() is True
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.title == "Chat 1"

    assert ide.toggle_archive_selected() is True
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.title == "Chat 0"

    assert ide.toggle_archive_selected() is True
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.title == "Chat 3"

    assert ide.toggle_archive_selected() is True
    assert ide.discover.library.selected_chat is None


def test_reset_workspace_clears_project_state_and_persists_clean_entry(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.console import CONSOLE_DEFAULT_HEIGHT, ConsoleEntryKind
    from dandy_ide.domain.explorer import DEFAULT_TREE_WIDTH

    ide, agent, _sound, state = _make_ide(tmp_path)
    state.data["projects"] = {
        "/other/project": {"specifications": [{"id": "keep-me"}]},
    }
    spec = ide.create_spec("Active spec before reset")
    spec.complete_zero_state(["Fact"])
    ide.add_criterion("Criterion A", spec.id)
    plan = ide.create_plan("Plan A", "State A", spec_id=spec.id)
    task = ide.create_task("Task A", plan.id)
    ide.run_task(task.id)
    ide.create_discover_chat("Investigation")
    ide.console.log(ConsoleEntryKind.SYSTEM, "Test", "Log before reset")
    ide.toggle_agent_console(open_state=True)
    ide.set_agent_console_height(320)
    ide.explorer_set_tree_width(340)
    ide.select_panel("spec")

    ide.toggle_project_dropdown()
    assert ide.workspace.project_dropdown_open is True
    assert ide.workspace.project_reset_confirming is False

    ide.arm_workspace_reset()
    assert ide.workspace.project_reset_confirming is True

    ide.cancel_workspace_reset()
    assert ide.workspace.project_dropdown_open is True
    assert ide.workspace.project_reset_confirming is False

    ide.arm_workspace_reset()
    ide.reset_workspace()

    assert agent.stopped is True
    assert ide.workspace.project_dropdown_open is False
    assert ide.workspace.project_reset_confirming is False
    assert ide.workspace.active_panel == "explore"
    assert ide.planning.library.specifications == []
    assert ide.discover.library.chats == []
    assert ide.console.console.entries == []
    assert ide.console.console.open is False
    assert ide.console.console.expanded_height == CONSOLE_DEFAULT_HEIGHT
    assert ide.explorer.explorer.tree_width == DEFAULT_TREE_WIDTH
    assert ide.notice == "Workspace reset"
    assert state.data["projects"]["/other/project"] == {
        "specifications": [{"id": "keep-me"}]
    }
    saved_project = state.data["projects"][str(tmp_path)]
    assert saved_project["specifications"] == []
    assert saved_project["discover"]["chats"] == []
    assert saved_project["tree_width"] == DEFAULT_TREE_WIDTH
    assert saved_project["console_height"] == CONSOLE_DEFAULT_HEIGHT


def test_quick_spec_explicit_auto_detect_fail_safe_and_convert(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.planning import (
        PLAN_APPROVAL_DELAY_SECONDS,
        SPEC_MODE_AUTO,
        SPEC_MODE_FULL,
        SPEC_MODE_QUICK,
        SpecKind,
    )

    class ClassifyingBotRunner(FakeBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.next_classification: BotResult | None = None
            self.classify_calls: list[str] = []

        def start_classify_spec(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            self.classify_calls.append(end_state)
            job_id = f"cls-{len(self.classify_calls)}"
            self.jobs[job_id] = self.next_classification or BotResult(
                success=True,
                kind="classify_spec",
                is_quick=False,
                classification_reason="Broad multi-layer change",
            )
            return job_id

    bot = ClassifyingBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )

    quick = ide.create_spec("Tighten top bar padding", mode=SPEC_MODE_QUICK)
    assert quick.kind == SpecKind.QUICK
    assert quick.classifying is False
    assert quick.status == WorkStatus.APPROVED
    assert len(quick.plans) == 1
    assert quick.plans[0].status == WorkStatus.APPROVED
    assert quick.plans[0].approval_countdown == PLAN_APPROVAL_DELAY_SECONDS
    assert len(quick.plans[0].tasks) == 1
    assert bot.classify_calls == []

    ide.set_plan_status(WorkStatus.COMPLETE, quick.plans[0].id)
    assert quick.status == WorkStatus.COMPLETE
    assert quick.validating_criteria is False

    bot.next_classification = BotResult(
        success=True,
        kind="classify_spec",
        is_quick=True,
        spec_name="Fix Button Label Typo",
        end_state="The Save button displays 'Save' with no typographical error.",
        classification_reason="Single-file label tweak",
    )
    auto_quick = ide.create_spec("Fix typo on Save button", mode=SPEC_MODE_AUTO)
    assert auto_quick.classifying is True
    assert auto_quick.plans == []
    ide.tick(0.1)
    assert auto_quick.classifying is False
    assert auto_quick.is_quick is True
    assert auto_quick.name == "Fix Button Label Typo"
    assert (
        auto_quick.end_state
        == "The Save button displays 'Save' with no typographical error."
    )
    assert auto_quick.classification_reason == "Single-file label tweak"
    assert len(auto_quick.plans) == 1
    assert (
        auto_quick.plans[0].planned_state
        == "The Save button displays 'Save' with no typographical error."
    )
    assert (
        auto_quick.plans[0].tasks[0].instructions
        == "The Save button displays 'Save' with no typographical error."
    )
    assert auto_quick.plans[0].status == WorkStatus.APPROVED

    ide.convert_spec_to_full(auto_quick.id)
    assert auto_quick.is_quick is False
    assert auto_quick.status == WorkStatus.PLANNING
    assert auto_quick.plans[0].status == WorkStatus.PLANNING
    assert auto_quick.plans[0].approval_countdown == 0.0
    assert auto_quick.zero_state_working is True

    bot.next_classification = BotResult(
        success=True,
        kind="classify_spec",
        is_quick=False,
        spec_name="Tag Filter Support",
        end_state="Users can filter specifications by tag and status in the Spec panel.",
        classification_reason="Spans domain, service, and renderer layers",
    )
    auto_full = ide.create_spec(
        "I want to be able to filter specs by tag and status", mode=SPEC_MODE_AUTO
    )
    ide.tick(0.1)
    assert auto_full.classifying is False
    assert auto_full.is_quick is False
    assert (
        auto_full.end_state
        == "Users can filter specifications by tag and status in the Spec panel."
    )

    bot.next_classification = BotResult(
        success=False,
        kind="classify_spec",
        error="timeout",
    )
    fail_safe = ide.create_spec("Rewrite auth subsystem", mode=SPEC_MODE_AUTO)
    assert fail_safe.classifying is True
    ide.tick(0.1)
    assert fail_safe.classifying is False
    assert fail_safe.is_quick is False
    assert fail_safe.plans == []
    assert fail_safe.zero_state_ready is True

    calls_before = len(bot.classify_calls)

    def _zero_state_with_end_state(
        end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        job_id = f"zero-shape-{len(bot.jobs) + 1}"
        bot.jobs[job_id] = BotResult(
            success=True,
            kind="zero_state",
            spec_name="Plugin Registry Architecture",
            end_state="A plugin registry discovers, validates, and loads extensions at startup.",
            facts=("Current app wires adapters directly in composition.py",),
        )
        return job_id

    bot.start_zero_state = _zero_state_with_end_state  # type: ignore[method-assign]
    explicit_full = ide.create_spec("We should add a plugin registry", mode=SPEC_MODE_FULL)
    assert len(bot.classify_calls) == calls_before
    assert explicit_full.is_quick is False
    assert explicit_full.zero_state_working is True
    ide.tick(0.1)
    assert explicit_full.zero_state_ready is True
    assert (
        explicit_full.end_state
        == "A plugin registry discovers, validates, and loads extensions at startup."
    )
    assert explicit_full.name == "Plugin Registry Architecture"

    ide.update_spec(
        end_state="Exact user-authored end state for plugins.",
        spec_id=explicit_full.id,
    )
    ide.tick(0.1)
    assert explicit_full.end_state == "Exact user-authored end state for plugins."


def test_git_workflow_stage_discard_ai_commit_branches_and_plan_checkpoint(
    tmp_path: Path,
) -> None:
    import subprocess

    from dandy_ide.domain.explorer.git_changes import EXPLORE_MODE_HISTORY
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
    from dandy_ide.infrastructure.git_code_repository import GitCodeRepository

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (tmp_path / "app.py").write_text("value = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "initial")

    class CommitDraftBot(FakeBotRunner):
        def start_commit_message(
            self, diff_summary: str, context: str = ""
        ) -> str:
            job_id = f"commit-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="commit_message",
                reply="feat: update app value to 2",
            )
            return job_id

    bot = CommitDraftBot()
    code_repo = GitCodeRepository(tmp_path)
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        code_repository=code_repo,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )

    (tmp_path / "app.py").write_text("value = 2\n", encoding="utf-8")
    ide.explorer_set_mode("changes")
    assert len(ide.explorer.explorer.git_changes.items) == 1
    assert ide.git_toggle_stage_selected() is True
    assert ide.explorer.explorer.git_changes.staged_count == 1

    assert ide.git_draft_commit_message() is True
    ide.tick(0.1)
    assert (
        ide.explorer.explorer.git_changes.commit_message
        == "feat: update app value to 2"
    )

    assert ide.git_commit() is True
    assert ide.explorer.explorer.git_changes.items == ()
    assert ide.explorer.explorer.git_changes.commit_message == ""

    assert ide.explorer_toggle_history() == EXPLORE_MODE_HISTORY
    assert ide.explorer.explorer.git_changes.commits[0].subject == "feat: update app value to 2"

    (tmp_path / "app.py").write_text("value = 999\n", encoding="utf-8")
    ide.explorer_set_mode("changes")
    assert ide.git_arm_discard_selected() is True
    assert ide.explorer.explorer.git_changes.pending_discard_key == "unstaged:app.py"
    assert ide.git_confirm_discard() is True
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "value = 2\n"

    spec = ide.create_spec("Build git workflow", name="Git Workflow", mode="quick")
    assert ide.git_create_spec_branch() is True
    assert ide.project.git_branch == "spec/git-workflow"

    plan = spec.plans[0]
    ide.run_task(plan.tasks[0].id)
    assert plan.checkpoint_sha == code_repo.head_sha()

    (tmp_path / "app.py").write_text("dirty on spec branch\n", encoding="utf-8")
    git("checkout", "-q", "-b", "other")
    (tmp_path / "app.py").write_text("divergent on other\n", encoding="utf-8")
    git("add", "app.py")
    git("commit", "-q", "-m", "other change")
    git("checkout", "-q", "spec/git-workflow")
    (tmp_path / "app.py").write_text("local uncommitted\n", encoding="utf-8")
    ide.explorer.refresh_branches()

    ok = ide.git_checkout_branch("other")
    assert ok is False
    assert ide.explorer.explorer.git_changes.pending_stash_switch_branch == "other"
    assert ide.git_checkout_branch("other", stash_first=True) is True
    assert ide.project.git_branch == "other"
    assert ide.explorer.explorer.git_changes.pending_stash_switch_branch is None

    ide.open_command_palette()
    ide.palette_set_query("git commit")
    assert any(item.id == "command:git_commit" for item in ide.palette.filtered())


def test_halt_and_resume_agent_restores_plan_and_spec_progress(tmp_path: Path) -> None:
    ide, _agent, _sound, _state = _make_ide(tmp_path)
    spec = ide.create_spec("Quick UI tweak", name="Quick UI Tweak", mode="quick")
    plan = spec.plans[0]
    task = plan.tasks[0]

    ide.run_plan(plan.id)
    assert ide.planning.is_agent_running is True
    assert plan.status == WorkStatus.IN_PROGRESS
    assert spec.status == WorkStatus.IN_PROGRESS
    assert ide.planning.resumable_plan_id is None

    assert ide.halt_agent() is True
    assert ide.planning.is_agent_running is False
    assert plan.status == WorkStatus.HALTED
    assert task.status == WorkStatus.HALTED
    assert spec.status == WorkStatus.HALTED
    assert ide.planning.resumable_plan_id == plan.id

    resumed = ide.resume_agent()
    assert resumed == 1
    assert ide.planning.is_agent_running is True
    assert plan.status == WorkStatus.IN_PROGRESS
    assert task.status == WorkStatus.IN_PROGRESS
    assert spec.status == WorkStatus.IN_PROGRESS
    assert ide.planning.resumable_plan_id is None

    ide.tick(0.1)
    assert task.status == WorkStatus.COMPLETE
    assert plan.status == WorkStatus.COMPLETE
    assert spec.status == WorkStatus.COMPLETE


def test_quick_spec_uses_concise_minimal_scope_task_prompt(tmp_path: Path) -> None:
    ide, agent, _sound, _state = _make_ide(tmp_path)
    quick = ide.create_spec(
        "Remove subtitle from compact Plan panel",
        name="Trim Plan Compact Subtitle",
        mode="quick",
    )
    quick_plan = quick.plans[0]
    ide.steer_plan("Keep row padding identical", quick_plan.id)
    ide.run_plan(quick_plan.id)

    quick_prompt = agent.prompts[-1]
    assert "Quick Spec: Trim Plan Compact Subtitle" in quick_prompt
    assert "Current Task Instructions:\nRemove subtitle from compact Plan panel" in quick_prompt
    assert "Keep row padding identical" in quick_prompt
    assert "Quick Spec execution rules:" in quick_prompt
    assert "Do not refactor sibling modules" in quick_prompt
    assert "Run only the relevant test(s)" in quick_prompt
    assert "just smoke" not in quick_prompt
    assert "screenshots" not in quick_prompt
    assert "Zero State Facts:" not in quick_prompt
    assert "Acceptance Criteria:" not in quick_prompt

    ide.tick(0.1)
    full = ide.create_spec("Add plugin system", mode="full")
    ide.add_criterion("Loads plugins cleanly", full.id)
    ide.tick(0.1)
    full_plan = ide.create_plan("Plugin Loader", "Loader exists", spec_id=full.id)
    ide.create_task("Write loader", plan_id=full_plan.id)
    ide.run_plan(full_plan.id)

    full_prompt = agent.prompts[-1]
    assert "Specification End State:\nAdd plugin system" in full_prompt
    assert "Acceptance Criteria:\n- Loads plugins cleanly" in full_prompt
    assert "Zero State Facts:" in full_prompt
    assert "Quick Spec execution rules:" not in full_prompt


def test_agent_metrics_drain_persist_reload_and_reset(tmp_path: Path) -> None:
    from dandy_ide.domain.agent import AgentUsageDelta

    class FakeUsageMonitor(StubUsageMonitor):
        def __init__(self) -> None:
            self.pending: list[AgentUsageDelta] = []
            self.reset_calls = 0

        def drain(self) -> AgentUsageDelta:
            if not self.pending:
                return AgentUsageDelta()
            turns = sum(item.turns for item in self.pending)
            input_tokens = sum(item.input_tokens for item in self.pending)
            output_tokens = sum(item.output_tokens for item in self.pending)
            self.pending.clear()
            return AgentUsageDelta(
                turns=turns,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )

        def reset_cursor(self) -> None:
            self.reset_calls += 1

    state_repo = InMemoryStateRepo()
    monitor = FakeUsageMonitor()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
        usage_monitor=monitor,
    )
    ide.settings.animations = False

    monitor.pending.append(
        AgentUsageDelta(turns=3, input_tokens=3600, output_tokens=1200)
    )
    ide.tick(0.1)

    assert ide.agent_metrics.total_turns == 3
    assert ide.agent_metrics.total_input_tokens == 3600
    assert ide.agent_metrics.total_output_tokens == 1200
    assert ide.agent_metrics.total_tokens == 4800
    assert ide.agent_metrics.turns_per_second > 0.0
    assert ide.agent_metrics.input_tokens_per_second > 0.0
    assert ide.agent_metrics.output_tokens_per_second > 0.0
    assert ide.agent_metrics.tokens_per_second > 0.0

    snap = ide.snapshot()["workspace"]["agent_metrics"]
    assert snap["total_turns"] == 3
    assert snap["total_input_tokens"] == 3600
    assert snap["total_output_tokens"] == 1200
    assert snap["total_tokens"] == 4800
    assert snap["input_tokens_per_second"] > 0.0
    assert snap["output_tokens_per_second"] > 0.0

    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
        usage_monitor=FakeUsageMonitor(),
    )
    assert reloaded.agent_metrics.total_turns == 3
    assert reloaded.agent_metrics.total_input_tokens == 3600
    assert reloaded.agent_metrics.total_output_tokens == 1200
    assert reloaded.agent_metrics.total_tokens == 4800
    assert reloaded.agent_metrics.turns_per_second == 0.0
    assert reloaded.agent_metrics.input_tokens_per_second == 0.0
    assert reloaded.agent_metrics.output_tokens_per_second == 0.0
    assert reloaded.agent_metrics.tokens_per_second == 0.0

    ide.reset_workspace()
    assert ide.agent_metrics.total_turns == 0
    assert ide.agent_metrics.total_input_tokens == 0
    assert ide.agent_metrics.total_output_tokens == 0
    assert ide.agent_metrics.total_tokens == 0
    assert monitor.reset_calls == 1


def test_spec_questions_gate_plans_suggest_criteria_and_hold_ambiguous_quick_specs(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import GeneratedQuestionDraft
    from dandy_ide.domain.exceptions import SpecQuestionsUnansweredUsageError

    class QuestionAwareBot(FakeBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.suggest_criteria_calls: list[list[tuple[str, str]]] = []
            self.plans_decisions: list[list[tuple[str, str]]] = []
            self.manual_question_calls = 0

        def start_classify_spec(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            job_id = f"cls-{len(self.jobs) + 1}"
            if "ambiguous quick" in end_state.lower():
                self.jobs[job_id] = BotResult(
                    success=True,
                    kind="classify_spec",
                    is_quick=True,
                    spec_name="Update Export Format",
                    classification_reason="Single file tweak with format choice",
                    questions=(
                        GeneratedQuestionDraft(
                            question="Which export format should be the default?",
                            context="Current exporter supports JSON and CSV.",
                            options=("CSV", "JSON"),
                        ),
                    ),
                )
            else:
                self.jobs[job_id] = BotResult(
                    success=True,
                    kind="classify_spec",
                    is_quick=False,
                    spec_name="Offline Sync",
                    classification_reason="Multi-layer persistence feature",
                )
            return job_id

        def start_zero_state(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            job_id = f"zs-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="zero_state",
                facts=("Persists workspace state in JSON",),
                questions=(
                    GeneratedQuestionDraft(
                        question="How should conflicts be handled?",
                        context="Snapshots overwrite by default.",
                        options=("Three-way merge", "Last-write-wins"),
                    ),
                ),
            )
            return job_id

        def start_spec_questions(
            self,
            end_state: str,
            zero_state: list[str],
            existing_questions: list[tuple[str, str | None]],
            project_root: str,
            *,
            spec_context: str = "",
            is_followup: bool = False,
        ) -> str:
            self.question_calls.append((is_followup, list(existing_questions)))
            if not is_followup:
                self.manual_question_calls += 1
            job_id = f"sq-{len(self.jobs) + 1}"
            if not is_followup:
                questions = (
                    GeneratedQuestionDraft(
                        question="Should archived specs sync?",
                        context="Keeps sync payloads small.",
                        options=("Skip archived", "Sync all"),
                    ),
                )
            elif any(
                "custom delimiter" in (answer or "").lower()
                for _q, answer in existing_questions
            ) and not any(
                "Which delimiter" in q for q, _a in existing_questions
            ):
                questions = (
                    GeneratedQuestionDraft(
                        question="Which delimiter should custom CSV exports use?",
                        context="The user requested a custom delimiter not defined in the repo.",
                        options=("Semicolon (;)", "Tab (\\t)"),
                    ),
                )
            elif (
                len(existing_questions) == 2
                and all(answer for _q, answer in existing_questions)
                and "offline workspace sync" in end_state.lower()
            ):
                questions = (
                    GeneratedQuestionDraft(
                        question="How should conflicts on deleted specs be handled?",
                        context="Three-way merge needs a delete-vs-edit policy.",
                        options=("Keep edited version", "Respect deletion"),
                    ),
                )
            else:
                questions = ()
            self.jobs[job_id] = BotResult(
                success=True,
                kind="spec_questions",
                questions=questions,
            )
            return job_id

        def start_suggest_criteria(
            self,
            end_state: str,
            zero_state: list[str],
            decisions: list[tuple[str, str]],
            existing_criteria: list[str],
            project_root: str,
            *,
            spec_context: str = "",
        ) -> str:
            self.suggest_criteria_calls.append(list(decisions))
            job_id = f"sc-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="suggest_criteria",
                criteria=(
                    "Three-way merge resolves concurrent spec edits cleanly",
                    "Archived specs remain excluded from sync payload",
                ),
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
            self.plans_decisions.append(list(decisions or []))
            return super().start_plans_and_tasks(
                end_state, criteria, zero_state, project_root
            )

    bot = QuestionAwareBot()
    bot.question_calls: list[tuple[bool, list[tuple[str, str | None]]]] = []
    agent = FakeAgentRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=agent,
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
    )

    full_spec = ide.create_spec("Build offline workspace sync", mode="full")
    ide.tick(0.1)
    assert full_spec.unanswered_question_count == 1
    assert full_spec.status == WorkStatus.ATTENTION
    ide.add_criterion("Offline edits persist across restart", full_spec.id)
    with pytest.raises(SpecQuestionsUnansweredUsageError):
        ide.generate_plans_and_tasks(full_spec.id)

    ide.ask_spec_questions(full_spec.id)
    ide.tick(0.1)
    assert bot.manual_question_calls == 1
    assert full_spec.unanswered_question_count == 2
    assert full_spec.status == WorkStatus.ATTENTION

    ide.inspect_spec_question(spec_id=full_spec.id)
    ide.answer_inspected_question_with_option(0)
    assert full_spec.unanswered_question_count == 1
    assert full_spec.status == WorkStatus.ATTENTION
    # Holds 500ms on Q1 so the user sees the recorded answer before moving to Q2.
    assert ide.workspace.inspected_question_id == full_spec.questions[0].id
    ide.tick(0.25)
    assert ide.workspace.inspected_question_id == full_spec.questions[0].id
    ide.tick(0.25)
    assert ide.workspace.inspected_question_id == full_spec.questions[1].id

    ide.answer_inspected_question_with_option(0)
    assert full_spec.unanswered_question_count == 0
    assert full_spec.asking_questions is True
    # Holds 500ms on the last question before closing/advancing.
    assert ide.workspace.inspected_question_id == full_spec.questions[1].id
    assert len(bot.suggest_criteria_calls) == 0
    with pytest.raises(SpecQuestionsUnansweredUsageError):
        ide.generate_plans_and_tasks(full_spec.id)

    # Background follow-up bot completes; when the 500ms hold finishes it advances to the new follow-up question.
    ide.tick(0.1)
    assert full_spec.asking_questions is False
    assert full_spec.unanswered_question_count == 1
    assert full_spec.status == WorkStatus.ATTENTION
    assert len(bot.suggest_criteria_calls) == 0
    assert "deleted specs" in full_spec.unanswered_questions[0].question
    ide.tick(0.4)
    assert ide.workspace.inspected_question_id == full_spec.unanswered_questions[0].id

    ide.answer_spec_question(
        full_spec.unanswered_questions[0].id,
        "1",
        spec_id=full_spec.id,
    )
    assert full_spec.asking_questions is True
    ide.tick(0.5)
    assert ide.workspace.inspected_question_id is None
    assert full_spec.asking_questions is False
    assert full_spec.unanswered_question_count == 0
    assert full_spec.status == WorkStatus.REVIEWING
    assert len(bot.suggest_criteria_calls) == 1
    ide.tick(0.1)
    assert "Three-way merge resolves concurrent spec edits cleanly" in full_spec.criteria
    # Once criteria land, spec awaits explicit approval before generating plans.
    assert full_spec.status == WorkStatus.REVIEWING
    assert len(bot.plans_decisions) == 0
    ide.approve_spec(full_spec.id)
    assert len(bot.plans_decisions) == 1
    assert len(bot.plans_decisions[0]) == 3
    ide.tick(0.1)

    quick_spec = ide.create_spec("Ambiguous quick export format tweak", mode="auto")
    ide.tick(0.1)
    assert quick_spec.is_quick is True
    assert quick_spec.pending_quick_approval is True
    assert quick_spec.plans == []
    assert quick_spec.unanswered_question_count == 1
    assert quick_spec.status == WorkStatus.ATTENTION

    ide.answer_spec_question(
        quick_spec.questions[0].id,
        "CSV with a custom delimiter",
        spec_id=quick_spec.id,
    )
    assert quick_spec.asking_questions is True
    assert quick_spec.pending_quick_approval is True
    assert quick_spec.plans == []

    ide.tick(0.1)
    assert quick_spec.asking_questions is False
    assert quick_spec.pending_quick_approval is True
    assert quick_spec.plans == []
    assert quick_spec.unanswered_question_count == 1
    assert quick_spec.status == WorkStatus.ATTENTION
    assert "delimiter" in quick_spec.unanswered_questions[0].question

    ide.answer_spec_question(
        quick_spec.unanswered_questions[0].id,
        "1",
        spec_id=quick_spec.id,
    )
    assert quick_spec.asking_questions is True
    ide.tick(0.1)
    assert quick_spec.asking_questions is False
    assert quick_spec.pending_quick_approval is False
    assert quick_spec.status == WorkStatus.APPROVED
    assert len(quick_spec.plans) == 1
    assert quick_spec.plans[0].status == WorkStatus.APPROVED
    ide.run_plan(quick_spec.plans[0].id)
    assert "Spec Decisions (User Clarifications):" in agent.prompts[-1]
    assert "A: CSV with a custom delimiter" in agent.prompts[-1]
    assert "A: Semicolon (;)" in agent.prompts[-1]


def test_followup_question_check_error_recovers_without_stranding_quick_spec(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import GeneratedQuestionDraft

    class FailingFollowupBot(FakeBotRunner):
        def start_classify_spec(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            job_id = f"cls-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="classify_spec",
                is_quick=True,
                spec_name="Export Tweak",
                end_state=end_state,
                questions=(
                    GeneratedQuestionDraft(
                        question="Which format?",
                        options=("CSV", "JSON"),
                    ),
                ),
            )
            return job_id

        def start_spec_questions(
            self,
            end_state: str,
            zero_state: list[str],
            existing_questions: list[tuple[str, str | None]],
            project_root: str,
            *,
            spec_context: str = "",
            is_followup: bool = False,
        ) -> str:
            job_id = f"sq-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=False,
                kind="spec_questions",
                error="Transient LLM timeout",
            )
            return job_id

    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FailingFollowupBot(),
        state_repository=InMemoryStateRepo(),
    )
    spec = ide.create_spec("Quick export format tweak", mode="auto")
    ide.tick(0.1)
    assert spec.pending_quick_approval is True

    ide.answer_spec_question(spec.questions[0].id, "1", spec_id=spec.id)
    assert spec.asking_questions is True
    ide.tick(0.1)
    assert spec.asking_questions is False
    assert spec.pending_quick_approval is False
    assert spec.status == WorkStatus.APPROVED
    assert len(spec.plans) == 1


def test_spec_top_insert_promote_demote_and_context_commands(tmp_path: Path) -> None:
    sound = RecordingSoundPlayer()
    state = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state,
        sound_player=sound,
    )
    first = ide.create_spec("First spec end state", name="First Spec")
    ide.workspace.spec_list_scroll = 3
    second = ide.create_spec("Second spec end state", name="Second Spec")
    third = ide.create_spec("Third spec end state", name="Third Spec")

    assert ide.workspace.spec_list_scroll == 0
    assert [spec.id for spec in ide.planning.library.active_specs] == [
        third.id,
        second.id,
        first.id,
    ]

    ide.select_panel("spec")
    ide.select_spec(second.id)
    sound.events.clear()
    assert ide.execute_command("promote_plan") == "Promoted spec"
    assert [spec.id for spec in ide.planning.library.open_specs] == [
        second.id,
        third.id,
        first.id,
    ]
    assert FeedbackEvent.REORDER_UP in sound.events

    sound.events.clear()
    assert ide.execute_command("demote_plan") == "Demoted spec"
    assert [spec.id for spec in ide.planning.library.open_specs] == [
        third.id,
        second.id,
        first.id,
    ]
    assert FeedbackEvent.REORDER_DOWN in sound.events

    ide.set_spec_status(WorkStatus.COMPLETE, second.id)
    assert [spec.id for spec in ide.planning.library.active_specs] == [
        third.id,
        first.id,
        second.id,
    ]
    assert ide.promote_spec(second.id) is False
    assert ide.demote_spec(second.id) is False


def test_partial_and_failed_validation_transition_out_of_in_progress_and_allow_revalidate(
    tmp_path: Path,
) -> None:
    bot = FakeBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("Ship resilient validation", name="Resilient Validation")
    ide.add_criterion("Criterion A", spec.id)
    ide.add_criterion("Criterion B", spec.id)
    ide.add_criterion("Criterion C", spec.id)
    ide.tick(0.1)
    spec.plans.clear()

    plan1 = ide.create_plan("Initial Plan", "Implement A", spec.id)
    ide.create_task("Implement A", plan1.id)
    bot.next_validation_result = BotResult(
        success=True,
        kind="validate_criteria",
        validated_criteria=(0,),
        plans=(
            GeneratedPlanDraft(
                "Follow-Up Plan",
                "Finish B and C",
                ("Implement B and C",),
            ),
        ),
    )
    ide.set_plan_status(WorkStatus.APPROVED, plan1.id)
    ide.tick(5.1)
    assert plan1.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is True

    # Follow-up plan auto-runs on creation and triggers the next validation round, which fails.
    bot.next_validation_result = BotResult(
        success=False,
        kind="validate_criteria",
        error="Temporary LLM timeout",
    )
    ide.tick(0.1)
    assert len(spec.active_plans) == 2
    plan2 = spec.active_plans[1]
    assert plan2.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is True

    ide.tick(0.1)
    assert spec.validating_criteria is False
    assert spec.status == WorkStatus.ATTENTION
    assert spec.can_validate_criteria is True

    bot.next_validation_result = BotResult(
        success=True,
        kind="validate_criteria",
        validated_criteria=(1, 2),
    )
    job_id = ide.validate_spec_criteria(spec.id)
    assert job_id is not None
    assert spec.validating_criteria is True
    assert spec.status == WorkStatus.IN_PROGRESS

    ide.tick(0.1)
    assert spec.validating_criteria is False
    assert spec.all_criteria_complete is True
    assert spec.status == WorkStatus.COMPLETE


def test_command_palette_and_explore_search_find_and_open_deep_files_beyond_max_depth(
    tmp_path: Path,
) -> None:
    import subprocess
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
    from dandy_ide.infrastructure.git_code_repository import GitCodeRepository

    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=tmp_path, check=True)

    (tmp_path / "README.md").write_text("# Demo\n", encoding="utf-8")
    deep_file = tmp_path / "a" / "b" / "c" / "d" / "e" / "f" / "deep_worker.py"
    deep_file.parent.mkdir(parents=True)
    deep_file.write_text("def work():\n    return 42\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=tmp_path, check=True)

    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(max_depth=2),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )

    node_b = ide.explorer.explorer.find_node(str(tmp_path / "a" / "b"))
    assert node_b is not None and node_b.children_loaded is False
    assert "a/b/c/d/e/f/deep_worker.py" in ide.explorer.explorer.indexed_files

    ide.explorer.set_search("deep_worker")
    assert [node.name for node, _depth in ide.explorer.explorer.visible_rows()] == [
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "deep_worker.py",
    ]
    ide.explorer.clear_search()
    assert ide.explorer.explorer.find_node(str(deep_file)) is None

    ide.open_command_palette()
    ide.palette_set_query("deep_worker")
    assert any(
        item.target_id == str(deep_file)
        for item in ide.palette.palette.filtered()
    )
    executed = ide.execute_palette_item()
    assert executed is not None
    assert ide.explorer.explorer.selected_file == str(deep_file)
    assert "return 42" in ide.explorer.explorer.content
    assert ide.explorer.explorer.find_node(str(deep_file)) is not None


def test_discover_receives_full_ide_snapshot_and_executes_workspace_actions(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import DiscoverWorkspaceAction

    captured_snapshots: list[dict] = []

    class _SnapshotBot(FakeBotRunner):
        def start_discover_reply(
            self,
            message: str,
            history: list[tuple[str, str]],
            context: str,
            project_root: str,
            *,
            chat_id: str | None = None,
            ide_snapshot: dict | None = None,
        ) -> str:
            if ide_snapshot is not None:
                captured_snapshots.append(ide_snapshot)
            return super().start_discover_reply(
                message, history, context, project_root
            )

    bot = _SnapshotBot()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("Build billing webhooks", name="Billing Webhooks")
    spec.complete_zero_state(["Webhook route exists"])
    ide.add_criterion("Verify HMAC signature", spec.id)
    question = spec.add_question("Retry window?", options=("1h", "24h"))
    plan = ide.create_plan("Webhook Core", "Add signature check", spec_id=spec.id)
    task = ide.create_task("Check header", plan_id=plan.id)
    dev = ide.record_deviation("Used constant-time compare", task_id=task.id)
    chat = ide.create_discover_chat("Review Billing Spec")

    bot.next_discover_result = BotResult(
        success=True,
        kind="discover",
        reply="Updated the spec, answered the question, steered the plan, and acknowledged the deviation.",
        actions=(
            DiscoverWorkspaceAction(
                action="update_spec",
                spec_id=spec.id,
                context="Use HMAC-SHA256 with 5-minute replay window.",
                add_criteria=("Reject stale timestamps",),
            ),
            DiscoverWorkspaceAction(
                action="answer_question",
                spec_id=spec.id,
                question_id=question.id,
                answer="24h",
            ),
            DiscoverWorkspaceAction(
                action="manage_plan",
                plan_id=plan.id,
                operation="update",
                add_tasks=("Add replay window test",),
                steer_note="Keep webhook parser pure",
            ),
            DiscoverWorkspaceAction(
                action="acknowledge_deviation",
                deviation_id=dev.id,
            ),
        ),
    )

    ide.send_discover_message(
        "Review my Billing Webhooks spec, answer Retry window with 24h, add a replay criterion, and ack the deviation",
        chat_id=chat.id,
    )
    assert len(captured_snapshots) == 1
    snap = captured_snapshots[0]
    assert snap["specs"][0]["id"] == spec.id
    assert snap["specs"][0]["plans"][0]["id"] == plan.id
    assert snap["specs"][0]["questions"][0]["id"] == question.id
    assert snap["specs"][0]["plans"][0]["tasks"][0]["deviations"][0]["id"] == dev.id

    ide.tick(0.1)
    assert spec.context == "Use HMAC-SHA256 with 5-minute replay window."
    assert "Reject stale timestamps" in spec.criteria
    assert question.answered is True
    assert question.answer == "24h"
    assert "Keep webhook parser pure" in plan.steering_notes
    assert any(t.instructions == "Add replay window test" for t in plan.tasks)
    assert dev.acknowledged is True
    assert "IDE action" in ide.notice
    link_targets = {(link.kind, link.target) for link in chat.messages[-1].links}
    assert ("spec", spec.id) in link_targets
    assert ("plan", plan.id) in link_targets


def test_zero_state_without_questions_auto_suggests_criteria_and_manual_suggest_works(
    tmp_path: Path,
) -> None:
    class _AutoCriteriaBot(StubBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self._seq = 0
            self._pending: dict[str, BotResult] = {}
            self.suggest_calls: int = 0

        def _enqueue(self, result: BotResult) -> str:
            self._seq += 1
            job_id = f"job-{self._seq}"
            self._pending[job_id] = result
            return job_id

        def start_zero_state(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            return self._enqueue(
                BotResult(
                    kind="zero_state",
                    success=True,
                    spec_name="Remember Palette Category Filter",
                    end_state="The palette restores the last-used category filter chip on reopen.",
                    facts=("PaletteService owns the palette filter chip state.",),
                    questions=(),
                )
            )

        def start_suggest_criteria(
            self,
            end_state: str,
            zero_state: list[str],
            decisions: list[tuple[str, str]],
            existing_criteria: list[str],
            project_root: str,
            *,
            spec_context: str = "",
        ) -> str:
            self.suggest_calls += 1
            return self._enqueue(
                BotResult(
                    kind="suggest_criteria",
                    success=True,
                    criteria=(
                        "Last-used palette category filter chip is restored on reopen",
                        "All palette tests pass with the remembered filter",
                    ),
                )
            )

        def start_plans_and_tasks(self, *args, **kwargs) -> str:
            return "p-1"

        def start_plan_tasks(self, *args, **kwargs) -> str:
            return "t-1"

        def start_discover_reply(self, *args, **kwargs) -> str:
            return "d-1"

        def start_discover_title(self, *args, **kwargs) -> str:
            return "dt-1"

        def poll(self, job_id: str) -> BotResult | None:
            return self._pending.pop(job_id, None)

    bot = _AutoCriteriaBot()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
    )

    spec = ide.create_spec("Remember palette category filter", mode="full")
    assert spec.zero_state_working is True
    assert spec.criteria == []

    ide.tick(0.1)
    assert spec.zero_state_ready is True
    assert spec.unanswered_question_count == 0
    assert bot.suggest_calls == 1
    assert spec.suggesting_criteria is False
    assert len(spec.criteria) == 2
    assert spec.is_valid is True
    assert spec.status == WorkStatus.REVIEWING
    assert spec.generating_plans is False

    spec.criteria.clear()
    assert spec.can_suggest_criteria is True
    job_id = ide.suggest_spec_criteria(spec.id)
    assert job_id is not None
    assert bot.suggest_calls == 2
    assert spec.suggesting_criteria is True
    ide.tick(0.1)
    assert spec.suggesting_criteria is False
    assert len(spec.criteria) == 2
    assert spec.is_valid is True
    assert spec.status == WorkStatus.REVIEWING
    ide.approve_spec(spec.id)
    assert spec.generating_plans is True


def test_specification_from_dict_normalizes_in_progress_to_halted() -> None:
    from dandy_ide.domain.planning import Specification

    restored = Specification.from_dict(
        {
            "id": "spec-1",
            "end_state": "Keep resume consistent",
            "status": "in_progress",
            "plans": [
                {
                    "id": "plan-1",
                    "name": "Core",
                    "planned_state": "Done",
                    "status": "in_progress",
                    "tasks": [
                        {
                            "id": "task-1",
                            "instructions": "Step 1",
                            "status": "in_progress",
                        }
                    ],
                }
            ],
        }
    )
    assert restored.status == WorkStatus.HALTED
    assert restored.plans[0].status == WorkStatus.HALTED
    assert restored.plans[0].tasks[0].status == WorkStatus.HALTED


def test_switch_project_reloads_target_project_state_without_cloning(
    tmp_path: Path,
) -> None:
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    state_repo = InMemoryStateRepo()

    ide = IdeService(
        project_root=proj_a,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    spec_a = ide.create_spec("Spec belonging only to project A")
    ide.create_discover_chat("Chat A")

    assert ide.switch_project(str(proj_b)) is True
    assert ide.planning.library.specifications == []
    assert ide.discover.library.chats == []

    spec_b = ide.create_spec("Spec belonging only to project B")
    ide.create_discover_chat("Chat B")

    assert ide.switch_project(str(proj_a)) is True
    assert [s.id for s in ide.planning.library.specifications] == [spec_a.id]
    assert [c.title for c in ide.discover.library.chats] == ["Chat A"]

    projects = state_repo.load()["projects"]
    assert len(projects[str(proj_a.resolve())]["specifications"]) == 1
    assert projects[str(proj_a.resolve())]["specifications"][0]["id"] == spec_a.id
    assert len(projects[str(proj_b.resolve())]["specifications"]) == 1
    assert projects[str(proj_b.resolve())]["specifications"][0]["id"] == spec_b.id


def test_restart_resumes_ui_surface_and_announces_halted_plan(tmp_path: Path) -> None:
    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    spec = ide.create_spec("Resume smoothly on restart")
    ide.add_criterion("Halted plan resumes after restart")
    ide.tick(0.1)
    plan = ide.create_plan("Resume Plan", "Ship it")
    task = ide.create_task("Do the work", plan_id=plan.id)
    ide.run_task(task.id)
    ide.select_panel("spec")
    ide.toggle_agent_console()
    assert ide.console.console.open is True

    ide.close()

    restarted = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert restarted.workspace.active_panel == "spec"
    assert restarted.console.console.open is True
    assert restarted.planning.resumable_plan_id == plan.id
    assert "Resume Plan" in restarted.notice
    assert "resume" in restarted.notice.lower()


def test_legacy_saved_plan_panel_migrates_to_spec_on_load(tmp_path: Path) -> None:
    state_repo = InMemoryStateRepo()
    state_repo.data["projects"] = {
        str(tmp_path): {
            "active_panel": "plan",
            "specifications": [],
        }
    }
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert ide.workspace.active_panel == "spec"


def test_debounced_saves_coalesce_high_frequency_churn_and_flush_on_close(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import AgentUsageDelta

    class CountingStateRepo(InMemoryStateRepo):
        def __init__(self) -> None:
            super().__init__()
            self.save_calls = 0

        def save(self, state: dict) -> None:
            self.save_calls += 1
            super().save(state)

    class StreamUsageMonitor(StubUsageMonitor):
        def __init__(self) -> None:
            self.pending: list[AgentUsageDelta] = []

        def drain(self) -> AgentUsageDelta:
            if not self.pending:
                return AgentUsageDelta()
            return self.pending.pop(0)

        def reset_cursor(self) -> None:
            self.pending.clear()

    class ClosingBot(FakeBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.closed = False

        def close(self) -> None:
            self.closed = True

    state_repo = CountingStateRepo()
    usage = StreamUsageMonitor()
    bot = ClosingBot()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=state_repo,
        usage_monitor=usage,
        save_debounce_seconds=1.5,
    )
    assert state_repo.save_calls == 0

    for _ in range(3):
        usage.pending.append(AgentUsageDelta(turns=1, input_tokens=100, output_tokens=50))
        ide.tick(0.2)
    assert state_repo.save_calls == 0
    assert ide.next_idle_wake_seconds() <= 1.0

    ide.tick(1.0)
    assert state_repo.save_calls == 1
    assert state_repo.load()["projects"][ide.project.root]["agent_metrics"]["total_turns"] == 3

    ide.set_agent_console_height(280)
    assert state_repo.save_calls == 1
    ide.close()
    assert state_repo.save_calls == 2
    assert state_repo.load()["projects"][ide.project.root]["console_height"] == 280
    assert bot.closed is True


def test_markdown_outline_toggle_persists_across_ide_restarts(tmp_path: Path) -> None:
    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert ide.explorer.explorer.markdown_reader.outline_open is True
    assert ide.explorer_toggle_markdown_outline() is False

    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert reloaded.explorer.explorer.markdown_reader.outline_open is False

    assert reloaded.explorer_toggle_markdown_outline() is True
    reloaded_again = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert reloaded_again.explorer.explorer.markdown_reader.outline_open is True


def test_discover_sanitizes_dead_and_duplicate_links_and_resolves_flexible_targets(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.discover import IdeLink
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository

    real_file = tmp_path / "src" / "auth.py"
    real_file.parent.mkdir(parents=True)
    real_file.write_text("line1 = 1\nline2 = 2\nline3 = 3\n", encoding="utf-8")

    bot = FakeBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        state_repository=InMemoryStateRepo(),
        sound_player=RecordingSoundPlayer(),
    )
    spec = ide.create_spec("Rotate webhook tokens", name="Webhook Auth")
    ide.tick(0.1)
    chat = ide.create_discover_chat("Auth Review")

    bot.next_discover_result = BotResult(
        success=True,
        kind="discover",
        reply=(
            f"Inspect [auth.py](ide://file/./src/auth.py#L2) and [auth.py](ide://file/src/auth.py#L2) "
            f"and [auth.py](ide://file/src/auth.py) and [ghost.py](ide://file/does/not/exist.py#L9) "
            f"and [Webhook Auth](ide://spec/Webhook%20Auth) and [Missing Spec](ide://spec/unknown-id)."
        ),
    )
    ide.send_discover_message("Where is auth?", chat_id=chat.id)
    ide.tick(0.1)

    links = chat.messages[-1].links
    assert len(links) == 2
    assert links[0] == IdeLink(label="auth.py", kind="file", target="src/auth.py", line=2)
    assert links[1] == IdeLink(label="Webhook Auth", kind="spec", target=spec.id)

    assert ide.open_ide_link(IdeLink(label="Ghost", kind="file", target="does/not/exist.py")) is False
    assert "File not found" in ide.notice
    assert ide.open_ide_link(IdeLink(label="Folder", kind="file", target="src")) is True
    assert ide.open_ide_link(IdeLink(label="By Name", kind="spec", target="Webhook Auth")) is True
    assert ide.planning.library.selected_spec is spec
    assert ide.open_ide_link(IdeLink(label="Missing", kind="spec", target="no-such-spec")) is False
    assert "Spec not found" in ide.notice


def test_discover_and_spec_image_attachments_stage_and_persist(tmp_path: Path) -> None:
    import base64
    from dandy_ide.infrastructure.image_attachment_store import DiskImageAttachmentStore

    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    source_image = tmp_path / "mockup.png"
    source_image.write_bytes(png_bytes)

    captured_discover_images: list[tuple[str, ...]] = []
    captured_spec_images: list[tuple[str, ...]] = []

    class RecordingBot(FakeBotRunner):
        def start_discover_reply(
            self,
            message: str,
            history: list[tuple[str, str]],
            context: str,
            project_root: str,
            *,
            chat_id: str | None = None,
            ide_snapshot: dict | None = None,
            image_paths: tuple[str, ...] = (),
        ) -> str:
            captured_discover_images.append(image_paths)
            return super().start_discover_reply(message, history, context, project_root)

        def start_zero_state(
            self,
            end_state: str,
            project_root: str,
            *,
            spec_context: str = "",
            image_paths: tuple[str, ...] = (),
        ) -> str:
            captured_spec_images.append(image_paths)
            return super().start_zero_state(end_state, project_root)

    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=RecordingBot(),
        attachment_store=DiskImageAttachmentStore(),
        state_repository=state_repo,
    )

    staged = ide.attach_discover_image(str(source_image))
    assert staged is not None
    assert staged.startswith(".dandy/attachments/")
    assert (tmp_path / staged).is_file()
    assert ide.discover.library.pending_images == [staged]

    ide.send_discover_message("")
    assert ide.discover.library.pending_images == []
    assert captured_discover_images == [(staged,)]
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.messages[-1].image_paths == (staged,)

    pasted = ide.attach_spec_image_bytes(png_bytes, extension=".png")
    assert pasted is not None
    assert ide.workspace.pending_spec_images == [pasted]

    spec = ide.create_spec("Build UI from screenshot", name="Screenshot Spec", mode="full")
    assert ide.workspace.pending_spec_images == []
    assert spec.image_paths == [pasted]
    assert captured_spec_images == [(pasted,)]

    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert reloaded.planning.library.specifications[0].image_paths == [pasted]
    assert reloaded.discover.library.chats[0].messages[0].image_paths == (staged,)


def test_large_paste_and_text_file_attachments_persist_and_forward_to_runners(tmp_path) -> None:
    import base64
    from dandy_ide.domain.agent import (
        LARGE_PASTE_CHAR_THRESHOLD,
        LARGE_PASTE_LINE_THRESHOLD,
        is_large_paste,
    )
    from dandy_ide.domain.exceptions import DandyUsageError
    from dandy_ide.infrastructure.image_attachment_store import DiskImageAttachmentStore

    assert not is_large_paste("short snippet\nline 2")
    assert is_large_paste("a" * (LARGE_PASTE_CHAR_THRESHOLD + 1))
    assert is_large_paste("\n".join(f"row {i}" for i in range(LARGE_PASTE_LINE_THRESHOLD + 1)))

    store = DiskImageAttachmentStore()
    png_bytes = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    png_file = tmp_path / "shot.png"
    png_file.write_bytes(png_bytes)
    log_file = tmp_path / "trace.log"
    log_file.write_text("ERROR: something broke\n" * 60, encoding="utf-8")
    bin_file = tmp_path / "binary.dat"
    bin_file.write_bytes(b"\x00\x01\x02\x03")

    img_rel, img_kind = store.stage_attachment(str(png_file), str(tmp_path))
    assert img_kind == "image"
    assert img_rel.startswith(".dandy/attachments/")

    log_rel, log_kind = store.stage_attachment(str(log_file), str(tmp_path))
    assert log_kind == "file"
    assert log_rel.startswith(".dandy/attachments/")

    with pytest.raises(DandyUsageError):
        store.stage_attachment(str(bin_file), str(tmp_path))

    captured_discover_files: list[tuple[str, ...]] = []
    captured_zero_state_contexts: list[str] = []

    class RecordingBot(FakeBotRunner):
        def start_discover_reply(
            self,
            message,
            history,
            context,
            project_root,
            *,
            chat_id=None,
            ide_snapshot=None,
            image_paths=(),
            file_paths=(),
        ):
            captured_discover_files.append(tuple(file_paths))
            return super().start_discover_reply(
                message, history, context, project_root, chat_id=chat_id, ide_snapshot=ide_snapshot
            )

        def start_zero_state(
            self, end_state, project_root, *, spec_context="", image_paths=()
        ):
            captured_zero_state_contexts.append(spec_context)
            return super().start_zero_state(end_state, project_root)

    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=RecordingBot(),
        attachment_store=store,
        state_repository=state_repo,
    )

    large_log = "\n".join(f"2026-12-28 line {i}: traceback entry" for i in range(55))
    staged_paste = ide.attach_discover_pasted_text(large_log)
    assert staged_paste is not None
    assert staged_paste.endswith("_55lines.txt")
    assert (tmp_path / staged_paste).read_text(encoding="utf-8") == large_log
    assert ide.discover.library.pending_files == [staged_paste]

    ide.send_discover_message("")
    assert ide.discover.library.pending_files == []
    assert captured_discover_files == [(staged_paste,)]
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.messages[-1].file_paths == (staged_paste,)

    staged_spec_file = ide.attach_spec_pasted_text(large_log)
    assert staged_spec_file is not None
    assert ide.workspace.pending_spec_files == [staged_spec_file]
    spec = ide.create_spec("Fix failure described in attached log", name="Log Spec", mode="full")
    assert ide.workspace.pending_spec_files == []
    assert spec.file_paths == [staged_spec_file]
    assert any(staged_spec_file in ctx for ctx in captured_zero_state_contexts)

    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    assert reloaded.planning.library.specifications[0].file_paths == [staged_spec_file]
    assert reloaded.discover.library.chats[0].messages[0].file_paths == (staged_paste,)


def test_plan_deviation_fix_creates_plan_or_raises_and_reports_error_when_nothing_to_fix(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import BotJobKind, BotResult, GeneratedPlanDraft
    from dandy_ide.domain.console import ConsoleEntryKind
    from dandy_ide.domain.exceptions import (
        InvalidPlanUsageError,
        InvalidSpecificationUsageError,
    )

    class FixPlannerBot(FakeBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.fix_calls: list[dict[str, object]] = []
            self.next_result: BotResult | None = None
            self.next_job_id: str | None = "fix-job-1"
            self._fix_results: dict[str, BotResult] = {}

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
            self.fix_calls.append(
                {
                    "spec_end_state": spec_end_state,
                    "plan_name": plan_name,
                    "task_instructions": task_instructions,
                    "deviation_summary": deviation_summary,
                }
            )
            if self.next_job_id is None:
                return None
            job_id = self.next_job_id
            if self.next_result is not None:
                self._fix_results[job_id] = self.next_result
            return job_id

        def poll(self, job_id: str) -> BotResult | None:
            if job_id in self._fix_results:
                return self._fix_results.pop(job_id)
            return super().poll(job_id)

    class RecordingSoundPlayer:
        def __init__(self) -> None:
            self.events: list[FeedbackEvent] = []

        def play(self, event: FeedbackEvent) -> None:
            self.events.append(event)

    bot = FixPlannerBot()
    sound = RecordingSoundPlayer()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
        sound_player=sound,
    )
    spec = ide.create_spec("Support deterministic retries", name="Retry Spec", mode="full")
    spec.complete_zero_state(["Retry module exists in core/retry.py."])
    ide.add_criterion("Retry jitter uses injectable RNG", spec.id)
    plan = ide.create_plan("Core Retries", "Exponential backoff works", spec_id=spec.id)
    task = ide.create_task("Add retry decorator", plan_id=plan.id)
    deviation = ide.record_deviation("Hardcoded jitter seed to 0 instead of RNG", task_id=task.id)

    # 1. Fixable deviation creates a new fix Plan in the originating Spec.
    bot.next_job_id = "fix-job-1"
    bot.next_result = BotResult(
        success=True,
        kind=BotJobKind.DEVIATION_FIX_PLAN,
        plans=(
            GeneratedPlanDraft(
                name="Fix Retry Jitter RNG",
                planned_state="Retry backoff uses injectable RNG with random default",
                tasks=("Replace hardcoded seed with RNG parameter", "Add jitter spread test"),
            ),
        ),
    )
    ide.inspect_deviation(deviation.id)
    job_id = ide.plan_deviation_fix()
    assert job_id == "fix-job-1"
    assert ide.planning.is_planning_deviation_fix(deviation.id) is True

    # Duplicate request while already in flight raises an error.
    with pytest.raises(InvalidPlanUsageError, match="Already planning"):
        ide.plan_deviation_fix(deviation.id)

    ide.tick(0.05)
    assert ide.planning.is_planning_deviation_fix(deviation.id) is False
    assert len(spec.plans) == 2
    fix_plan = spec.plans[-1]
    assert fix_plan.name == "Fix Retry Jitter RNG"
    assert [t.instructions for t in fix_plan.tasks] == [
        "Replace hardcoded seed with RNG parameter",
        "Add jitter spread test",
    ]
    assert spec.selected_plan_id == fix_plan.id
    assert fix_plan.status == WorkStatus.IN_PROGRESS
    assert "Fix Retry Jitter RNG" in ide.notice
    ide.halt_agent()

    # 2. Bot reports nothing to fix -> emits ERROR feedback, notice, and console error (no new plan).
    bot.next_job_id = "fix-job-2"
    bot.next_result = BotResult(
        success=False,
        kind=BotJobKind.DEVIATION_FIX_PLAN,
        error="Nothing to fix: deviation was informational only.",
    )
    sound.events.clear()
    ide.plan_deviation_fix(deviation.id)
    ide.tick(0.05)
    assert len(spec.plans) == 2
    assert FeedbackEvent.ERROR in sound.events
    assert "Nothing to fix" in ide.notice
    assert any(
        entry.kind == ConsoleEntryKind.ERROR and "Nothing to fix" in entry.message
        for entry in ide.console.console.entries
    )

    # 3. Unavailable planner raises InvalidPlanUsageError synchronously and surfaces error via UI helper.
    bot.next_job_id = None
    with pytest.raises(InvalidPlanUsageError, match="Nothing to fix"):
        ide.plan_deviation_fix(deviation.id)
    sound.events.clear()
    assert ide.plan_inspected_deviation_fix() is None
    assert FeedbackEvent.ERROR in sound.events
    assert "Nothing to fix" in ide.notice

    # 4. Archived spec raises InvalidSpecificationUsageError.
    bot.next_job_id = "fix-job-3"
    ide.set_spec_archived(True, spec.id)
    with pytest.raises(InvalidSpecificationUsageError, match="Restore specification"):
        ide.plan_deviation_fix(deviation.id)


def test_command_palette_frecency_context_prefixes_and_line_jump(tmp_path: Path) -> None:
    from dandy_ide.domain.explorer import GitChangeItem
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository

    app_file = tmp_path / "app.py"
    app_file.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 30)), encoding="utf-8")
    init_file = tmp_path / "__init__.py"
    init_file.write_text("", encoding="utf-8")
    dirty_file = tmp_path / "service.py"
    dirty_file.write_text("VALUE = 1\n", encoding="utf-8")

    state_repo = InMemoryStateRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    ide.explorer.explorer.git_changes.is_git_repo = True
    ide.explorer.explorer.git_changes.items = [
        GitChangeItem(path="service.py", status_code="M", scope="unstaged")
    ]

    # Active spec + archived spec with similar titles -> active spec ranks above archived.
    live_spec = ide.create_spec("Audio mixer polish", name="Audio Polish", mode="full")
    archived_spec = ide.create_spec("Audio mixer legacy", name="Audio Polish Old", mode="full")
    ide.set_spec_archived(True, archived_spec.id)

    ide.open_command_palette()
    ide.palette_set_query("Audio Polish")
    spec_results = [
        item for item in ide.palette.filtered() if item.category == PaletteCategory.SPEC
    ]
    assert spec_results[0].target_id == live_spec.id

    # Settings drop redundant "Setting: " prefix so "theme" prefix-matches Theme cleanly.
    ide.palette_set_query(",theme")
    setting_results = ide.palette.filtered()
    assert setting_results
    assert all(item.category == PaletteCategory.SETTING for item in setting_results)
    assert not setting_results[0].title.startswith("Setting:")

    # Inline `>` prefix scopes to Commands immediately.
    ide.palette_set_query(">git commit")
    cmd_results = ide.palette.filtered()
    assert cmd_results
    assert all(item.category == PaletteCategory.COMMAND for item in cmd_results)
    assert ide.palette.palette.effective_category_filter == PaletteCategory.COMMAND

    # `file:line` opens the file and jumps directly to the requested line.
    ide.palette_set_query("app.py:12")
    assert ide.palette.palette.parsed_query.line_number == 12
    result_text = ide.execute_palette_item()
    assert result_text == "Opened app.py:12"
    assert ide.explorer.explorer.selected_file == str(app_file)
    assert ide.explorer.explorer.selected_viewer_text() == "line_12 = 12"

    # Pure `:line` jumps within the currently open file.
    ide.open_command_palette()
    ide.palette_set_query(":5")
    jump_text = ide.execute_palette_item()
    assert jump_text == "Jumped to line 5"
    assert ide.explorer.explorer.selected_viewer_text() == "line_5 = 5"

    # Frecency persists across workspace reload and bubbles up frequently used items.
    ide.open_command_palette()
    ide.palette_set_query("service.py")
    ide.execute_palette_item()
    ide._flush_state()

    reloaded = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        state_repository=state_repo,
    )
    reloaded.open_command_palette()
    top_ids = [item.id for item in reloaded.palette.filtered()[:5]]
    assert f"file:{dirty_file}" in top_ids
    assert f"file:{init_file}" not in top_ids[:2]

