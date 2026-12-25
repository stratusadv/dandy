from pathlib import Path

from dandy_ide.application.ide_service import (
    GIT_STATUS_POLL_WAKE_SECONDS,
    IdeService,
)
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_UNSTAGED,
    EXPLORE_MODE_CHANGES,
    FileNode,
    GitChangeItem,
    GitStatusResult,
)
from dandy_ide.domain.ports import StatusWorker
from dandy_ide.domain.workspace import SystemStats
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
    StubStatusWorker,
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
    def load(self, path: str) -> str:
        return "print('hello')\n"


class FakeAgentRunner(StubAgentRunner):
    def start(
        self,
        prompt: str,
        working_directory: str = "",
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = "full",
    ) -> str:
        return "run-1"


class FakeBotRunner(StubBotRunner):
    def start_discover_title(
        self, user_message: str, assistant_reply: str, current_title: str
    ) -> str:
        return "dt-1"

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
        return "d-1"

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
        return "vc-1"

    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        return "z-1"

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
        return "pt-1"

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
        return "t-1"


class FakeStatusWorker(StubStatusWorker):
    def __init__(self) -> None:
        self._pending = False
        self.triggered_roots: list[str] = []
        self.queued_results: list[GitStatusResult] = []

    @property
    def pending(self) -> bool:
        return self._pending

    @pending.setter
    def pending(self, value: bool) -> None:
        self._pending = value

    def trigger(self, root: str | Path) -> None:
        self.triggered_roots.append(str(root))
        self._pending = True

    def collect(self) -> list[GitStatusResult]:
        results = list(self.queued_results)
        self.queued_results.clear()
        return results


def _make_ide(tmp_path: Path) -> tuple[IdeService, FakeStatusWorker]:
    worker = FakeStatusWorker()
    assert isinstance(worker, StatusWorker)
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        status_worker=worker,
    )
    return ide, worker


def test_poll_applies_newer_sequence_and_discards_older_out_of_order(
    tmp_path: Path,
) -> None:
    ide, worker = _make_ide(tmp_path)
    root = ide.project.root

    newer_change = GitChangeItem(
        path="app.py", status_code="M", scope=CHANGE_SCOPE_UNSTAGED
    )
    older_change = GitChangeItem(
        path="README.md", status_code="M", scope=CHANGE_SCOPE_UNSTAGED
    )
    newest_change = GitChangeItem(
        path="newer.py", status_code="A", scope=CHANGE_SCOPE_UNSTAGED
    )

    worker.queued_results.extend(
        [
            GitStatusResult(
                sequence=2,
                timestamp=10.0,
                changes=(newer_change,),
                root=root,
                is_git_repo=True,
            ),
            GitStatusResult(
                sequence=1,
                timestamp=9.0,
                changes=(older_change,),
                root=root,
                is_git_repo=True,
            ),
        ]
    )

    ide.poll(now=11.0)
    assert [item.path for item in ide.explorer.explorer.git_changes.items] == ["app.py"]

    worker.queued_results.append(
        GitStatusResult(
            sequence=2,
            timestamp=12.0,
            changes=(older_change,),
            root=root,
            is_git_repo=True,
        )
    )
    ide.poll(now=12.0)
    assert [item.path for item in ide.explorer.explorer.git_changes.items] == ["app.py"]

    worker.queued_results.append(
        GitStatusResult(
            sequence=3,
            timestamp=13.0,
            changes=(newest_change,),
            root=root,
            is_git_repo=True,
        )
    )
    ide.poll(now=13.0)
    assert [item.path for item in ide.explorer.explorer.git_changes.items] == [
        "newer.py"
    ]


def test_poll_ignores_results_for_other_project_root(tmp_path: Path) -> None:
    ide, worker = _make_ide(tmp_path)
    root = ide.project.root

    current_item = GitChangeItem(
        path="app.py", status_code="M", scope=CHANGE_SCOPE_UNSTAGED
    )
    stale_item = GitChangeItem(
        path="other.py", status_code="M", scope=CHANGE_SCOPE_UNSTAGED
    )

    worker.queued_results.append(
        GitStatusResult(
            sequence=1,
            timestamp=1.0,
            changes=(current_item,),
            root=root,
            is_git_repo=True,
        )
    )
    ide.poll(now=1.0)
    assert [item.path for item in ide.explorer.explorer.git_changes.items] == ["app.py"]

    worker.queued_results.append(
        GitStatusResult(
            sequence=2,
            timestamp=2.0,
            changes=(stale_item,),
            root=str(tmp_path / "other-project"),
            is_git_repo=True,
        )
    )
    ide.poll(now=2.0)
    assert [item.path for item in ide.explorer.explorer.git_changes.items] == ["app.py"]


