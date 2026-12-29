from pathlib import Path
import time

from dandy_ide.application.planning_service import PlanningService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult, SentinelResult
from dandy_ide.domain.console import AgentConsole
from dandy_ide.domain.planning import MAX_SENTINEL_RETRIES, SpecKind, WorkStatus
from tests.fakes import StubAgentRunner, StubBotRunner, StubSentinelRunner


class _FakeAgent(StubAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self.prompts: list[str] = []
        self.pending: dict[str, AgentResult | None] = {}
        self.stopped = 0
        self._seq = 0

    def start(
        self,
        prompt: str,
        working_directory: str = "",
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = "full",
    ) -> str:
        self._seq += 1
        run_id = f"run-{self._seq}"
        self.prompts.append(prompt)
        self.pending[run_id] = None
        return run_id

    def finish(self, run_id: str, *, success: bool = True, output: str = "Done") -> None:
        self.pending[run_id] = AgentResult(success=success, output=output)

    def poll(self, run_id: str) -> AgentResult | None:
        return self.pending.get(run_id)

    def stop(self) -> None:
        self.stopped += 1


class _FakeBot(StubBotRunner):
    def __init__(self) -> None:
        super().__init__()
        self.scout_calls: list[tuple[str, str]] = []
        self.validate_calls: int = 0
        self.cancel_scouts_calls: int = 0
        self.pending: dict[str, BotResult | None] = {}
        self._seq = 0

    def _next_id(self) -> str:
        self._seq += 1
        return f"bot-{self._seq}"

    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_plans_and_tasks(
        self,
        end_state,
        criteria,
        zero_state,
        project_root,
        *,
        decisions=None,
        spec_context: str = "",
    ) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_plan_tasks(
        self,
        end_state,
        plan_name,
        planned_state,
        project_root,
        *,
        decisions=None,
        spec_context: str = "",
    ) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_discover_reply(
        self,
        message,
        history,
        context,
        project_root,
        *,
        chat_id=None,
        ide_snapshot=None,
    ) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_discover_title(self, user_message, assistant_reply, current_title) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_classify_spec(
        self, end_state: str, project_root: str, *, spec_context: str = ""
    ) -> str:
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_validate_criteria(
        self,
        end_state,
        criteria,
        completed_plans,
        project_root,
        *,
        completed_criteria=None,
        baseline_checkpoint_sha: str = "",
    ) -> str:
        self.validate_calls += 1
        jid = self._next_id()
        self.pending[jid] = None
        return jid

    def start_task_scout(
        self,
        spec_end_state: str,
        plan_name: str,
        planned_state: str,
        task_instructions: str,
        project_root: str,
        *,
        zero_state: list[str] | None = None,
        spec_context: str = "",
    ) -> str:
        jid = self._next_id()
        self.scout_calls.append((plan_name, task_instructions))
        self.pending[jid] = None
        return jid

    def finish(self, job_id: str, result: BotResult) -> None:
        self.pending[job_id] = result

    def cancel_scouts(self) -> None:
        self.cancel_scouts_calls += 1

    def poll(self, job_id: str) -> BotResult | None:
        return self.pending.get(job_id)


class _FakeSentinel(StubSentinelRunner):
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool, str]] = []
        self.pending: dict[str, SentinelResult | None] = {}
        self.cancelled = 0
        self.closed = 0
        self._seq = 0

    def start_verification(
        self, project_root: str, *, use_snapshot: bool = False, label: str = ""
    ) -> str:
        self._seq += 1
        jid = f"sent-{self._seq}"
        self.calls.append((project_root, use_snapshot, label))
        self.pending[jid] = None
        return jid

    def finish(self, job_id: str, result: SentinelResult) -> None:
        self.pending[job_id] = result

    def poll(self, job_id: str) -> SentinelResult | None:
        return self.pending.get(job_id)

    def cancel(self, job_id: str | None = None) -> None:
        self.cancelled += 1

    def close(self) -> None:
        self.closed += 1


