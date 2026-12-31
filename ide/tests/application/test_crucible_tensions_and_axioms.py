from __future__ import annotations

from pathlib import Path
from typing import Any

import pygame
import pytest
from mcp.client import Client

from dandy_ide.application.discover_workspace_bridge import build_discover_ide_snapshot
from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import BotJobKind, BotResult, GeneratedTensionDraft
from dandy_ide.domain.planning import (
    TENSION_KIND_CONTRADICTION,
    TENSION_RESOLUTION_ADOPTED,
    TENSION_RESOLUTION_COUNTERED,
)
from dandy_ide.domain.explorer import FileNode
from dandy_ide.domain.settings import WorkspaceSettings
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.intelligence.prompts.discover_prompts import (
    discover_guidelines_prompt,
)
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository
from dandy_ide.presentation.mcp_server import build_server
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=0.25, processor_percent=5.0, network=0.0)


class _FakeTreeRepo:
    def build_tree(self, root: str, *, expanded_paths: frozenset[str] = frozenset()) -> FileNode:
        _ = expanded_paths
        return FileNode(name=Path(root).name or 'root', path=root, is_dir=True, children=[])

    def list_files(self, root: str) -> tuple[str, ...]:
        return ()

    def list_root(self, root: str) -> list[FileNode]:
        return []

    def list_children(self, path: str) -> list[FileNode]:
        return []


class _FakeDocumentRepo:
    def read_text(self, path: str) -> str:
        return ''

    def write_text(self, path: str, content: str) -> None:
        return None


class _CrucibleFakeBotRunner(NoopBotRunner):
    def __init__(self) -> None:
        super().__init__()
        self.results: dict[str, BotResult] = {}
        self.tension_calls: list[dict[str, Any]] = []
        self.discover_calls: list[dict[str, Any]] = []
        self.plan_calls: list[dict[str, Any]] = []
        self._counter = 0

    def _next_id(self, prefix: str) -> str:
        self._counter += 1
        return f'{prefix}-{self._counter}'

    def start_zero_state(
        self,
        end_state: str,
        project_root: str,
        *,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str:
        job_id = self._next_id('zero')
        self.results[job_id] = BotResult(
            success=True,
            kind=BotJobKind.ZERO_STATE,
            facts=('Existing service holds state in memory.',),
            criteria=('Keep persistence lossless.',),
        )
        return job_id

    def start_spec_tensions(
        self,
        end_state: str,
        zero_state: list[str],
        project_root: str,
        *,
        spec_context: str = '',
        axioms: list[str] | None = None,
        recent_specs: list[str] | None = None,
        challenge_level: str = 'balanced',
        image_paths: tuple[str, ...] = (),
    ) -> str | None:
        job_id = self._next_id('tension')
        self.tension_calls.append(
            {
                'end_state': end_state,
                'zero_state': list(zero_state),
                'spec_context': spec_context,
                'axioms': list(axioms or ()),
                'recent_specs': list(recent_specs or ()),
                'challenge_level': challenge_level,
            }
        )
        self.results[job_id] = BotResult(
            success=True,
            kind=BotJobKind.SPEC_TENSIONS,
            tensions=(
                GeneratedTensionDraft(
                    kind=TENSION_KIND_CONTRADICTION,
                    claim='A read proxy duplicates in-memory state already held by IdeService.',
                    evidence=('ide://file/ide/dandy_ide/application/ide_service.py',),
                    proposed_end_state='Debounce SQLite flushes instead of adding a read cache.',
                    proposed_criteria=('Measure flush duration in diagnostics.',),
                ),
            ),
        )
        return job_id

    def start_discover_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str = '',
        ide_snapshot: dict[str, Any] | None = None,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        challenge_level: str = 'balanced',
    ) -> str:
        job_id = self._next_id('discover')
        self.discover_calls.append(
            {
                'message': message,
                'context': context,
                'ide_snapshot': ide_snapshot,
                'challenge_level': challenge_level,
            }
        )
        self.results[job_id] = BotResult(
            success=True, kind=BotJobKind.DISCOVER, reply='Let us examine that assumption directly.'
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
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str:
        job_id = self._next_id('plans')
        self.plan_calls.append({'end_state': end_state, 'spec_context': spec_context})
        return job_id

    def poll(self, job_id: str) -> BotResult | None:
        return self.results.pop(job_id, None)


def _make_ide(
    tmp_path: Path, *, bot: _CrucibleFakeBotRunner | None = None, db_path: Path | None = None
) -> tuple[IdeService, _CrucibleFakeBotRunner]:
    runner = bot or _CrucibleFakeBotRunner()
    state_repo = SqliteStateRepository(db_path) if db_path is not None else None
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(),
        document_repository=_FakeDocumentRepo(),
        agent_runner=NoopAgentRunner(),
        bot_runner=runner,
        state_repository=state_repo,
    )
    return ide, runner