def test_trigger_git_refresh_skips_while_worker_pending(tmp_path: Path) -> None:
    ide, worker = _make_ide(tmp_path)

    ide.trigger_git_refresh()
    assert worker.triggered_roots == [ide.project.root]
    assert worker.pending is True

    ide.trigger_git_refresh()
    assert worker.triggered_roots == [ide.project.root]

    worker.pending = False
    ide.trigger_git_refresh()
    assert worker.triggered_roots == [ide.project.root, ide.project.root]


def test_manual_refresh_announces_once_while_background_poll_stays_silent(
    tmp_path: Path,
) -> None:
    ide, worker = _make_ide(tmp_path)
    ide.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
    root = ide.project.root
    item = GitChangeItem(path="app.py", status_code="M", scope=CHANGE_SCOPE_UNSTAGED)

    ide.trigger_git_refresh()
    worker.pending = False
    worker.queued_results.append(
        GitStatusResult(
            sequence=1,
            timestamp=1.0,
            changes=(item,),
            root=root,
            is_git_repo=True,
        )
    )
    ide.poll(now=1.0)
    assert ide.notice == ""

    ide.explorer_refresh_git_changes(notify=True)
    assert ide.notice == "Refreshing git status"
    worker.pending = False
    worker.queued_results.append(
        GitStatusResult(
            sequence=2,
            timestamp=2.0,
            changes=(item,),
            root=root,
            is_git_repo=True,
        )
    )
    ide.poll(now=2.0)
    assert ide.notice == "Refreshed git status (1 change)"


def test_next_idle_wake_seconds_caps_delay_while_status_worker_pending(
    tmp_path: Path,
) -> None:
    ide, worker = _make_ide(tmp_path)
    worker.pending = True
    assert ide.next_idle_wake_seconds() <= GIT_STATUS_POLL_WAKE_SECONDS


