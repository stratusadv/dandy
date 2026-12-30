from pathlib import Path
from types import SimpleNamespace

from dandy.domain.guard.guard import GuardEvent
from dandy_ide.application.planning_service import PlanningService
from dandy_ide.domain.agent import AgentResult, BotResult, SentinelResult
from dandy_ide.domain.console import AgentConsole
from dandy_ide.domain.planning import SpecKind, WorkStatus
from dandy_ide.infrastructure.intelligence.agent_runner import DandyAgentRunner
from dandy_ide.infrastructure.intelligence.agents.coding_agent import IdeCodingAgent
from dandy_ide.infrastructure.intelligence.agents.scout_agent import IdeScoutAgent
from dandy_ide.infrastructure.intelligence.agents.validator_agent import IdeValidatorAgent
from dandy_ide.infrastructure.intelligence.guards import (
    CodingChurnGuard,
    EditVerificationGuard,
    ScoutWrapUpGuard,
)
from tests.fakes import StubAgentRunner, StubBotRunner, StubSentinelRunner


def test_scout_wrap_up_guard_soft_nudges_without_raising() -> None:
    guard = ScoutWrapUpGuard(nudge_rounds=(8, 14))
    assert (
        guard.observe(
            GuardEvent(
                'read_file', {}, 'ok', round_number=7, history_token_count=100, context_window=1000
            )
        ).note
        is None
    )
    nudge = guard.observe(
        GuardEvent(
            'read_file', {}, 'ok', round_number=8, history_token_count=100, context_window=1000
        )
    )
    assert nudge.note is not None and 'submit_task_brief' in nudge.note
    assert nudge.failure_message is None

    # Same round does not repeat the nudge.
    assert (
        guard.observe(
            GuardEvent(
                'read_file', {}, 'ok', round_number=8, history_token_count=100, context_window=1000
            )
        ).note
        is None
    )

    # Submitting brief silences subsequent milestone nudges.
    guard.observe(
        GuardEvent(
            'submit_task_brief',
            {},
            'Brief recorded (2 file(s)).',
            round_number=9,
            history_token_count=100,
            context_window=1000,
        )
    )
    assert (
        guard.observe(
            GuardEvent(
                'read_file', {}, 'ok', round_number=14, history_token_count=100, context_window=1000
            )
        ).note
        is None
    )


def test_edit_verification_guard_nudges_once_when_unverified() -> None:
    guard = EditVerificationGuard()
    guard.on_turn_start(1, 'Edit foo', 100, 1000)
    guard.observe(GuardEvent('edit_file', {}, 'Applied 1 replacement.', 1, 100, 1000))

    first = guard.on_final_response(SimpleNamespace(text='Done'), 2, 100, 1000)
    assert first.note is not None and 'verification' in first.note.lower()

    # Only reminds once per turn so it can never trap the loop.
    second = guard.on_final_response(SimpleNamespace(text='Still done'), 3, 100, 1000)
    assert second.note is None

    # Running tests clears the mutated flag completely.
    guard.on_turn_start(2, 'Edit bar', 100, 1000)
    guard.observe(GuardEvent('edit_file', {}, 'Applied 1 replacement.', 1, 100, 1000))
    guard.observe(GuardEvent('run_tests', {}, '10 passed', 2, 100, 1000))
    assert guard.on_final_response(SimpleNamespace(text='Verified'), 3, 100, 1000).note is None


def test_ide_agents_configure_tools_guards_and_cache_keys(tmp_path: Path) -> None:
    (tmp_path / 'AGENTS.md').write_text('# Rules\nUse uv run pytest.\n', encoding='utf-8')
    coding = IdeCodingAgent(tmp_path)
    scout = IdeScoutAgent(tmp_path, brief_sink={})
    validator = IdeValidatorAgent(tmp_path, criteria_count=1, verified_sink=[], plan_sink=[])
    try:
        assert coding.bot.llm.config.prompt_cache_key is not None
        assert scout.max_tool_rounds is None
        assert scout.skills == []
        assert validator.skills == []
        assert any(isinstance(g, EditVerificationGuard) for g in coding.guards)
        assert any(isinstance(g, CodingChurnGuard) for g in coding.guards)
        assert any(isinstance(g, ScoutWrapUpGuard) for g in scout.guards)
        for agent in (coding, scout, validator):
            names = {tool.name for tool in (agent.tools or ())}
            assert 'find_files' in names
    finally:
        coding.close()
        scout.close()
        validator.close()


def test_agent_runner_steer_queues_and_drains_live_notes() -> None:
    runner = DandyAgentRunner()
    assert runner._drain_steering() is None
    runner.steer('Keep edits small')
    runner.steer('Add a regression test')
    drained = runner._drain_steering()
    assert drained == '- Keep edits small\n- Add a regression test'
    assert runner._drain_steering() is None