def test_challenge_level_setting_is_segmented_and_modulates_discover_prompt() -> None:
    settings = WorkspaceSettings()
    assert settings.challenge_level == 'balanced'
    assert settings.is_segmented_choice('intelligence.challenge_level') is True

    off_text = discover_guidelines_prompt(challenge_level='off').to_str()
    balanced_text = discover_guidelines_prompt(challenge_level='balanced').to_str()
    relentless_text = discover_guidelines_prompt(challenge_level='relentless').to_str()

    assert 'Challenge Level' not in off_text
    assert 'Challenge Level (Balanced)' in balanced_text
    assert 'Challenge Level (Relentless)' in relentless_text

    settings.challenge_level = 'relentless'
    assert settings.challenge_level == 'relentless'
    settings.challenge_level = 'invalid'
    assert settings.challenge_level == 'balanced'


def test_crucible_auto_runs_on_full_spec_and_skips_when_off_or_quick(tmp_path: Path) -> None:
    ide, bot = _make_ide(tmp_path)
    spec = ide.create_spec('Add read cache proxy', name='Cache Proxy', mode='full')
    ide.tick(0.05)  # Zero State finishes -> Crucible runs & finishes
    assert spec.zero_state_ready is True
    assert len(bot.tension_calls) == 1
    assert bot.tension_calls[0]['challenge_level'] == 'balanced'
    assert spec.checking_tensions is False
    assert spec.open_tension_count == 1
    assert spec.can_approve is True  # Non-blocking!

    # Challenge level 'off' skips Crucible automatically
    ide.settings.challenge_level = 'off'
    spec_off = ide.create_spec('Add health endpoint', name='Health', mode='full')
    ide.tick(0.05)
    assert spec_off.zero_state_ready is True
    assert spec_off.checking_tensions is False
    assert len(bot.tension_calls) == 1

    # Quick spec skips Crucible even when relentless
    ide.settings.challenge_level = 'relentless'
    quick_spec = ide.create_spec('Fix typo in README', name='Typo', mode='quick')
    ide.tick(0.05)
    assert quick_spec.is_quick is True
    assert len(bot.tension_calls) == 1