def test_discover_spec_handoff_carries_context_source_chat_and_seeded_task_brief(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import GeneratedSpecDraft
    from dandy_ide.domain.planning import Specification

    target_file = tmp_path / "app.py"
    target_file.write_text("VALUE = 1\n", encoding="utf-8")

    class RecordingBotRunner(FakeBotRunner):
        def __init__(self) -> None:
            self.jobs: dict[str, BotResult] = {}
            self.seen_contexts: list[tuple[str, str]] = []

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
            job_id = f"disc-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="discover",
                reply="Created the quick spec with our agreed fix.",
                specs=(
                    GeneratedSpecDraft(
                        end_state="Update VALUE constant in app.py to 42.",
                        name="Update App Value",
                        mode="quick",
                        context="Root cause: VALUE was left at 1 in app.py:1. Change it to 42.",
                        files=("app.py", "../outside.py"),
                        suggested_tests=("tests/test_app.py",),
                    ),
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
            self.seen_contexts.append(("plans_and_tasks", spec_context))
            return "pt-1"

        def poll(self, job_id: str) -> BotResult | None:
            return self.jobs.pop(job_id, None)

    bot = RecordingBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=FakeAgentRunner(),
        bot_runner=bot,
    )
    chat = ide.create_discover_chat("Fix app constant")
    ide.send_discover_message("Make a quick spec for changing VALUE to 42")
    ide.tick(0.25)

    spec = ide.planning.library.selected_spec
    assert spec is not None
    assert spec.is_quick is True
    assert spec.name == "Update App Value"
    assert "VALUE was left at 1" in spec.context
    assert spec.source_chat_id == chat.id

    plan = spec.active_plans[0]
    task = plan.active_tasks[0]
    assert task.brief is not None
    assert [rel for rel, _, _ in task.brief.file_stamps] == ["app.py"]
    assert task.brief.suggested_tests == ("tests/test_app.py",)

    prompt_fresh = ide.planning._build_task_prompt(spec, plan, task, str(tmp_path))
    assert "Discovery Context (Agreed Approach & Findings):" in prompt_fresh
    assert "VALUE was left at 1" in prompt_fresh
    assert "Suggested targeted tests:" in prompt_fresh
    assert "tests/test_app.py" in prompt_fresh
    assert "re-read before editing" not in prompt_fresh

    target_file.write_text("VALUE = 2 # edited concurrently\n", encoding="utf-8")
    prompt_stale = ide.planning._build_task_prompt(spec, plan, task, str(tmp_path))
    assert "re-read before editing" in prompt_stale
    assert "- app.py" in prompt_stale

    ide.select_panel("spec")
    assert ide.open_spec_source_chat(spec.id) is True
    assert ide.workspace.active_panel == "discover"
    assert ide.discover.library.selected_chat is not None
    assert ide.discover.library.selected_chat.id == chat.id

    restored = Specification.from_dict(spec.to_dict())
    assert restored.context == spec.context
    assert restored.source_chat_id == chat.id

    full_spec = ide.planning.create_spec(
        "Add metrics endpoint",
        str(tmp_path),
        name="Metrics Endpoint",
        mode="full",
        context="Expose /metrics using Prometheus text format.",
        source_chat_id=chat.id,
        initial_zero_state=["HTTP router lives in server.py."],
    )
    assert full_spec.zero_state_ready is True
    assert full_spec.zero_state == ["HTTP router lives in server.py."]
    ide.add_criterion("GET /metrics returns 200", full_spec.id)
    ide.generate_plans_and_tasks(full_spec.id)
    assert bot.seen_contexts == [
        ("plans_and_tasks", "Expose /metrics using Prometheus text format.")
    ]


def test_quick_spec_with_discover_criteria_and_question_completes_without_validator(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import GeneratedQuestionDraft, GeneratedSpecDraft
    from dandy_ide.domain.planning import PLAN_APPROVAL_DELAY_SECONDS, WorkStatus

    class CompletingAgentRunner(FakeAgentRunner):
        def __init__(self) -> None:
            self.runs: dict[str, AgentResult] = {}

        def start(
            self,
            prompt: str,
            working_directory: str = "",
            yolo: bool = True,
            session_key: str | None = None,
            execution_mode: str = "full",
        ) -> str:
            run_id = f"run-{len(self.runs) + 1}"
            self.runs[run_id] = AgentResult(success=True, output="Done.")
            return run_id

        def poll(self, run_id: str) -> AgentResult | None:
            return self.runs.pop(run_id, None)

    class TriageQuickBotRunner(FakeBotRunner):
        def __init__(self) -> None:
            self.jobs: dict[str, BotResult] = {}
            self.validator_calls = 0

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
            job_id = f"disc-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="discover",
                reply="Drafted spec.",
                specs=(
                    GeneratedSpecDraft(
                        end_state="Show run_tests as a shell entry in Agent Console.",
                        criteria=(
                            "run_tests appears with SHELL badge",
                            "Existing tool badges unchanged",
                        ),
                    ),
                ),
            )
            return job_id

        def start_classify_spec(
            self, end_state: str, project_root: str, *, spec_context: str = ""
        ) -> str:
            job_id = f"cls-{len(self.jobs) + 1}"
            self.jobs[job_id] = BotResult(
                success=True,
                kind="classify_spec",
                is_quick=True,
                spec_name="Show run_tests as shell entry",
                end_state=end_state,
                classification_reason="Single-function mapping tweak.",
                questions=(
                    GeneratedQuestionDraft(
                        question="Should run_tests also count under Tools filter?",
                        context="Console filter tabs map ConsoleEntryKind values.",
                        options=("Yes, keep under Tools", "No, System only"),
                    ),
                ),
            )
            return job_id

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
            self.validator_calls += 1
            return "vc-unexpected"

        def poll(self, job_id: str) -> BotResult | None:
            return self.jobs.pop(job_id, None)

    bot = TriageQuickBotRunner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=FakeTreeRepo(),
        document_repository=FakeDocRepo(),
        agent_runner=CompletingAgentRunner(),
        bot_runner=bot,
    )
    ide.create_discover_chat("Console entry kind")
    ide.send_discover_message("Create a quick spec for run_tests")
    ide.tick(0.25)
    ide.tick(0.25)

    spec = ide.planning.library.selected_spec
    assert spec is not None
    assert spec.is_quick is True
    assert len(spec.criteria) == 2
    assert spec.pending_quick_approval is True
    assert len(spec.unanswered_questions) == 1

    question = spec.unanswered_questions[0]
    ide.answer_spec_question(question.id, "Yes, keep under Tools", spec_id=spec.id)
    assert len(spec.active_plans) == 1
    assert spec.active_plans[0].status == WorkStatus.APPROVED

    ide.tick(PLAN_APPROVAL_DELAY_SECONDS + 0.5)
    ide.tick(0.25)

    plan = spec.active_plans[0]
    assert plan.active_tasks[0].status == WorkStatus.COMPLETE
    assert plan.status == WorkStatus.COMPLETE
    assert spec.status == WorkStatus.COMPLETE
    assert spec.validating_criteria is False
    assert bot.validator_calls == 0