def test_planning_live_steering_obsolete_scout_cancel_cross_plan_and_validator_baseline(
    tmp_path: Path,
) -> None:
    class RecordingAgent(StubAgentRunner):
        def __init__(self) -> None:
            super().__init__()
            self.prompts: list[str] = []
            self.steered: list[str] = []
            self.pending: dict[str, AgentResult | None] = {}

        def start(
            self,
            prompt: str,
            working_directory: str = '',
            yolo: bool = True,
            session_key: str | None = None,
            execution_mode: str = 'full',
        ) -> str:
            run_id = f'run-{len(self.prompts) + 1}'
            self.prompts.append(prompt)
            self.pending[run_id] = None
            return run_id

        def poll(self, run_id: str) -> AgentResult | None:
            return self.pending.get(run_id)

        def steer(self, note: str) -> None:
            self.steered.append(note)

    class RecordingBot(StubBotRunner):
        def __init__(self) -> None:
            super().__init__()
            self.scout_cancels = 0
            self.validator_baselines: list[str] = []
            self.jobs: dict[str, BotResult | None] = {}

        def start_task_scout(
            self,
            spec_end_state: str,
            plan_name: str,
            planned_state: str,
            task_instructions: str,
            project_root: str,
            *,
            zero_state: list[str] | None = None,
            spec_context: str = '',
        ) -> str:
            jid = f'scout-{len(self.jobs) + 1}'
            self.jobs[jid] = None
            return jid

        def cancel_scouts(self) -> None:
            self.scout_cancels += 1

        def start_validate_criteria(
            self,
            end_state: str,
            criteria: list[str],
            completed_plans: list[str],
            project_root: str,
            *,
            completed_criteria: list[int] | None = None,
            baseline_checkpoint_sha: str = '',
        ) -> str:
            self.validator_baselines.append(baseline_checkpoint_sha)
            return 'val-1'

        def poll(self, job_id: str) -> BotResult | None:
            return self.jobs.get(job_id)

    class RecordingSentinel(StubSentinelRunner):
        def __init__(self) -> None:
            self.results: dict[str, SentinelResult | None] = {}

        def start_verification(
            self, project_root: str, *, use_snapshot: bool = False, label: str = ''
        ) -> str:
            jid = f'sent-{len(self.results) + 1}'
            self.results[jid] = None
            return jid

        def poll(self, job_id: str) -> SentinelResult | None:
            return self.results.get(job_id)

    agent = RecordingAgent()
    bot = RecordingBot()
    sentinel = RecordingSentinel()
    planning = PlanningService(
        agent_runner=agent,
        bot_runner=bot,
        console=AgentConsole(),
        sentinel_runner=sentinel,
        head_sha_provider=lambda: 'abc123def456',
    )

    spec = planning.library.create_spec('Ship feature cleanly', name='Feature')
    spec.kind = SpecKind.FULL
    spec.add_criterion('Everything passes')
    spec.complete_zero_state(['Repo uses pytest'])
    plan1 = spec.add_plan('Plan 1', 'First layer')
    task1 = plan1.add_task('Build domain model')
    task2 = plan1.add_task('Wire service')
    plan2 = spec.add_plan('Plan 2', 'Second layer')
    plan2.add_task('Integrate UI')
    plan2.set_status(WorkStatus.APPROVED)

    planning.run_plan(str(tmp_path), plan1.id)
    assert len(bot.jobs) == 1  # Scout started for upcoming approved plan2

    # Live steering forwards immediately to the running agent.
    planning.steer_plan('Use frozen dataclasses', plan1.id)
    assert agent.steered == ['Use frozen dataclasses']

    # Finishing task1 advances to task2 in the same warm spec session.
    agent.pending['run-1'] = AgentResult(success=True, output='Done 1')
    planning.poll(str(tmp_path))
    assert task2.status == WorkStatus.IN_PROGRESS

    # Finish task2 -> triggers Sentinel -> Sentinel fails with commands_run -> auto-fix includes commands.
    agent.pending['run-2'] = AgentResult(success=True, output='Done 2')
    planning.poll(str(tmp_path))
    sentinel.results['sent-1'] = SentinelResult(
        success=False,
        summary='pytest failed',
        failure_output='AssertionError in test_model.py',
        commands_run=('uv run pytest tests/test_model.py',),
    )
    planning.poll(str(tmp_path))
    assert 'uv run pytest tests/test_model.py' in agent.prompts[-1]

    # Complete fix task & pass Sentinel -> plan1 completes.
    agent.pending['run-3'] = AgentResult(success=True, output='Fixed')
    planning.poll(str(tmp_path))
    sentinel.results['sent-2'] = SentinelResult(success=True, summary='All green')
    planning.poll(str(tmp_path))
    assert plan1.status == WorkStatus.COMPLETE

    # Starting Plan 2 while its scout is still in-flight cancels the obsolete scout and sends a warm delta prompt.
    planning.run_plan(str(tmp_path), plan2.id)
    assert bot.scout_cancels == 1
    assert 'Next Plan in this Specification: Plan 2' in agent.prompts[-1]
    assert 'Specification End State:' not in agent.prompts[-1]

    # Finish Plan 2 & pass Sentinel -> triggers Validator with baseline checkpoint SHA!
    agent.pending['run-4'] = AgentResult(success=True, output='UI wired')
    planning.poll(str(tmp_path))
    sentinel.results['sent-3'] = SentinelResult(success=True, summary='All green')
    planning.poll(str(tmp_path))
    assert bot.validator_baselines == ['abc123def456']


