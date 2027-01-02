from pathlib import Path

import pygame
import pytest

from dandy.domain.guard.guard import GuardEvent
from dandy_ide.application.ide_service import IdeService
from dandy_ide.application.planning.service import PlanningService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult, SentinelResult
from dandy_ide.domain.console import AgentConsole
from dandy_ide.domain.planning import PLAN_APPROVAL_DELAY_SECONDS, SpecKind, WorkStatus, WorkTiming
from dandy_ide.infrastructure.intelligence.guards import (
    EditVerificationGuard,
    ScoutWrapUpGuard,
    ValidatorWrapUpGuard,
)
from dandy_ide.infrastructure.intelligence.prompts.coding_prompts import (
    ide_coding_guidelines_prompt,
)
from dandy_ide.infrastructure.intelligence.prompts.planning_prompts import (
    classify_spec_prompt,
    plans_and_tasks_prompt,
    suggest_criteria_prompt,
)
from dandy_ide.infrastructure.intelligence.prompts.validator_prompts import validator_turn_prompt
from dandy_ide.infrastructure.intelligence.prompts.zero_state_prompts import (
    zero_state_guidelines_prompt,
    zero_state_recon_prompt,
)
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner, NoopCodeRepository
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository
from dandy_ide.infrastructure.system.stats import ProcStatsRepository
from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
from dandy_ide.presentation.input_routing.build import handle_click as handle_spec_click


class _RecordingAgent:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.session_keys: list[str | None] = []
        self.verify_flags: list[bool] = []
        self.pending: dict[str, AgentResult | None] = {}

    def start(
        self,
        prompt: str,
        working_directory: str = '',
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = 'full',
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        verify_on_finish: bool = True,
    ) -> str:
        run_id = f'run-{len(self.prompts) + 1}'
        self.prompts.append(prompt)
        self.session_keys.append(session_key)
        self.verify_flags.append(verify_on_finish)
        self.pending[run_id] = None
        return run_id

    def poll(self, run_id: str) -> AgentResult | None:
        return self.pending.get(run_id)

    def drain_activity(self) -> list[ActivityBeat]:
        return []

    def stop(self) -> None:
        return None

    def steer(self, note: str) -> None:
        return None

    def reset_session(self, session_key: str | None = None) -> None:
        return None

    @property
    def has_pending_workers(self) -> bool:
        return any(result is None for result in self.pending.values())

    def close(self, wait_timeout: float = 2.0) -> None:
        return None


class _RecordingBot(NoopBotRunner):
    def __init__(self) -> None:
        super().__init__(prefix='rec')
        self.pending: dict[str, BotResult | None] = {}
        self.validator_calls: list[dict[str, object]] = []
        self.scout_calls: list[str] = []

    def start_validate_criteria(
        self,
        end_state: str,
        criteria: list[str],
        completed_plans: list[str],
        project_root: str,
        *,
        completed_criteria: list[int] | None = None,
        baseline_checkpoint_sha: str = '',
        zero_state: list[str] | None = None,
        task_summaries: list[str] | None = None,
        sentinel_summaries: list[str] | None = None,
    ) -> str:
        job_id = f'val-{len(self.validator_calls) + 1}'
        self.validator_calls.append(
            {
                'end_state': end_state,
                'criteria': list(criteria),
                'completed_plans': list(completed_plans),
                'baseline_checkpoint_sha': baseline_checkpoint_sha,
                'zero_state': list(zero_state or ()),
                'task_summaries': list(task_summaries or ()),
                'sentinel_summaries': list(sentinel_summaries or ()),
            }
        )
        self.pending[job_id] = None
        return job_id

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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
    ) -> str:
        job_id = f'scout-{len(self.scout_calls) + 1}'
        self.scout_calls.append(f'{plan_name}:{task_instructions}')
        self.pending[job_id] = None
        return job_id

    def poll(self, job_id: str) -> BotResult | None:
        return self.pending.get(job_id)


class _RecordingSentinel:
    def __init__(self) -> None:
        self.pending: dict[str, SentinelResult | None] = {}

    def start_verification(
        self, project_root: str, *, use_snapshot: bool = False, label: str = ''
    ) -> str:
        job_id = f'sent-{len(self.pending) + 1}'
        self.pending[job_id] = None
        return job_id

    def poll(self, job_id: str) -> SentinelResult | None:
        return self.pending.get(job_id)

    def drain_activity(self) -> list[ActivityBeat]:
        return []

    def cancel(self, job_id: str | None = None) -> None:
        return None

    def close(self) -> None:
        return None


