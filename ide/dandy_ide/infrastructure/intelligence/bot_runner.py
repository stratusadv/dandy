from __future__ import annotations

import atexit
import contextlib
import importlib
import queue
import threading
import time
import uuid
import weakref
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
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception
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
    from dandy.application.agent.intelligence.tools.browser.session import BrowserSession
    from dandy_ide.infrastructure.intelligence.bot_extractors import (
        extract_bot_result,
        parse_facts,
        parse_plans_and_tasks,
        parse_tasks,
    )

_LAZY_IMPORTS: dict[str, tuple[str, str]] = {
    'AgentExternalError': ('dandy.application.agent.exceptions', 'AgentExternalError'),
    'BrowserSession': (
        'dandy.application.agent.intelligence.tools.browser.session',
        'BrowserSession',
    ),
    'ATTACHMENT_KIND_IMAGE': ('dandy.application.agent.attachments.kinds', 'ATTACHMENT_KIND_IMAGE'),
    'ATTACHMENT_KIND_PROJECT_FILE': (
        'dandy.application.agent.attachments.kinds',
        'ATTACHMENT_KIND_PROJECT_FILE',
    ),
    'TurnAttachment': ('dandy.application.agent.attachments.kinds', 'TurnAttachment'),
    'MessageContent': ('dandy.domain.message.content', 'MessageContent'),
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
    'IdeZeroStateAgent': ('dandy_ide.infrastructure.intelligence.agents', 'IdeZeroStateAgent'),
    'CommitMessageBot': ('dandy_ide.infrastructure.intelligence.bots', 'CommitMessageBot'),
    'CriteriaSuggestionBot': (
        'dandy_ide.infrastructure.intelligence.bots',
        'CriteriaSuggestionBot',
    ),
    'DeviationFixPlanBot': ('dandy_ide.infrastructure.intelligence.bots', 'DeviationFixPlanBot'),
    'DiscoverTitleBot': ('dandy_ide.infrastructure.intelligence.bots', 'DiscoverTitleBot'),
    'PlansAndTasksBot': ('dandy_ide.infrastructure.intelligence.bots', 'PlansAndTasksBot'),
    'PlanTasksBot': ('dandy_ide.infrastructure.intelligence.bots', 'PlanTasksBot'),
    'SpecClassifierBot': ('dandy_ide.infrastructure.intelligence.bots', 'SpecClassifierBot'),
    'SpecQuestionsBot': ('dandy_ide.infrastructure.intelligence.bots', 'SpecQuestionsBot'),
    'SpecTensionsBot': ('dandy_ide.infrastructure.intelligence.bots', 'SpecTensionsBot'),
    'discover_turn_prompt': (
        'dandy_ide.infrastructure.intelligence.prompts',
        'discover_turn_prompt',
    ),
    'scout_task_prompt': ('dandy_ide.infrastructure.intelligence.prompts', 'scout_task_prompt'),
    'validator_turn_prompt': (
        'dandy_ide.infrastructure.intelligence.prompts',
        'validator_turn_prompt',
    ),
    'zero_state_recon_prompt': (
        'dandy_ide.infrastructure.intelligence.prompts',
        'zero_state_recon_prompt',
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


def _close_browser_session_if_alive(session_ref: weakref.ReferenceType[BrowserSession]) -> None:
    session = session_ref()
    if session is not None:
        # Declared best-effort boundary (verified-live): process-exit browser cleanup must not raise.
        with contextlib.suppress(Exception):
            session.close()


class DandyBotRunner:
    """Async adapter dispatching IDE bot & agent jobs to the intelligence package."""

    def __init__(self, config_name: str | None = None) -> None:
        ensure_dandy_environment()
        self.config_name = config_name
        self._lock = threading.Lock()
        self._futures: dict[str, tuple[BotJobKind, AsyncFuture[object]]] = {}
        self._active_agents: set[object] = set()
        self._discover_browser_sessions: dict[str, BrowserSession] = {}
        self._channel_activities: dict[str, queue.Queue] = {
            'discover': queue.Queue(),
            'validator': queue.Queue(),
            'scout': queue.Queue(),
            'zero_state': queue.Queue(),
        }
        self._activity: queue.Queue = self._channel_activities['discover']
        self._scout_generation: int = 0
        self._shutdown_token: CancellationToken = CancellationToken()
        self._scout_token: CancellationToken = self._shutdown_token.child()
        self._terminal_reader: Callable[..., dict[str, Any]] | None = None

    def set_terminal_reader(self, reader: Callable[..., dict[str, Any]] | None) -> None:
        self._terminal_reader = reader

    def _acquire_discover_browser_session(self, session_name: str) -> BrowserSession:
        with self._lock:
            existing = self._discover_browser_sessions.get(session_name)
            if existing is not None:
                return existing
            created: BrowserSession = _lazy('BrowserSession')()
            self._discover_browser_sessions[session_name] = created
        atexit.register(_close_browser_session_if_alive, weakref.ref(created))
        return created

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
            browser_sessions = list(self._discover_browser_sessions.values())
            self._discover_browser_sessions.clear()
        for _, future in entries:
            cancel_fn = getattr(future, 'cancel', None)
            if callable(cancel_fn):
                # Declared best-effort boundary (verified-live): best-effort future cancellation on close.
                with contextlib.suppress(Exception):
                    cancel_fn()
        for agent in agents:
            self._close_agent(agent)
        for discover_session in browser_sessions:
            # Declared best-effort boundary (verified-live): browser teardown errors during shutdown must not block close.
            with contextlib.suppress(Exception):
                discover_session.close()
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

    @staticmethod
    def _resolve_image_file_paths(
        project_root: str | Path, image_paths: tuple[str, ...]
    ) -> list[Path]:
        if not image_paths:
            return []
        root = Path(project_root).resolve() if project_root else Path.cwd()
        resolved_paths: list[Path] = []
        for raw_path in image_paths:
            cleaned = raw_path.strip()
            if not cleaned:
                continue
            candidate = Path(cleaned)
            target = (candidate if candidate.is_absolute() else root / candidate).resolve()
            if target.is_relative_to(root) and target.is_file():
                resolved_paths.append(target)
        return resolved_paths

    @classmethod
    def _build_image_attachments(
        cls, project_root: str | Path, image_paths: tuple[str, ...]
    ) -> list[object]:
        resolved = cls._resolve_image_file_paths(project_root, image_paths)
        if not resolved:
            return []
        attachment_cls = _lazy('TurnAttachment')
        image_kind = _lazy('ATTACHMENT_KIND_IMAGE')
        return [
            attachment_cls(source_path=path, kind=image_kind, delivery_path=path)
            for path in resolved
        ]

    @classmethod
    def _build_file_attachments(
        cls, project_root: str | Path, file_paths: tuple[str, ...]
    ) -> list[object]:
        resolved = cls._resolve_image_file_paths(project_root, file_paths)
        if not resolved:
            return []
        attachment_cls = _lazy('TurnAttachment')
        file_kind = _lazy('ATTACHMENT_KIND_PROJECT_FILE')
        return [
            attachment_cls(source_path=path, kind=file_kind, delivery_path=path)
            for path in resolved
        ]

    def start_classify_spec(
        self,
        end_state: str,
        project_root: str,
        *,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('SpecClassifierBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.CLASSIFY_SPEC,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                spec_context=spec_context,
                image_file_paths=resolved_images or None,
            ),
        )

    def start_zero_state(
        self,
        end_state: str,
        project_root: str,
        *,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str:
        ensure_dandy_environment()
        resolved_root = Path(project_root).resolve() if project_root else Path.cwd()
        job_id = uuid.uuid4().hex
        job_token = self._shutdown_token.child()
        with project_context_scope(resolved_root), cancellation_scope(job_token):
            future = dandy.process_to_future(
                self._run_zero_state,
                resolved_root,
                end_state,
                spec_context,
                tuple(image_paths),
                job_token,
            )
        with self._lock:
            self._futures[job_id] = (BotJobKind.ZERO_STATE, future)
        return job_id

    def _run_zero_state(
        self,
        project_root: Path,
        end_state: str,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
        job_token: CancellationToken | None = None,
    ) -> tuple[object, dict[str, object]]:
        report_sink: dict[str, object] = {}
        token = job_token if job_token is not None else self._shutdown_token.child()
        with project_context_scope(project_root), cancellation_scope(token):
            agent = _lazy('IdeZeroStateAgent')(
                project_root, report_sink=report_sink, config_name=self.config_name
            )
            self._register_active_agent(agent)
            prompt = _lazy('zero_state_recon_prompt')(
                end_state=end_state, spec_context=spec_context
            )
            attachments = self._build_image_attachments(project_root, image_paths)
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                turn_kwargs: dict[str, object] = {
                    'progress_callback': self._activity_queue('zero_state').put
                }
                if attachments:
                    turn_kwargs['attachments'] = attachments
                output = agent.turn(prompt, **turn_kwargs)
            finally:
                self._unregister_active_agent(agent)
                self._close_agent(agent)
        return (output, report_sink)

    def start_spec_questions(
        self,
        end_state: str,
        zero_state: list[str],
        existing_questions: list[tuple[str, str | None]],
        project_root: str,
        *,
        spec_context: str = '',
        is_followup: bool = False,
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('SpecQuestionsBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.SPEC_QUESTIONS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=list(zero_state),
                existing_questions=list(existing_questions),
                spec_context=spec_context,
                is_followup=is_followup,
                image_file_paths=resolved_images or None,
            ),
        )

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
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('SpecTensionsBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.SPEC_TENSIONS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=list(zero_state),
                spec_context=spec_context,
                axioms=list(axioms) if axioms else None,
                recent_specs=list(recent_specs) if recent_specs else None,
                challenge_level=challenge_level,
                image_file_paths=resolved_images or None,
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
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('CriteriaSuggestionBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.SUGGEST_CRITERIA,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=list(zero_state),
                decisions=list(decisions),
                existing_criteria=list(existing_criteria),
                spec_context=spec_context,
                image_file_paths=resolved_images or None,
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
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('PlansAndTasksBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.PLANS_AND_TASKS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                criteria=list(criteria),
                zero_state=list(zero_state),
                decisions=list(decisions) if decisions else None,
                spec_context=spec_context,
                image_file_paths=resolved_images or None,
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
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('PlanTasksBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.PLAN_TASKS,
            lambda: bot.process(
                snapshot=snapshot,
                end_state=end_state,
                plan_name=plan_name,
                planned_state=planned_state,
                decisions=list(decisions) if decisions else None,
                spec_context=spec_context,
                image_file_paths=resolved_images or None,
            ),
        )

    def start_deviation_fix_plan(
        self,
        spec_end_state: str,
        plan_name: str,
        plan_planned_state: str,
        task_instructions: str,
        deviation_summary: str,
        project_root: str,
        *,
        task_output: str = '',
        zero_state: list[str] | None = None,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str:
        snapshot = build_project_snapshot(project_root)
        bot = _lazy('DeviationFixPlanBot')(config_name=self.config_name)
        resolved_images = self._resolve_image_file_paths(project_root, image_paths)
        return self._submit_bot(
            BotJobKind.DEVIATION_FIX_PLAN,
            lambda: bot.process(
                snapshot=snapshot,
                spec_end_state=spec_end_state,
                plan_name=plan_name,
                plan_planned_state=plan_planned_state,
                task_instructions=task_instructions,
                deviation_summary=deviation_summary,
                task_output=task_output,
                zero_state=list(zero_state) if zero_state else None,
                decisions=list(decisions) if decisions else None,
                spec_context=spec_context,
                image_file_paths=resolved_images or None,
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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        challenge_level: str = 'balanced',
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
                tuple(image_paths),
                tuple(file_paths),
                challenge_level,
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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        challenge_level: str = 'balanced',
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
        discover_browser_session = (
            self._acquire_discover_browser_session(session_name)
            if session_name is not None
            else None
        )
        with project_context_scope(project_root), cancellation_scope(token):
            agent = _lazy('IdeDiscoverAgent')(
                project_root,
                spec_sink=spec_sink,
                plan_sink=plan_sink,
                action_sink=action_sink,
                ide_snapshot=ide_snapshot,
                terminal_reader=self._terminal_reader,
                browser_session=discover_browser_session,
                config_name=self.config_name,
                challenge_level=challenge_level,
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

            if loaded_session:
                self._sync_discover_system_prompt(agent)

            effective_message = message
            if image_paths:
                attached_lines = '\n'.join(f'- {path}' for path in image_paths)
                effective_message = f'{effective_message}\n\nAttached Images:\n{attached_lines}'
            if file_paths:
                attached_file_lines = '\n'.join(f'- {path}' for path in file_paths)
                effective_message = f'{effective_message}\n\nAttached Files:\n{attached_file_lines}'
            prompt = _lazy('discover_turn_prompt')(
                message=effective_message,
                context=context,
                history=history,
                loaded_session=loaded_session,
            )
            attachments = [
                *self._build_image_attachments(project_root, image_paths),
                *self._build_file_attachments(project_root, file_paths),
            ]
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                turn_kwargs: dict[str, object] = {
                    'progress_callback': self._activity_queue('discover').put
                }
                if attachments:
                    turn_kwargs['attachments'] = attachments
                output = agent.turn(prompt, **turn_kwargs)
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

    @staticmethod
    def _sync_discover_system_prompt(agent: Any) -> bool:
        """Keep restored Discover sessions aligned with the current Challenge Level.

        Only replaces ``history.messages[0]`` when its text actually differs from
        the freshly built system prompt so provider KV-cache prefixes stay byte-exact
        whenever ``challenge_level`` has not changed.
        """
        history = getattr(agent, 'history', None)
        if history is None or not getattr(history, 'has_system_message', False):
            return False
        desired = agent.bot.llm.build_system_prompt()
        leading = history.messages[0]
        existing_parts = [
            getattr(part, 'text', '')
            for part in (getattr(leading, 'content', None) or ())
            if getattr(part, 'type', None) == 'text'
        ]
        if '\n'.join(existing_parts) == desired:
            return False
        message_content_cls = _lazy('MessageContent')
        leading.content = [message_content_cls(type='text', text=desired)]
        return True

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
                list(zero_state or ()),
                list(task_summaries or ()),
                list(sentinel_summaries or ()),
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
        zero_state: list[str] | None = None,
        task_summaries: list[str] | None = None,
        sentinel_summaries: list[str] | None = None,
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
                end_state=end_state,
                criteria=criteria,
                completed_plans=completed_plans,
                completed_criteria=completed_criteria,
                baseline_checkpoint_sha=baseline_checkpoint_sha,
                zero_state=zero_state,
                task_summaries=task_summaries,
                sentinel_summaries=sentinel_summaries,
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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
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
                tuple(image_paths),
                tuple(file_paths),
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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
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
                spec_end_state=spec_end_state,
                plan_name=plan_name,
                planned_state=planned_state,
                task_instructions=task_instructions,
                zero_state=zero_state,
                spec_context=spec_context,
            )
            attachments = [
                *self._build_image_attachments(project_root, image_paths),
                *self._build_file_attachments(project_root, file_paths),
            ]
            try:
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                scout_turn_kwargs: dict[str, object] = {
                    'progress_callback': self._activity_queue('scout').put
                }
                if attachments:
                    scout_turn_kwargs['attachments'] = attachments
                output = agent.turn(prompt, **scout_turn_kwargs)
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
            record_diagnostic_exception('DandyBotRunner', error, context=f'{kind}:{job_id[:8]}')
            return BotResult(success=False, kind=kind, error=f'{type(error).__name__}: {error}')
        return _lazy('extract_bot_result')(kind, raw)
