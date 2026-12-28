from __future__ import annotations

import contextlib
import importlib
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import dandy
from dandy.shared.cancellation import CancellationToken, cancellation_scope
from dandy.shared.context import project_context_scope
from dandy_ide.domain.agent import (
    ActivityBeat,
    BotJobKind,
    BotResult,
    DiscoverWorkspaceAction,
    GeneratedPlanDraft,
    GeneratedSpecDraft,
)
from dandy_ide.infrastructure.intelligence.activity import drain_beats
from dandy_ide.infrastructure.intelligence.agent_runner import (
    normalize_session_name,
    sanitize_agent_history,
)
from dandy_ide.infrastructure.intelligence.bootstrap import ensure_dandy_environment
from dandy_ide.infrastructure.project_context import build_project_snapshot

if TYPE_CHECKING:
    from collections.abc import Callable

    from dandy import AsyncFuture
    from dandy_ide.infrastructure.intelligence.bot_extractors import (
        extract_bot_result,
        parse_facts,
        parse_plans_and_tasks,
        parse_tasks,
    )

_LAZY_IMPORTS: dict[str, tuple[str, str]] = {
    'AgentExternalError': ('dandy.application.agent.exceptions', 'AgentExternalError'),
    'SessionStore': ('dandy.application.agent.session_store', 'SessionStore'),
    'extract_bot_result': (
        'dandy_ide.infrastructure.intelligence.bot_extractors',
        'extract_bot_result',
    ),
    'parse_facts': ('dandy_ide.infrastructure.intelligence.bot_extractors', 'parse_facts'),
    'parse_plans_and_tasks': (
        'dandy_ide.infrastructure.intelligence.bot_extractors',
        'parse_plans_and_tasks',
    ),
    'parse_tasks': ('dandy_ide.infrastructure.intelligence.bot_extractors', 'parse_tasks'),
    'IdeDiscoverAgent': ('dandy_ide.infrastructure.intelligence.agents', 'IdeDiscoverAgent'),
    'IdeScoutAgent': ('dandy_ide.infrastructure.intelligence.agents', 'IdeScoutAgent'),
    'IdeValidatorAgent': ('dandy_ide.infrastructure.intelligence.agents', 'IdeValidatorAgent'),
    'CommitMessageBot': ('dandy_ide.infrastructure.intelligence.bots', 'CommitMessageBot'),
    'CriteriaSuggestionBot': (
        'dandy_ide.infrastructure.intelligence.bots',
        'CriteriaSuggestionBot',
    ),
    'DiscoverTitleBot': ('dandy_ide.infrastructure.intelligence.bots', 'DiscoverTitleBot'),
    'PlansAndTasksBot': ('dandy_ide.infrastructure.intelligence.bots', 'PlansAndTasksBot'),
    'PlanTasksBot': ('dandy_ide.infrastructure.intelligence.bots', 'PlanTasksBot'),
    'SpecClassifierBot': ('dandy_ide.infrastructure.intelligence.bots', 'SpecClassifierBot'),
    'SpecQuestionsBot': ('dandy_ide.infrastructure.intelligence.bots', 'SpecQuestionsBot'),
    'ZeroStateBot': ('dandy_ide.infrastructure.intelligence.bots', 'ZeroStateBot'),
    'discover_turn_prompt': (
        'dandy_ide.infrastructure.intelligence.prompts',
        'discover_turn_prompt',
    ),
    'scout_task_prompt': ('dandy_ide.infrastructure.intelligence.prompts', 'scout_task_prompt'),
    'validator_turn_prompt': (
        'dandy_ide.infrastructure.intelligence.prompts',
        'validator_turn_prompt',
    ),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attr_name = target
    value = getattr(importlib.import_module(module_name), attr_name)
    globals()[name] = value
    return value


def _lazy(name: str) -> Any:
    if name in globals():
        return globals()[name]
    return __getattr__(name)


__all__ = [
    'DandyBotRunner',
    'extract_bot_result',
    'parse_facts',
    'parse_plans_and_tasks',
    'parse_tasks',
]


class DandyBotRunner:
    """Async adapter dispatching IDE bot & agent jobs to the intelligence package."""

    def __init__(self, config_name: str | None = None) -> None:
        ensure_dandy_environment()
        self.config_name = config_name
        self._lock = threading.Lock()
        self._futures: dict[str, tuple[BotJobKind, AsyncFuture[object]]] = {}
        self._active_agents: set[object] = set()
        self._channel_activities: dict[str, queue.Queue] = {
            'discover': queue.Queue(),
            'validator': queue.Queue(),
            'scout': queue.Queue(),
        }
        self._activity: queue.Queue = self._channel_activities['discover']
        self._scout_generation: int = 0
        self._shutdown_token: CancellationToken = CancellationToken()
        self._scout_token: CancellationToken = self._shutdown_token.child()

    def _register_active_agent(self, agent: object) -> None:
        with self._lock:
            self._active_agents.add(agent)

    def _unregister_active_agent(self, agent: object) -> None:
        with self._lock:
            self._active_agents.discard(agent)

    @property
    def has_pending_workers(self) -> bool:
        with self._lock:
            futures = [future for _, future in self._futures.values()]
        return any(not future.done() for future in futures)

    def close(self, wait_timeout: float = 1.5) -> None:
        self.cancel_scouts()
        self._shutdown_token.cancel()
        with self._lock:
            entries = list(self._futures.values())
            agents = list(self._active_agents)
            self._active_agents.clear()
        for _, future in entries:
            cancel_fn = getattr(future, 'cancel', None)
            if callable(cancel_fn):
                # Declared best-effort boundary (verified-live): best-effort future cancellation on close.
                with contextlib.suppress(Exception):
                    cancel_fn()
        for agent in agents:
            self._close_agent(agent)
        deadline = time.monotonic() + max(0.0, wait_timeout)
        while time.monotonic() < deadline:
            if not any(not future.done() for _, future in entries):
                break
            time.sleep(0.05)
        with self._lock:
            self._futures = {
                job_id: (kind, future)
                for job_id, (kind, future) in self._futures.items()
                if not future.done()
            }

    def _activity_queue(self, channel: str) -> queue.Queue:
        return self._channel_activities.setdefault(channel, queue.Queue())

    def drain_activity(self, channel: str | None = None) -> list[ActivityBeat]:
        if channel is not None:
            return drain_beats(self._activity_queue(channel))
        beats: list[ActivityBeat] = []
        for q in self._channel_activities.values():
            beats.extend(drain_beats(q))
        return beats

    def cancel_scouts(self) -> None:
        with self._lock:
            self._scout_generation += 1
            old_scout_token = self._scout_token
            self._scout_token = self._shutdown_token.child()
        old_scout_token.cancel()

    def _submit_bot(self, kind: BotJobKind, target_callable: Callable[[], object]) -> str:
        ensure_dandy_environment()
        job_id = uuid.uuid4().hex
        job_token = self._shutdown_token.child()
        with cancellation_scope(job_token):
            future = dandy.process_to_future(self._run_bot_call, target_callable, job_token)
        with self._lock:
            self._futures[job_id] = (kind, future)
        return job_id

    @staticmethod
    def _run_bot_call(
        target_callable: Callable[[], object], job_token: CancellationToken
    ) -> object:
        with cancellation_scope(job_token):
            return target_callable()

    def start_commit_message(self, diff_text: str, context: str = '') -> str:
        bot = _lazy('CommitMessageBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.COMMIT_MESSAGE, lambda: bot.process(diff_text=diff_text, context=context)
        )

    def start_classify_spec(
        self, end_state: str, project_root: str, *, spec_context: str = ''
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('SpecClassifierBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.CLASSIFY_SPEC,
            lambda: bot.process(snapshot=snapshot, end_state=end_state, spec_context=spec_context),
        )

    def start_zero_state(self, end_state: str, project_root: str, *, spec_context: str = '') -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('ZeroStateBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.ZERO_STATE,
            lambda: bot.process(snapshot=snapshot, end_state=end_state, spec_context=spec_context),
        )

    def start_spec_questions(
        self,
        end_state: str,
        zero_state: list[str],
        existing_questions: list[tuple[str, str | None]],
        project_root: str,
        *,
        spec_context: str = '',
        is_followup: bool = False,
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('SpecQuestionsBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.SPEC_QUESTIONS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=list(zero_state),
                existing_questions=list(existing_questions),
                spec_context=spec_context,
                is_followup=is_followup,
            ),
        )

    def start_suggest_criteria(
        self,
        end_state: str,
        zero_state: list[str],
        decisions: list[tuple[str, str]],
        existing_criteria: list[str],
        project_root: str,
        *,
        spec_context: str = '',
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('CriteriaSuggestionBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.SUGGEST_CRITERIA,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=list(zero_state),
                decisions=list(decisions),
                existing_criteria=list(existing_criteria),
                spec_context=spec_context,
            ),
        )

    def start_plans_and_tasks(
        self,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('PlansAndTasksBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.PLANS_AND_TASKS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                criteria=list(criteria),
                zero_state=list(zero_state),
                decisions=list(decisions) if decisions else None,
                spec_context=spec_context,
            ),
        )

    def start_plan_tasks(
        self,
        end_state: str,
        plan_name: str,
        planned_state: str,
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('PlanTasksBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.PLAN_TASKS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                plan_name=plan_name,
                planned_state=planned_state,
                decisions=list(decisions) if decisions else None,
                spec_context=spec_context,
            ),
        )

    def start_discover_title(
        self, user_message: str, assistant_reply: str, current_title: str
    ) -> str:
        bot = _lazy('DiscoverTitleBot')(config_name=self.config_name)
        return self._submit_bot(
            BotJobKind.DISCOVER_TITLE,
            lambda: bot.process(
                user_message=user_message,
                assistant_reply=assistant_reply,
                current_title=current_title,
            ),
        )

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
        ensure_dandy_environment()
        resolved_root = Path(project_root).resolve() if project_root else Path.cwd()
        session_name = normalize_session_name(f'discover-{chat_id}') if chat_id else None
        job_id = uuid.uuid4().hex
        job_token = self._shutdown_token.child()
        with project_context_scope(resolved_root), cancellation_scope(job_token):
            future = dandy.process_to_future(
                self._run_discover_turn,
                resolved_root,
                message,
                list(history[-10:]),
                context,
                session_name,
                ide_snapshot,
                job_token,
            )
        with self._lock:
            self._futures[job_id] = (BotJobKind.DISCOVER, future)
        return job_id

    def _run_discover_turn(
        self,
        project_root: Path,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        session_name: str | None,
        ide_snapshot: dict[str, object] | None = None,
        job_token: CancellationToken | None = None,
    ) -> tuple[
        object,
        tuple[GeneratedSpecDraft, ...],
        tuple[GeneratedPlanDraft, ...],
        tuple[DiscoverWorkspaceAction, ...],
    ]:
        spec_sink: list[GeneratedSpecDraft] = []
        plan_sink: list[GeneratedPlanDraft] = []
        action_sink: list[DiscoverWorkspaceAction] = []
        token = job_token if job_token is not None else self._shutdown_token.child()
        with project_context_scope(project_root), cancellation_scope(token):
            agent = _lazy('IdeDiscoverAgent')(
                project_root,
                spec_sink=spec_sink,
                plan_sink=plan_sink,
                action_sink=action_sink,
                ide_snapshot=ide_snapshot,
                config_name=self.config_name,
            )
            self._register_active_agent(agent)
            loaded_session = False
            if session_name is not None:
                agent_external_error = _lazy('AgentExternalError')
                try:
                    store = _lazy('SessionStore').for_project(project_root)
                    saved_session = store.load(session_name)
                    agent.load_session(saved_session)
                    sanitize_agent_history(agent)
                    loaded_session = True
                except (agent_external_error, OSError):
                    loaded_session = False

            prompt = _lazy('discover_turn_prompt')(
                message=message, context=context, history=history, loaded_session=loaded_session
            )
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                output = agent.turn(prompt, progress_callback=self._activity_queue('discover').put)
            finally:
                self._unregister_active_agent(agent)
                if session_name is not None:
                    # Declared best-effort boundary (verified-live): session persistence must never override the bot turn result.
                    with contextlib.suppress(Exception):
                        sanitize_agent_history(agent)
                        store = _lazy('SessionStore').for_project(project_root)
                        store.save(session_name, agent.save_session())
                self._close_agent(agent)
        return (output, tuple(spec_sink), tuple(plan_sink), tuple(action_sink))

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
        ensure_dandy_environment()
        resolved_root = Path(project_root).resolve() if project_root else Path.cwd()
        job_id = uuid.uuid4().hex
        job_token = self._shutdown_token.child()
        with project_context_scope(resolved_root), cancellation_scope(job_token):
            future = dandy.process_to_future(
                self._run_validate_criteria,
                resolved_root,
                end_state,
                list(criteria),
                list(completed_plans),
                list(completed_criteria or ()),
                baseline_checkpoint_sha,
                job_token,
            )
        with self._lock:
            self._futures[job_id] = (BotJobKind.VALIDATE_CRITERIA, future)
        return job_id

    def _run_validate_criteria(
        self,
        project_root: Path,
        end_state: str,
        criteria: list[str],
        completed_plans: list[str],
        completed_criteria: list[int] | None = None,
        baseline_checkpoint_sha: str = '',
        job_token: CancellationToken | None = None,
    ) -> tuple[object, tuple[int, ...], tuple[GeneratedPlanDraft, ...]]:
        verified_sink: list[int] = []
        plan_sink: list[GeneratedPlanDraft] = []
        evidence_sink: dict[int, str] = {}
        token = job_token if job_token is not None else self._shutdown_token.child()
        with project_context_scope(project_root), cancellation_scope(token):
            agent = _lazy('IdeValidatorAgent')(
                project_root,
                criteria_count=len(criteria),
                verified_sink=verified_sink,
                plan_sink=plan_sink,
                evidence_sink=evidence_sink,
                config_name=self.config_name,
            )
            self._register_active_agent(agent)
            prompt = _lazy('validator_turn_prompt')(
                snapshot=build_project_snapshot(str(project_root)),
                end_state=end_state,
                criteria=criteria,
                completed_plans=completed_plans,
                completed_criteria=completed_criteria,
                baseline_checkpoint_sha=baseline_checkpoint_sha,
            )
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                output = agent.turn(prompt, progress_callback=self._activity_queue('validator').put)
            finally:
                self._unregister_active_agent(agent)
                self._close_agent(agent)
        return (output, tuple(sorted(set(verified_sink))), tuple(plan_sink))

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
        ensure_dandy_environment()
        resolved_root = Path(project_root).resolve() if project_root else Path.cwd()
        job_id = uuid.uuid4().hex
        with self._lock:
            generation = self._scout_generation
            job_token = self._scout_token.child()
        with project_context_scope(resolved_root), cancellation_scope(job_token):
            future = dandy.process_to_future(
                self._run_task_scout,
                resolved_root,
                spec_end_state,
                plan_name,
                planned_state,
                task_instructions,
                list(zero_state or ()),
                generation,
                spec_context,
                job_token,
            )
        with self._lock:
            self._futures[job_id] = (BotJobKind.TASK_SCOUT, future)
        return job_id

    def _run_task_scout(
        self,
        project_root: Path,
        spec_end_state: str,
        plan_name: str,
        planned_state: str,
        task_instructions: str,
        zero_state: list[str],
        generation: int,
        spec_context: str = '',
        job_token: CancellationToken | None = None,
    ) -> tuple[object, str, tuple[tuple[str, int, int], ...], tuple[str, ...]]:
        if generation != self._scout_generation:
            return ('', '', (), ())
        brief_sink: dict[str, object] = {}
        token = job_token if job_token is not None else self._scout_token.child()
        with project_context_scope(project_root), cancellation_scope(token):
            if generation != self._scout_generation or token.is_cancelled:
                return ('', '', (), ())
            agent = _lazy('IdeScoutAgent')(
                project_root, brief_sink=brief_sink, config_name=self.config_name
            )
            self._register_active_agent(agent)
            prompt = _lazy('scout_task_prompt')(
                snapshot=build_project_snapshot(str(project_root)),
                spec_end_state=spec_end_state,
                plan_name=plan_name,
                planned_state=planned_state,
                task_instructions=task_instructions,
                zero_state=zero_state,
                spec_context=spec_context,
            )
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                output = agent.turn(prompt, progress_callback=self._activity_queue('scout').put)
            finally:
                self._unregister_active_agent(agent)
                self._close_agent(agent)
        return (
            output,
            str(brief_sink.get('summary') or ''),
            tuple(brief_sink.get('file_stamps') or ()),  # type: ignore[arg-type]
            tuple(brief_sink.get('suggested_tests') or ()),  # type: ignore[arg-type]
        )

    @staticmethod
    def _close_agent(agent: object) -> None:
        close_method = getattr(agent, 'close', None)
        if callable(close_method):
            # Declared best-effort boundary (verified-live): agent teardown errors during cleanup must not block shutdown.
            with contextlib.suppress(Exception):
                close_method()

    def poll(self, job_id: str) -> BotResult | None:
        with self._lock:
            entry = self._futures.get(job_id)
        if entry is None:
            return None
        kind, future = entry
        if not future.done():
            return None
        with self._lock:
            self._futures.pop(job_id, None)
        try:
            raw = future.get_result()
        except Exception as error:
            # Declared worker boundary (verified-live): bot future errors report as failed BotResult instead of crashing the UI loop.
            return BotResult(success=False, kind=kind, error=f'{type(error).__name__}: {error}')
        return _lazy('extract_bot_result')(kind, raw)