def test_prompts_enforce_minimalism_concise_end_state_and_deviation_rubric() -> None:
    classify_text = classify_spec_prompt(snapshot='repo', end_state='Add button').to_str()
    zero_text = (
        zero_state_guidelines_prompt().to_str()
        + '\n'
        + zero_state_recon_prompt(end_state='Add button').to_str()
    )
    criteria_text = suggest_criteria_prompt(
        snapshot='repo',
        end_state='Add button',
        zero_state=['UI'],
        decisions=[],
        existing_criteria=[],
    ).to_str()
    plans_text = plans_and_tasks_prompt(
        snapshot='repo', end_state='Add button', criteria=['Button works'], zero_state=['UI']
    ).to_str()
    coding_text = ide_coding_guidelines_prompt(execution_mode='full').to_str()
    validator_text = validator_turn_prompt(
        snapshot='repo',
        end_state='Add button',
        criteria=['Button works'],
        completed_plans=['Core'],
        zero_state=['panel.py currently renders no button'],
        task_summaries=['[Core] Add button -> Added button in panel.py'],
        sentinel_summaries=['Core: Passed (just smoke)'],
    ).to_str()

    assert '1-2 crisp sentences' in classify_text
    assert '1-2 crisp sentences' in zero_text
    assert '2-6 concise' in zero_text
    assert '2-6 concise' in criteria_text
    assert 'SINGLE focused plan' in plans_text
    assert 'Sentinel' in plans_text
    assert 'Do NOT emit `DEVIATION:`' in coding_text
    assert 'concurrent edits' in coding_text
    assert 'Zero State Baseline (Before Spec)' in validator_text
    assert 'panel.py currently renders no button' in validator_text
    assert 'Passing Sentinel Verification Results' in validator_text
    assert 'Completed Task Summaries' in validator_text
    assert 'Completion Summary' in validator_text