def test_adopt_counter_axiom_spar_and_sqlite_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / 'workspace.db'
    ide, bot = _make_ide(tmp_path, db_path=db_path)

    spec = ide.create_spec('Add read cache proxy', name='Cache Proxy', mode='full')
    ide.tick(0.05)
    ide.tick(0.05)
    tension = spec.tensions[0]

    # Adopt evolves end_state and appends proposed criteria
    adopted = ide.adopt_spec_tension(tension.id)
    assert adopted is not None
    assert adopted.resolution == TENSION_RESOLUTION_ADOPTED
    assert 'Debounce SQLite flushes' in spec.end_state
    assert 'Measure flush duration in diagnostics.' in spec.criteria

    # Add a second tension and Hold Ground + Save Axiom
    t2 = spec.add_tension(
        kind='blind_spot',
        claim='What about multi-window concurrent writes?',
        evidence=('ide://file/ide/dandy_ide/infrastructure/workspace_lock.py',),
    )
    countered = ide.counter_spec_tension(
        t2.id,
        reason='Single-writer WorkspaceLock guarantees one active process per project.',
        save_axiom=True,
    )
    assert countered is not None
    assert countered.resolution == TENSION_RESOLUTION_COUNTERED
    assert len(ide.planning.library.axioms) == 1
    assert 'Single-writer WorkspaceLock' in ide.planning.library.axioms[0].statement

    # Axioms flow into Discover snapshot & Planning spec_context
    summary, snapshot = build_discover_ide_snapshot(ide)
    assert 'Project axioms (1)' in summary
    assert len(snapshot['axioms']) == 1
    assert snapshot['workspace']['challenge_level'] == 'balanced'

    # Spar opens Discover chat pre-seeded with tension and passes challenge_level
    ide.settings.challenge_level = 'relentless'
    chat = ide.spar_spec_tension(t2.id)
    assert chat is not None
    assert ide.workspace.active_panel == 'discover'
    assert bot.discover_calls[-1]['challenge_level'] == 'relentless'
    assert 'multi-window concurrent writes' in bot.discover_calls[-1]['message']

    # Planning receives Project Axioms in spec_context
    ide.planning.generate_plans_and_tasks(str(tmp_path), spec_id=spec.id)
    assert 'Project Axioms' in bot.plan_calls[-1]['spec_context']
    assert 'Single-writer WorkspaceLock' in bot.plan_calls[-1]['spec_context']

    # Deviation promotion adds an Axiom
    plan = spec.add_plan('Flush Telemetry', 'Record flush timings')
    task = plan.add_task('Emit flush metrics')
    dev = task.record_deviation('Skipped microsecond timers on Windows dummy clock.')
    promoted = ide.promote_deviation_to_axiom(dev.id)
    assert promoted is not None
    assert len(ide.planning.library.axioms) == 2

    # SQLite WAL reload round-trips tensions and axioms losslessly
    ide2, _ = _make_ide(tmp_path, db_path=db_path)
    reloaded_spec = ide2.planning.library.find_spec(spec.id)
    assert len(reloaded_spec.tensions) == 2
    assert reloaded_spec.tensions[0].resolution == TENSION_RESOLUTION_ADOPTED
    assert reloaded_spec.tensions[1].resolution == TENSION_RESOLUTION_COUNTERED
    assert len(ide2.planning.library.axioms) == 2


def test_gui_tension_banner_inspector_and_deviation_axiom_clicks(tmp_path: Path) -> None:
    ide, _bot = _make_ide(tmp_path)
    spec = ide.create_spec('Add read cache proxy', name='Cache Proxy', mode='full')
    ide.tick(0.05)
    ide.tick(0.05)
    ide.select_spec(spec.id)
    ide.select_panel('spec')

    app = WorkspaceApp(fps=0, service=ide)
    try:
        app.run_frame(0.02)
        rects = app._last_layout
        assert rects is not None
        spec_w = rects['widgets']['spec']
        assert 'tension_banner' in spec_w
        assert 'tension_action' in spec_w

        # Click tension banner -> opens Tension Inspector
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {'pos': spec_w['tension_action'].center, 'button': 1}
            )
        )
        app.run_frame(0.02)
        assert ide.workspace.inspected_tension_id == spec.tensions[0].id

        ti = app._last_layout['tension_inspector']
        assert ti is not None
        # Click Hold + Axiom -> saves axiom and closes inspector
        ide.workspace.tension_counter_draft = 'Prefer zero-copy in-memory domain objects.'
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {'pos': ti['save_axiom_button'].center, 'button': 1}
            )
        )
        app.run_frame(0.02)
        assert ide.workspace.inspected_tension_id is None
        assert len(ide.planning.library.axioms) == 1
        assert (
            ide.planning.library.axioms[0].statement == 'Prefer zero-copy in-memory domain objects.'
        )

        # Deviation Inspector + Axiom click
        plan = spec.add_plan('Telemetry', 'Emit metrics')
        task = plan.add_task('Log flush ms')
        task.record_deviation('Kept SQLite writes synchronous during shutdown.')
        ide.inspect_deviation()
        app.run_frame(0.02)
        di = app._last_layout['deviation_inspector']
        assert di is not None
        assert 'save_axiom' in di
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {'pos': di['save_axiom'].center, 'button': 1}
            )
        )
        app.run_frame(0.02)
        assert len(ide.planning.library.axioms) == 2

        # Settings -> Intelligence -> click Relentless segment
        ide.close_deviation_inspector()
        ide.toggle_settings()
        ide.settings.open_group('intelligence')
        app.run_frame(0.02)
        sw = app._last_layout['settings']
        assert sw is not None
        segs = dict(sw['segmented_options']['intelligence.challenge_level'])
        assert set(segs.keys()) == {'off', 'balanced', 'relentless'}
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {'pos': segs['relentless'].center, 'button': 1}
            )
        )
        app.run_frame(0.02)
        assert ide.settings.challenge_level == 'relentless'
    finally:
        pygame.quit()