def _seed_full_spec(planning: PlanningService):
    spec = planning.library.create_spec("Build feature X cleanly", name="Feature X")
    spec.kind = SpecKind.FULL
    spec.add_criterion("All tests pass")
    spec.complete_zero_state(["Core module lives in app.py"])
    return spec


def test_scout_prebriefs_upcoming_task_and_flags_stale_files(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text("x = 1\n", encoding="utf-8")
    stat = target.stat()

    agent = _FakeAgent()
    bot = _FakeBot()
    sentinel = _FakeSentinel()
    planning = PlanningService(
        agent, bot, console=AgentConsole(), sentinel_runner=sentinel
    )
    spec = _seed_full_spec(planning)
    plan = spec.add_plan("Core Plan", "Implement core feature")
    t1 = plan.add_task("Add domain model")
    t2 = plan.add_task("Wire into app.py")
    plan2 = spec.add_plan("Follow-up Plan", "Integrate UI")
    t3 = plan2.add_task("Render changes from app.py")

    planning.set_plan_status(WorkStatus.APPROVED, plan.id, project_root=str(tmp_path))
    assert t1.scouting is True
    assert len(bot.scout_calls) == 1
    scout_job_1 = next(iter(bot.pending))
    bot.finish(
        scout_job_1,
        BotResult(
            success=True,
            kind="task_scout",
            scout_summary="- Edit app.py lines 1-5",
            scout_files=(("app.py", int(stat.st_mtime_ns), int(stat.st_size)),),
            scout_tests=("tests/test_app.py",),
        ),
    )
    planning.poll(str(tmp_path))
    assert t1.scouting is False
    assert t1.brief is not None

    planning.set_plan_status(WorkStatus.APPROVED, plan2.id, project_root=str(tmp_path))
    assert t3.scouting is True
    scout_job_2 = [jid for jid in bot.pending if jid != scout_job_1][0]
    bot.finish(
        scout_job_2,
        BotResult(
            success=True,
            kind="task_scout",
            scout_summary="- Update app.py handler",
            scout_files=(("app.py", int(stat.st_mtime_ns), int(stat.st_size)),),
        ),
    )
    planning.poll(str(tmp_path))
    assert t3.brief is not None

    planning.run_plan(str(tmp_path), plan.id)
    assert "Scout Briefing (Pre-Researched Read-Only Context)" in agent.prompts[0]
    assert "tests/test_app.py" in agent.prompts[0]
    assert "re-read before editing" not in agent.prompts[0]
    assert t2.scouting is False

    time.sleep(0.01)
    target.write_text("x = 2\ny = 3\n", encoding="utf-8")
    agent.finish(t1.run_id or "run-1", success=True)
    planning.poll(str(tmp_path))
    agent.finish(t2.run_id or "run-2", success=True)
    planning.poll(str(tmp_path))
    sentinel_job = next(iter(sentinel.pending))
    sentinel.finish(sentinel_job, SentinelResult(success=True, summary="Passed"))
    planning.poll(str(tmp_path))

    planning.run_plan(str(tmp_path), plan2.id)
    assert "app.py" in agent.prompts[-1]
    assert "re-read before editing" in agent.prompts[-1]


def test_sentinel_verifies_in_snapshot_while_builder_moves_to_next_plan_and_auto_fixes(
    tmp_path: Path,
) -> None:
    agent = _FakeAgent()
    bot = _FakeBot()
    sentinel = _FakeSentinel()
    planning = PlanningService(
        agent, bot, console=AgentConsole(), sentinel_runner=sentinel
    )
    spec = _seed_full_spec(planning)
    plan1 = spec.add_plan("Plan One", "First milestone")
    t1 = plan1.add_task("Implement step one")
    plan2 = spec.add_plan("Plan Two", "Second milestone")
    plan2.add_task("Implement step two")
    plan2.set_status(WorkStatus.APPROVED)
    plan2.approval_countdown = 0.0

    planning.run_plan(str(tmp_path), plan1.id)
    assert t1.run_id is not None
    agent.finish(t1.run_id, success=True)
    planning.poll(str(tmp_path))

    assert plan1.verifying is True
    assert len(sentinel.calls) == 1
    assert sentinel.calls[0][1] is True

    for attempt in range(1, MAX_SENTINEL_RETRIES + 1):
        sent_job = list(sentinel.pending)[-1]
        sentinel.finish(
            sent_job,
            SentinelResult(
                success=False,
                summary=f"pytest failed (attempt {attempt})",
                failure_output=f"AssertionError on attempt {attempt}",
            ),
        )
        planning.poll(str(tmp_path))
        assert plan1.verifying is False
        assert plan1.sentinel_retries == attempt
        assert f"AssertionError on attempt {attempt}" in agent.prompts[-1]
        fix_task = plan1.active_tasks[-1]
        assert fix_task.run_id is not None
        agent.finish(fix_task.run_id, success=True)
        planning.poll(str(tmp_path))
        assert plan1.verifying is True

    final_sent_job = list(sentinel.pending)[-1]
    sentinel.finish(
        final_sent_job,
        SentinelResult(
            success=False,
            summary="pytest failed (attempt 3)",
            failure_output="Still broken",
        ),
    )
    planning.poll(str(tmp_path))
    assert plan1.verifying is False
    assert plan1.status == WorkStatus.ATTENTION
    assert plan1.has_unacknowledged_deviations is True


def test_quick_spec_skips_scout_and_sentinel(tmp_path: Path) -> None:
    agent = _FakeAgent()
    bot = _FakeBot()
    sentinel = _FakeSentinel()
    planning = PlanningService(
        agent,
        bot,
        console=AgentConsole(),
        sentinel_runner=sentinel,
    )

    quick = planning.library.create_spec("Fix tiny typo", name="Quick Fix")
    quick.kind = SpecKind.QUICK
    qplan = quick.add_plan("Quick Fix", "Fix tiny typo")
    qt = qplan.add_task("Fix tiny typo")
    planning.set_plan_status(WorkStatus.APPROVED, qplan.id, project_root=str(tmp_path))
    planning.run_plan(str(tmp_path), qplan.id)
    assert bot.scout_calls == []
    agent.finish(qt.run_id or "run-1", success=True)
    planning.poll(str(tmp_path))
    assert sentinel.calls == []
    assert qplan.status == WorkStatus.COMPLETE


def test_full_spec_always_runs_scout_and_sentinel_without_any_toggle(tmp_path: Path) -> None:
    agent = _FakeAgent()
    bot = _FakeBot()
    sentinel = _FakeSentinel()
    planning = PlanningService(agent, bot, console=AgentConsole(), sentinel_runner=sentinel)

    full = _seed_full_spec(planning)
    fplan = full.add_plan("Full Plan", "Do full work")
    ft = fplan.add_task("Task A")
    fplan.add_task("Task B")
    planning.set_plan_status(WorkStatus.APPROVED, fplan.id, project_root=str(tmp_path))
    assert len(bot.scout_calls) == 1
    planning.run_plan(str(tmp_path), fplan.id)
    agent.finish(ft.run_id or "run-2", success=True)
    planning.poll(str(tmp_path))
    ft2 = fplan.active_tasks[1]
    agent.finish(ft2.run_id or "run-3", success=True)
    planning.poll(str(tmp_path))
    assert len(sentinel.calls) == 1
    assert fplan.verifying is True

    sent_job = list(sentinel.pending)[-1]
    sentinel.finish(sent_job, SentinelResult(success=True, summary="all green"))
    planning.poll(str(tmp_path))
    assert fplan.verifying is False
    assert fplan.status == WorkStatus.COMPLETE