def test_guards_scout_validator_and_scoped_edit_verification() -> None:
    scout_guard = ScoutWrapUpGuard()
    assert (
        scout_guard.observe(
            GuardEvent(
                tool_name='read_file',
                arguments={},
                result_text='ok',
                round_number=5,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is None
    )
    assert (
        scout_guard.observe(
            GuardEvent(
                tool_name='read_file',
                arguments={},
                result_text='ok',
                round_number=6,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is not None
    )

    validator_guard = ValidatorWrapUpGuard()
    assert (
        validator_guard.observe(
            GuardEvent(
                tool_name='git_diff',
                arguments={},
                result_text='ok',
                round_number=5,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is None
    )
    nudge = validator_guard.observe(
        GuardEvent(
            tool_name='git_diff',
            arguments={},
            result_text='ok',
            round_number=6,
            history_token_count=100,
            context_window=1000,
        )
    )
    assert nudge.note is not None
    assert 'Completion Summary' in nudge.note

    edit_guard = EditVerificationGuard(enabled=False)
    edit_guard.observe(
        GuardEvent(
            tool_name='edit_file',
            arguments={},
            result_text='Edited',
            round_number=1,
            history_token_count=100,
            context_window=1000,
        )
    )
    assert edit_guard.on_final_response('done', 1, 100, 1000).note is None

    edit_guard.set_enabled(True)
    edit_guard.observe(
        GuardEvent(
            tool_name='edit_file',
            arguments={},
            result_text='Edited',
            round_number=2,
            history_token_count=100,
            context_window=1000,
        )
    )
    assert edit_guard.on_final_response('done', 2, 100, 1000).note is not None


def test_full_spec_warm_session_delta_prompts_validator_handoff_summary_and_timing(
    tmp_path: Path,
) -> None:
    agent = _RecordingAgent()
    bot = _RecordingBot()
    sentinel = _RecordingSentinel()
    planning = PlanningService(
        agent_runner=agent,
        bot_runner=bot,
        console=AgentConsole(),
        sentinel_runner=sentinel,
        head_sha_provider=lambda: 'deadbeef1234',
    )

    spec = planning.library.create_spec('Add fast caching', name='Fast Cache')
    spec.kind = SpecKind.FULL
    spec.add_criterion('Cache hits cleanly')
    spec.complete_zero_state(['No cache yet'])
    plan1 = spec.add_plan('Cache Core', 'Implement cache')
    task1 = plan1.add_task('Add cache module')
    task2 = plan1.add_task('Add cache tests')
    plan2 = spec.add_plan('Cache Integration', 'Wire cache')
    task3 = plan2.add_task('Hook into service')

    # Initial approval keeps 5s countdown; follow-up approval skips 5s countdown.
    planning.set_plan_status(WorkStatus.APPROVED, plan1.id, project_root=str(tmp_path))
    assert plan1.approval_countdown == PLAN_APPROVAL_DELAY_SECONDS
    planning.set_plan_status(WorkStatus.APPROVED, plan2.id, project_root=str(tmp_path))
    assert plan2.approval_countdown == 0.0

    planning.run_plan(str(tmp_path), plan1.id)
    assert agent.session_keys == [f'spec-{spec.id}']
    assert agent.verify_flags == [False]
    assert 'Specification End State:' in agent.prompts[0]
    assert task2.scouting is False

    # Task 1 completes -> Task 2 runs in same warm spec session with delta prompt & verify_on_finish=True.
    agent.pending['run-1'] = AgentResult(success=True, output='Added cache.py module.')
    planning.poll(str(tmp_path))
    assert task1.timing.completed_at is not None
    assert agent.session_keys == [f'spec-{spec.id}', f'spec-{spec.id}']
    assert agent.verify_flags == [False, True]
    assert 'Continuing Plan: Cache Core' in agent.prompts[1]
    assert 'Specification End State:' not in agent.prompts[1]
    assert 'Do NOT emit `DEVIATION:`' not in agent.prompts[1]

    # Task 2 completes -> Sentinel verifies Plan 1.
    agent.pending['run-2'] = AgentResult(success=True, output='Added unit tests in test_cache.py.')
    planning.poll(str(tmp_path))
    sentinel.pending['sent-1'] = SentinelResult(success=True, summary='Passed (pytest)')
    planning.poll(str(tmp_path))
    assert plan1.status == WorkStatus.COMPLETE
    assert plan1.timing.completed_at is not None

    # Plan 2 starts in same warm spec session -> delta prompt includes Next Plan heading.
    planning.run_plan(str(tmp_path), plan2.id)
    assert agent.session_keys[-1] == f'spec-{spec.id}'
    assert agent.verify_flags[-1] is True
    assert 'Next Plan in this Specification: Cache Integration' in agent.prompts[2]
    assert 'Specification End State:' not in agent.prompts[2]

    # Plan 2 finishes -> Sentinel passes -> Validator receives task summaries & Sentinel summaries.
    agent.pending['run-3'] = AgentResult(success=True, output='Wired cache into service.py.')
    planning.poll(str(tmp_path))
    sentinel.pending['sent-2'] = SentinelResult(success=True, summary='Passed (just smoke)')
    planning.poll(str(tmp_path))
    assert len(bot.validator_calls) == 1
    validator_call = bot.validator_calls[0]
    assert validator_call['zero_state'] == ['No cache yet']
    assert validator_call['sentinel_summaries'] == [
        'Cache Core: Passed (pytest)',
        'Cache Integration: Passed (just smoke)',
    ]
    assert len(validator_call['task_summaries']) == 3  # type: ignore[arg-type]

    # Validator finishes -> Spec is complete with Completion Summary and timing persisted!
    bot.pending['val-1'] = BotResult(
        success=True,
        kind='validate_criteria',
        validated_criteria=(0,),
        reply='Implemented `cache.py`, wired it into `service.py`, and verified with pytest + smoke.',
    )
    planning.poll(str(tmp_path))
    assert spec.status == WorkStatus.COMPLETE
    assert (
        spec.completion_summary
        == 'Implemented `cache.py`, wired it into `service.py`, and verified with pytest + smoke.'
    )
    assert spec.timing.started_at is not None
    assert spec.timing.completed_at is not None
    assert task3.timing.completed_at is not None

    # Persists cleanly across SQLite WAL state repository round-trip.
    db_path = tmp_path / '.dandy' / 'ide' / 'workspace.db'
    repo = SqliteStateRepository(db_path)
    repo.save({'planning': planning.library.to_dict()})
    loaded = repo.load()
    reloaded_spec = loaded['planning']['specifications'][0]
    assert reloaded_spec['completion_summary'] == spec.completion_summary
    assert reloaded_spec['timing']['completed_at'] is not None


def test_quick_spec_captures_completion_summary_and_timing(tmp_path: Path) -> None:
    agent = _RecordingAgent()
    bot = _RecordingBot()
    planning = PlanningService(agent_runner=agent, bot_runner=bot, console=AgentConsole())

    spec = planning.create_spec('Fix typo in README', project_root=str(tmp_path), mode='quick')
    plan = spec.active_plans[0]
    planning.run_plan(str(tmp_path), plan.id)
    assert agent.verify_flags == [True]

    agent.pending['run-1'] = AgentResult(
        success=True, output='Fixed the typo in README.md line 14.'
    )
    planning.poll(str(tmp_path))

    assert spec.status == WorkStatus.COMPLETE
    assert spec.completion_summary == 'Fixed the typo in README.md line 14.'
    assert spec.timing.completed_at is not None


def test_spec_and_plan_ui_toggles_completion_summary_and_timing_sections(tmp_path: Path) -> None:
    pygame.init()
    try:
        service = IdeService(
            project_root=tmp_path,
            stats_repository=ProcStatsRepository(),
            tree_repository=DiskFileTreeRepository(),
            document_repository=FileDocumentRepository(),
            code_repository=NoopCodeRepository(),
            agent_runner=NoopAgentRunner(),
            bot_runner=NoopBotRunner(),
        )
        spec = service.planning.library.create_spec('Add summary card', name='Summary Card')
        spec.add_criterion('Summary displays cleanly')
        spec.complete_zero_state(['Rendered in spec.py'])
        spec.mark_criterion_complete(0, True)
        spec.status = WorkStatus.COMPLETE
        spec.completion_summary = 'Added collapsible **Completion Summary** card at top of Spec.'
        spec.timing = WorkTiming(
            created_at=1_767_020_000.0,
            started_at=1_767_020_010.0,
            completed_at=1_767_020_190.0,
            active_seconds=165.0,
        )
        plan = spec.add_plan('UI Polish', 'Render summary and timing')
        plan.status = WorkStatus.COMPLETE
        plan.timing = WorkTiming(
            created_at=1_767_020_010.0,
            started_at=1_767_020_015.0,
            completed_at=1_767_020_150.0,
            active_seconds=135.0,
        )
        task = plan.add_task('Add completion card and timing drawer')
        task.status = WorkStatus.COMPLETE
        task.timing = WorkTiming(
            created_at=1_767_020_015.0,
            started_at=1_767_020_015.0,
            completed_at=1_767_020_140.0,
            active_seconds=125.0,
        )

        service.select_spec(spec.id)
        service.select_panel('build')
        service.tick(1.0)
        scene = layout((1280, 800), service)
        spec_w = scene['widgets']['build']
        assert 'completion_summary_header' in spec_w
        assert 'completion_summary_box' in spec_w
        assert 'duration_pill' not in spec_w
        assert 'timing_header' in spec_w
        assert 'timing_box' not in spec_w

        # Completion Summary is a standard non-collapsible section; clicking its header keeps it visible.
        handle_spec_click(spec_w['completion_summary_header'].center, spec_w, service)
        scene_after = layout((1280, 800), service)
        assert 'completion_summary_box' in scene_after['widgets']['build']

        # Click TIMING header in Spec panel to expand.
        timing_hdr = scene_after['widgets']['build']['timing_header']
        handle_spec_click(timing_hdr.center, scene_after['widgets']['build'], service)
        assert service.workspace.spec_timing_expanded is True
        scene_expanded = layout((1280, 800), service)
        assert 'timing_box' in scene_expanded['widgets']['build']

        # Toggle PLANS & TASKS dropdown directly above TIMING in Spec panel.
        assert 'plans_header' in scene_expanded['widgets']['build']
        assert 'plans_box' not in scene_expanded['widgets']['build']
        plans_hdr = scene_expanded['widgets']['build']['plans_header']
        assert plans_hdr.bottom < scene_expanded['widgets']['build']['timing_header'].top
        handle_spec_click(plans_hdr.center, scene_expanded['widgets']['build'], service)
        assert service.workspace.spec_plans_expanded is True
        scene_plans_open = layout((1280, 800), service)
        assert 'plans_box' in scene_plans_open['widgets']['build']
        assert (
            scene_plans_open['widgets']['build']['plans_box'].bottom
            < scene_plans_open['widgets']['build']['timing_header'].top
        )
    finally:
        pygame.quit()


def test_zero_state_fused_criteria_skips_redundant_suggest_criteria_call(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.intelligence.bot.extractors import extract_bot_result
    from dandy_ide.infrastructure.intelligence.intel.planning import (
        QuestionDraftIntel,
        ZeroStateIntel,
    )

    extracted = extract_bot_result(
        'zero_state',
        ZeroStateIntel(
            spec_name='Fast Auth',
            end_state='Users sign in with session tokens.',
            facts=['Auth uses SQLite'],
            questions=[],
            criteria=['Users can sign in', 'Invalid passwords fail cleanly'],
        ),
    )
    assert extracted.criteria == ('Users can sign in', 'Invalid passwords fail cleanly')

    extracted_with_questions = extract_bot_result(
        'zero_state',
        ZeroStateIntel(
            spec_name='Fast Auth',
            end_state='Users sign in.',
            facts=['Auth uses SQLite'],
            questions=[QuestionDraftIntel(question='Session TTL?', options=['24h', '7d'])],
            criteria=['Should be ignored until answered'],
        ),
    )
    assert extracted_with_questions.criteria == ()

    class _ZeroStateBot(_RecordingBot):
        def __init__(self) -> None:
            super().__init__()
            self.suggest_calls = 0
            self.plans_calls = 0

        def start_zero_state(
            self,
            end_state: str,
            project_root: str,
            *,
            spec_context: str = '',
            image_paths: tuple[str, ...] = (),
        ) -> str:
            self.pending['zs-1'] = None
            return 'zs-1'

        def start_suggest_criteria(
            self,
            end_state: str,
            zero_state: list[str],
            decisions: list[tuple[str, str]],
            existing_criteria: list[str],
            project_root: str,
            *,
            spec_context: str = '',
            image_paths: tuple[str, ...] = (),
        ) -> str:
            self.suggest_calls += 1
            self.pending[f'sug-{self.suggest_calls}'] = None
            return f'sug-{self.suggest_calls}'

        def start_plans_and_tasks(
            self,
            end_state: str,
            criteria: list[str],
            zero_state: list[str],
            project_root: str,
            *,
            decisions: list[tuple[str, str]] | None = None,
            spec_context: str = '',
            image_paths: tuple[str, ...] = (),
        ) -> str:
            self.plans_calls += 1
            self.pending[f'plans-{self.plans_calls}'] = None
            return f'plans-{self.plans_calls}'

    bot = _ZeroStateBot()
    planning = PlanningService(
        agent_runner=_RecordingAgent(), bot_runner=bot, console=AgentConsole()
    )
    spec = planning.create_spec('Add auth tokens', project_root=str(tmp_path), mode='full')
    bot.pending['zs-1'] = extracted
    summary = planning.poll(str(tmp_path))

    assert spec.zero_state_ready is True
    assert spec.criteria == ['Users can sign in', 'Invalid passwords fail cleanly']
    assert bot.suggest_calls == 0
    assert bot.plans_calls == 0
    assert spec.generating_plans is False
    assert spec.status == WorkStatus.REVIEWING
    assert spec.can_revise is True
    assert spec.can_approve is True
    assert '2 criteria' in (summary.notice or '')
    assert 'Approve' in (summary.notice or '')

    planning.approve_spec(str(tmp_path), spec.id)
    assert bot.plans_calls == 1
    assert spec.generating_plans is True


def test_zero_state_recon_agent_tools_guard_and_task_brief_seeding(tmp_path: Path) -> None:
    from dandy_ide.domain.agent import GeneratedPlanDraft
    from dandy_ide.infrastructure.intelligence.agents import IdeZeroStateAgent
    from dandy_ide.infrastructure.intelligence.bot.extractors import extract_bot_result
    from dandy_ide.infrastructure.intelligence.guards import ZeroStateWrapUpGuard
    from dandy_ide.infrastructure.intelligence.tools.zero_state_tools import (
        build_zero_state_report_tool,
    )

    sample_file = tmp_path / 'service.py'
    sample_file.write_text('def run() -> int:\n    return 1\n', encoding='utf-8')

    # Guard nudges on Scout-like schedule (6, 12, 18) and stops once submit_zero_state succeeds.
    zs_guard = ZeroStateWrapUpGuard()
    assert (
        zs_guard.observe(
            GuardEvent(
                tool_name='read_file',
                arguments={},
                result_text='ok',
                round_number=5,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is None
    )
    assert (
        zs_guard.observe(
            GuardEvent(
                tool_name='read_file',
                arguments={},
                result_text='ok',
                round_number=6,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is not None
    )
    zs_guard.observe(
        GuardEvent(
            tool_name='submit_zero_state',
            arguments={},
            result_text='Zero state recorded (1 fact(s), 2 criteria, 1 file(s) mapped).',
            round_number=7,
            history_token_count=100,
            context_window=1000,
        )
    )
    assert (
        zs_guard.observe(
            GuardEvent(
                tool_name='read_file',
                arguments={},
                result_text='ok',
                round_number=12,
                history_token_count=100,
                context_window=1000,
            )
        ).note
        is None
    )

    # Agent is strictly read-only + submit_zero_state, uncapped tool rounds.
    sink: dict[str, object] = {}
    agent = IdeZeroStateAgent(tmp_path, report_sink=sink)
    try:
        tool_names = {getattr(tool, 'name', '') for tool in agent.tools}
        assert 'read_file' in tool_names
        assert 'search_files' in tool_names
        assert 'submit_zero_state' in tool_names
        assert 'edit_file' not in tool_names
        assert 'write_file' not in tool_names
        assert 'run_command' not in tool_names
        assert agent.max_tool_rounds is None
    finally:
        agent.close()

    # Tool populates report_sink with stamped files and extracts cleanly into BotResult.
    report_tool_cls = build_zero_state_report_tool(tmp_path, sink)
    response = report_tool_cls().handle(
        facts=['service.py exposes run() returning 1'],
        spec_name='Update Service Return',
        end_state='service.py run() returns 2 with unit test coverage.',
        questions=[],
        criteria=['service.py run() returns 2', 'Unit tests verify run() == 2'],
        files=['service.py'],
        suggested_tests=['tests/test_service.py'],
        brief_summary='- service.py:1-2 defines run()',
    )
    assert '1 file(s) mapped' in response
    extracted = extract_bot_result('zero_state', ('Done', sink))
    assert extracted.success is True
    assert extracted.facts == ('service.py exposes run() returning 1',)
    assert extracted.criteria == ('service.py run() returns 2', 'Unit tests verify run() == 2')
    assert len(extracted.scout_files) == 1
    assert extracted.scout_files[0][0] == 'service.py'
    assert extracted.scout_tests == ('tests/test_service.py',)

    # PlanningService seeds TaskBrief from ZeroState recon and attaches it to Task 1 of generated plan.
    class _ZeroAndPlansBot(_RecordingBot):
        def start_zero_state(
            self,
            end_state: str,
            project_root: str,
            *,
            spec_context: str = '',
            image_paths: tuple[str, ...] = (),
        ) -> str:
            self.pending['zs-1'] = None
            return 'zs-1'

        def start_plans_and_tasks(
            self,
            end_state: str,
            criteria: list[str],
            zero_state: list[str],
            project_root: str,
            *,
            decisions: list[tuple[str, str]] | None = None,
            spec_context: str = '',
            image_paths: tuple[str, ...] = (),
        ) -> str:
            self.pending['plans-1'] = None
            return 'plans-1'

    bot = _ZeroAndPlansBot()
    rec_agent = _RecordingAgent()
    planning = PlanningService(agent_runner=rec_agent, bot_runner=bot, console=AgentConsole())
    spec = planning.create_spec(
        'Change service return value', project_root=str(tmp_path), mode='full'
    )
    bot.pending['zs-1'] = extracted
    planning.poll(str(tmp_path))

    planning.generate_plans_and_tasks(str(tmp_path), spec.id)
    bot.pending['plans-1'] = BotResult(
        success=True,
        kind='plans_and_tasks',
        plans=(
            GeneratedPlanDraft(
                name='Service Update',
                planned_state='service.py returns 2',
                tasks=('Update run() in service.py and add test',),
            ),
        ),
    )
    planning.poll(str(tmp_path))

    first_task = spec.active_plans[0].active_tasks[0]
    assert first_task.brief is not None
    assert 'service.py:1-2' in first_task.brief.summary
    assert first_task.brief.suggested_tests == ('tests/test_service.py',)

    planning.run_plan(str(tmp_path), spec.active_plans[0].id)
    assert 'Scout Briefing (Pre-Researched Read-Only Context):' in rec_agent.prompts[0]
    assert 'service.py:1-2' in rec_agent.prompts[0]


def test_project_snapshot_reuses_32kb_agents_md_loader_and_readonly_agents_avoid_duplicate_snapshot(
    tmp_path: Path,
) -> None:
    from dandy.application.coding.agents_md import MAX_AGENTS_MD_BYTES
    from dandy_ide.infrastructure.intelligence.prompts.scout_prompts import scout_task_prompt
    from dandy_ide.infrastructure.project.context import build_project_snapshot

    long_agents_md = '# Guide\n' + ('section detail ' * 300) + '\nTAIL_MARKER_VISIBLE\n'
    assert len(long_agents_md) > 2200
    assert len(long_agents_md.encode('utf-8')) < MAX_AGENTS_MD_BYTES
    (tmp_path / 'AGENTS.md').write_text(long_agents_md, encoding='utf-8')

    snapshot = build_project_snapshot(str(tmp_path))
    assert 'TAIL_MARKER_VISIBLE' in snapshot

    # Read-only agent turn prompts no longer duplicate AGENTS.md or directory tree when snapshot is omitted.
    assert '### AGENTS.md' not in zero_state_recon_prompt(end_state='Fix bug').to_str()
    assert (
        '### AGENTS.md'
        not in scout_task_prompt(
            spec_end_state='Fix bug',
            plan_name='Plan 1',
            planned_state='Fixed',
            task_instructions='Fix it',
        ).to_str()
    )
    assert (
        '### AGENTS.md'
        not in validator_turn_prompt(
            end_state='Fix bug', criteria=['Fixed'], completed_plans=['Plan 1']
        ).to_str()
    )


def test_placeholder_na_plans_are_filtered_and_trigger_criteria_validation(tmp_path: Path) -> None:
    from dandy_ide.domain.console import AgentConsole
    from dandy_ide.infrastructure.intelligence.bot.extractors import extract_bot_result
    from dandy_ide.infrastructure.intelligence.intel.planning import (
        PlanDraftIntel,
        PlansAndTasksIntel,
    )

    na_extracted = extract_bot_result(
        'plans_and_tasks',
        PlansAndTasksIntel(plans=[PlanDraftIntel(name='N/A', planned_state='n/a', tasks=['None'])]),
    )
    assert na_extracted.success is True
    assert na_extracted.plans == ()
    assert na_extracted.already_complete is True

    explicit_done = extract_bot_result(
        'plans_and_tasks', PlansAndTasksIntel(plans=[], already_complete=True)
    )
    assert explicit_done.success is True
    assert explicit_done.plans == ()
    assert explicit_done.already_complete is True

    from pydantic import ValidationError

    with pytest.raises(ValidationError, match='plans must contain at least one concrete plan'):
        PlansAndTasksIntel(plans=[], already_complete=False)
    with pytest.raises(ValidationError):
        PlansAndTasksIntel.model_validate({'already_complete': False})

    class _AlreadyDoneBot(_RecordingBot):
        def __init__(self) -> None:
            super().__init__()
            self.validate_calls = 0

        def start_plans_and_tasks(self, *args, **kwargs) -> str:
            self.pending['plans-1'] = na_extracted
            return 'plans-1'

        def start_validate_criteria(self, *args, **kwargs) -> str:
            self.validate_calls += 1
            self.pending['val-1'] = BotResult(
                success=True,
                kind='validate_criteria',
                validated_criteria=(0,),
                reply='Verified: already implemented in codebase.',
            )
            return 'val-1'

    bot = _AlreadyDoneBot()
    planning = PlanningService(
        agent_runner=_RecordingAgent(), bot_runner=bot, console=AgentConsole()
    )
    spec = planning.create_spec('Already shipped feature', project_root=str(tmp_path), mode='full')
    planning._prep.zero_state_jobs.clear()
    spec.complete_zero_state(['Feature already implemented in app.py'])
    spec.add_criterion('Feature works cleanly')

    planning.generate_plans_and_tasks(str(tmp_path), spec.id)
    planning.poll(str(tmp_path))

    assert spec.plans == []
    assert bot.validate_calls == 1
    assert spec.status == WorkStatus.COMPLETE
    assert 'already implemented' in spec.completion_summary.lower()
    assert spec.can_approve is False
    assert planning._mark_spec_ready_for_approval(spec) is False


def test_approve_spec_generates_chains_multiple_plans_and_auto_runs_validation_followups(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import GeneratedPlanDraft

    class _PipelineBot(NoopBotRunner):
        def __init__(self) -> None:
            super().__init__(prefix='pipe')
            self.pending: dict[str, BotResult | None] = {}
            self.validate_calls = 0

        def poll(self, job_id: str) -> BotResult | None:
            return self.pending.pop(job_id, None)

        def start_plans_and_tasks(self, *args, **kwargs) -> str:
            self.pending['gen-1'] = BotResult(
                success=True,
                kind='plans_and_tasks',
                plans=(
                    GeneratedPlanDraft(
                        name='Plan Alpha',
                        planned_state='Core logic ready',
                        tasks=('Implement alpha',),
                    ),
                    GeneratedPlanDraft(
                        name='Plan Beta', planned_state='Tests passing', tasks=('Add beta tests',)
                    ),
                ),
            )
            return 'gen-1'

        def start_validate_criteria(self, *args, **kwargs) -> str:
            self.validate_calls += 1
            job_id = f'val-{self.validate_calls}'
            if self.validate_calls == 1:
                self.pending[job_id] = BotResult(
                    success=True,
                    kind='validate_criteria',
                    validated_criteria=(0,),
                    plans=(
                        GeneratedPlanDraft(
                            name='Follow-up Gamma',
                            planned_state='Finish remaining criterion',
                            tasks=('Cover edge case',),
                        ),
                    ),
                    reply='Criterion 2 still missing edge case.',
                )
            else:
                self.pending[job_id] = BotResult(
                    success=True,
                    kind='validate_criteria',
                    validated_criteria=(0, 1),
                    reply='All criteria verified.',
                )
            return job_id

    agent = _RecordingAgent()
    bot = _PipelineBot()
    planning = PlanningService(agent_runner=agent, bot_runner=bot, console=AgentConsole())
    spec = planning.create_spec('Full auto pipeline', project_root=str(tmp_path), mode='full')
    planning._prep.zero_state_jobs.clear()
    spec.complete_zero_state(['Fact 1'])
    spec.add_criterion('Core logic works')
    spec.add_criterion('Edge case covered')
    spec.status = WorkStatus.REVIEWING

    planning.approve_spec(str(tmp_path), spec.id)
    assert spec.generating_plans is True

    # Polling finishes plan gen and immediately launches Plan Alpha's task
    planning.poll(str(tmp_path))
    assert len(spec.active_plans) == 2
    assert len(agent.prompts) == 1
    assert spec.active_plans[0].status == WorkStatus.IN_PROGRESS

    # Completing Plan Alpha automatically chains Plan Beta without re-approval
    agent.pending['run-1'] = AgentResult(success=True, output='Alpha done')
    planning.poll(str(tmp_path))
    assert spec.active_plans[0].status == WorkStatus.COMPLETE
    assert len(agent.prompts) == 2
    assert spec.active_plans[1].status == WorkStatus.IN_PROGRESS

    # Completing Plan Beta runs Criteria Validation -> auto-runs Follow-up Gamma
    agent.pending['run-2'] = AgentResult(success=True, output='Beta done')
    planning.poll(str(tmp_path))
    assert bot.validate_calls == 1
    planning.poll(str(tmp_path))
    assert len(spec.active_plans) == 3
    assert len(agent.prompts) == 3
    assert spec.active_plans[2].status == WorkStatus.IN_PROGRESS

    # Completing Follow-up Gamma re-validates and completes Spec
    agent.pending['run-3'] = AgentResult(success=True, output='Gamma done')
    planning.poll(str(tmp_path))
    assert bot.validate_calls == 2
    planning.poll(str(tmp_path))
    assert spec.status == WorkStatus.COMPLETE
    assert spec.all_criteria_complete is True


def test_approve_spec_edge_cases_double_approve_failure_halt_and_archive(tmp_path: Path) -> None:
    class _EdgeBot(_RecordingBot):
        def __init__(self) -> None:
            super().__init__()
            self.plan_gen_calls = 0

        def poll(self, job_id: str) -> BotResult | None:
            return self.pending.pop(job_id, None)

        def start_plans_and_tasks(self, *args, **kwargs) -> str:
            self.plan_gen_calls += 1
            return f'gen-{self.plan_gen_calls}'

    agent = _RecordingAgent()
    bot = _EdgeBot()
    planning = PlanningService(agent_runner=agent, bot_runner=bot, console=AgentConsole())

    spec = planning.create_spec('Resilient approval', project_root=str(tmp_path), mode='full')
    planning._prep.zero_state_jobs.clear()
    spec.complete_zero_state(['Ready'])
    spec.add_criterion('Handles retries cleanly')
    spec.status = WorkStatus.REVIEWING

    # 1. Double-approve while plan generation is in flight does not spawn a duplicate bot job.
    planning.approve_spec(str(tmp_path), spec.id)
    planning.approve_spec(str(tmp_path), spec.id)
    assert bot.plan_gen_calls == 1
    assert spec.generating_plans is True

    # 2. Failed plan generation resets status back to Reviewing and pauses timer so user can retry.
    bot.pending['gen-1'] = BotResult(
        success=False, kind='plans_and_tasks', error='Temporary 503 error'
    )
    planning.poll(str(tmp_path))
    assert spec.generating_plans is False
    assert spec.status == WorkStatus.REVIEWING
    assert spec.can_approve is True
    assert spec.timing.active_since is None

    # 3. Halting while plan generation is in flight cancels generation and returns spec to Reviewing.
    planning.approve_spec(str(tmp_path), spec.id)
    assert bot.plan_gen_calls == 2
    assert spec.generating_plans is True
    assert planning.halt_agent() is True
    assert spec.generating_plans is False
    assert spec.status == WorkStatus.REVIEWING
    assert spec.can_approve is True

    # 4. Archiving a quick spec during approval countdown clears countdown so it never auto-starts.
    quick = planning.create_spec('Quick archived spec', project_root=str(tmp_path), mode='quick')
    assert quick.has_approval_countdown is True
    planning.set_spec_archived(True, quick.id)
    assert quick.archived is True
    assert quick.has_approval_countdown is False
    planning.tick_approvals(10.0, str(tmp_path))
    assert len(agent.prompts) == 0