@pytest.mark.anyio
async def test_mcp_tension_and_axiom_tools(tmp_path: Path) -> None:
    ide, _bot = _make_ide(tmp_path)
    spec = ide.create_spec('Add read cache proxy', name='Cache Proxy', mode='full')
    ide.tick(0.05)
    ide.tick(0.05)
    tension_id = spec.tensions[0].id

    server = build_server(ide)
    async with Client(server) as client:
        add_res = await client.call_tool(
            'add_project_axiom',
            {'statement': 'Never introduce a second source of truth for workspace state.'},
        )
        assert not add_res.is_error
        list_res = await client.call_tool('list_project_axioms', {})
        assert not list_res.is_error
        assert len(ide.planning.library.axioms) == 1

        counter_res = await client.call_tool(
            'counter_spec_tension',
            {'tension_id': tension_id, 'reason': 'Keep direct SQLite WAL.', 'save_axiom': True},
        )
        assert not counter_res.is_error
        assert len(ide.planning.library.axioms) == 2


def test_live_bot_extractor_and_discover_mid_session_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dandy.domain.message.content import MessageContent
    from dandy.domain.message.history import MessageHistory
    from dandy.domain.message.message import Message
    from dandy_ide.domain.exceptions import InvalidSpecificationUsageError
    from dandy_ide.domain.planning import WorkStatus
    from dandy_ide.infrastructure.intelligence.bootstrap import ensure_dandy_environment
    from dandy_ide.infrastructure.intelligence.bot_extractors import extract_bot_result
    from dandy_ide.infrastructure.intelligence.bot_runner import DandyBotRunner
    from dandy_ide.infrastructure.intelligence.bots.discover_bot import IdeDiscoverBot
    from dandy_ide.infrastructure.intelligence.bots.planning_bots import SpecTensionsBot
    from dandy_ide.infrastructure.intelligence.intel.planning import (
        SpecTensionsIntel,
        TensionDraftIntel,
    )

    ensure_dandy_environment()

    # 1. Verify SpecTensionsBot + extract_bot_result real seam (dedup + 3-item cap + normalization)
    captured: dict[str, Any] = {}

    def _fake_prompt_to_intel(
        *, prompt: Any, intel_class: Any, image_file_paths: Any = None
    ) -> SpecTensionsIntel:
        captured['prompt_text'] = prompt.to_str()
        captured['intel_class'] = intel_class
        captured['images'] = image_file_paths
        return SpecTensionsIntel(
            tensions=[
                TensionDraftIntel(
                    kind='contradiction',
                    claim='Duplicates in-memory cache.',
                    evidence=['ide_service.py', 'ide_service.py'],
                    proposed_end_state='Measure flush latency instead.',
                    proposed_criteria=['Record flush ms.'],
                ),
                TensionDraftIntel(
                    kind='contradiction',
                    claim='duplicates   in-memory cache.',  # duplicate claim
                    evidence=['dup.py'],
                ),
                TensionDraftIntel(
                    kind='unknown_kind', claim='Second unique tension.', evidence=['codec.py']
                ),
                TensionDraftIntel(
                    kind='alien_angle', claim='Third unique tension.', evidence=['workspace.py']
                ),
                TensionDraftIntel(
                    kind='deeper_root',
                    claim='Fourth tension should be capped at 3.',
                    evidence=['extra.py'],
                ),
            ]
        )

    bot = SpecTensionsBot()
    monkeypatch.setattr(bot.llm, 'prompt_to_intel', _fake_prompt_to_intel)
    raw_intel = bot.process(
        snapshot='Project: dandy',
        end_state='Add read cache proxy',
        zero_state=['In-memory state exists'],
        axioms=['Single source of truth'],
        recent_specs=['Unified Spec Execution'],
        challenge_level='relentless',
    )
    assert 'RELENTLESS' in captured['prompt_text']
    assert 'Single source of truth' in captured['prompt_text']
    assert 'Unified Spec Execution' in captured['prompt_text']

    extracted = extract_bot_result(BotJobKind.SPEC_TENSIONS, raw_intel)
    assert extracted.success is True
    assert len(extracted.tensions) == 3
    assert extracted.tensions[0].evidence == ('ide_service.py',)
    assert extracted.tensions[1].kind == 'blind_spot'  # unknown normalized cleanly
    assert extracted.tensions[2].kind == 'alien_angle'

    # 2. Verify IdeDiscoverBot builds different system prompts per challenge_level and mid-session sync updates history[0]
    bot_balanced = IdeDiscoverBot(challenge_level='balanced', project_base_path=tmp_path)
    bot_relentless = IdeDiscoverBot(challenge_level='relentless', project_base_path=tmp_path)
    prompt_balanced = bot_balanced.llm.build_system_prompt()
    prompt_relentless = bot_relentless.llm.build_system_prompt()
    assert 'Challenge Level (Balanced)' in prompt_balanced
    assert 'Challenge Level (Relentless)' in prompt_relentless

    class _FakeAgent:
        def __init__(self, active_bot: Any, initial_system_text: str) -> None:
            self.bot = active_bot
            self.history = MessageHistory(
                messages=[
                    Message(
                        role='system',
                        content=[MessageContent(type='text', text=initial_system_text)],
                    )
                ]
            )

    # Same prompt -> no mutation (KV-cache preserved)
    same_agent = _FakeAgent(bot_balanced, prompt_balanced)
    assert DandyBotRunner._sync_discover_system_prompt(same_agent) is False

    # Changed challenge_level -> updates history.messages[0] immediately
    changed_agent = _FakeAgent(bot_relentless, prompt_balanced)
    assert DandyBotRunner._sync_discover_system_prompt(changed_agent) is True
    assert changed_agent.history.messages[0].content[0].text == prompt_relentless

    # 3. Adopting criteria on an empty-criteria spec transitions it to REVIEWING; proposal-less tension raises cleanly
    ide, _ = _make_ide(tmp_path)
    spec = ide.planning.library.create_spec('Refactor storage')
    spec.complete_zero_state(['SQLite WAL active'])
    assert spec.status == WorkStatus.PLANNING
    proposal_tension = spec.add_tension(
        kind='deeper_root',
        claim='Add criteria via proposal',
        proposed_criteria=('Benchmark write latency under load.',),
    )
    no_proposal_tension = spec.add_tension(
        kind='alien_angle', claim='What if state were event-sourced?'
    )
    with pytest.raises(InvalidSpecificationUsageError, match='no proposed revision'):
        ide.planning.adopt_spec_tension(no_proposal_tension.id, spec_id=spec.id)

    ide.planning.adopt_spec_tension(proposal_tension.id, spec_id=spec.id)
    assert spec.status == WorkStatus.REVIEWING
    assert spec.can_approve is True