def test_coding_churn_guard_nudges_without_hard_stopping() -> None:
    guard = CodingChurnGuard(
        same_file_edit_threshold=3,
        same_file_edit_step=2,
        consecutive_failure_threshold=2,
    )
    guard.on_turn_start(1, 'Edit AGENTS.md', 100, 1000)

    # Productive multi-file work never triggers a round-count nudge even after many rounds.
    for round_index in range(1, 30):
        outcome = guard.observe(
            GuardEvent(
                'edit_file',
                {'file_path': f'src/file_{round_index}.py'},
                'Applied 1 replacement(s).',
                round_index,
                100,
                1000,
            )
        )
        assert outcome.note is None
        assert outcome.failure_message is None

    # Same-file micro-edit churn triggers advisory note at threshold (never failure_message).
    for round_index in (30, 31):
        outcome = guard.observe(
            GuardEvent(
                'edit_file',
                {'file_path': 'AGENTS.md'},
                'Applied 1 replacement(s).',
                round_index,
                100,
                1000,
            )
        )
        assert outcome.note is None
        assert outcome.failure_message is None

    third_edit = guard.observe(
        GuardEvent(
            'edit_file', {'file_path': 'AGENTS.md'}, 'Applied 1 replacement(s).', 32, 100, 1000
        )
    )
    assert third_edit.note is not None and '3 times' in third_edit.note
    assert third_edit.failure_message is None

    # Piped test failure (Exit code: 0 with FAILED/OperationalError in stdout) counts as failure.
    first_fail = guard.observe(
        GuardEvent(
            'run_command',
            {'command': 'pytest | tail -5'},
            'Exit code: 0\ndjango.db.utils.OperationalError: no such table\nFAILED tests/test_x.py',
            33,
            100,
            1000,
        )
    )
    assert first_fail.note is None

    second_fail = guard.observe(
        GuardEvent(
            'run_command',
            {'command': 'pytest --create-db | tail -5'},
            'Exit code: 0\nFAILED tests/test_x.py',
            34,
            100,
            1000,
        )
    )
    assert second_fail.note is not None
    assert '2 verification command(s) failed' in second_fail.note
    assert second_fail.failure_message is None

    # Passing command resets consecutive failure counter.
    passing = guard.observe(
        GuardEvent(
            'run_command',
            {'command': 'pytest tests/test_ok.py'},
            'Exit code: 0\n4 passed',
            35,
            100,
            1000,
        )
    )
    assert passing.note is None
    after_pass_fail = guard.observe(
        GuardEvent('run_command', {'command': 'pytest'}, 'Exit code: 1\nFAILED', 36, 100, 1000)
    )
    assert after_pass_fail.note is None


def test_quick_and_full_spec_prompts_encode_batching_and_scope_discipline() -> None:
    from dandy_ide.application.planning_task_prompt import build_task_prompt
    from dandy_ide.domain.planning.specification import Specification
    from dandy_ide.infrastructure.intelligence.prompts.discover_prompts import DISCOVER_GUIDELINES
    from dandy_ide.infrastructure.intelligence.prompts.planning_prompts import (
        plans_and_tasks_prompt,
    )

    quick_spec = Specification.create('Keep baselines local', kind=SpecKind.QUICK)
    quick_plan = quick_spec.add_plan('Quick plan', 'Baselines ignored')
    quick_task = quick_plan.add_task('Ignore visual baselines')
    quick_prompt = build_task_prompt(quick_spec, quick_plan, quick_task, '/tmp/project')
    assert 'batched verification commands' in quick_prompt
    assert '/tmp' in quick_prompt
    assert 'pre-existing failures in untouched test files' in quick_prompt

    full_spec = Specification.create('Shrink AGENTS.md', kind=SpecKind.FULL)
    full_spec.add_criterion('AGENTS.md is under 32KB')
    full_spec.complete_zero_state(['AGENTS.md is 45KB'])
    full_plan = full_spec.add_plan('Compress AGENTS.md', 'Under 32KB')
    full_task = full_plan.add_task('Rewrite AGENTS.md concisely')
    full_prompt = build_task_prompt(full_spec, full_plan, full_task, '/tmp/project')
    assert 'docs-only tasks' in full_prompt
    assert 'micro-edits' in full_prompt

    assert any('never list slow or unrelated' in rule for rule in DISCOVER_GUIDELINES)
    rendered_plan_prompt = plans_and_tasks_prompt(
        snapshot='repo',
        end_state='Shrink AGENTS.md',
        criteria=['Under 32KB'],
        zero_state=['AGENTS.md is 45KB'],
    ).to_str()
    assert 'single-file rewrite' in rendered_plan_prompt
    assert 'audit or scratch-ledger plan' in rendered_plan_prompt
