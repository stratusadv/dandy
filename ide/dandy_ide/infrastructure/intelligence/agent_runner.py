from __future__ import annotations

import contextlib
import importlib
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import dandy
from dandy.shared.cancellation import CancellationToken, cancellation_scope
from dandy.shared.context import project_context_scope
from dandy_ide.domain.agent import ActivityBeat, AgentResult, extract_deviations
from dandy_ide.domain.exceptions import DandyFlowError
from dandy_ide.infrastructure.diagnostics import record_diagnostic_exception
from dandy_ide.infrastructure.intelligence.activity import drain_beats
from dandy_ide.infrastructure.intelligence.bootstrap import ensure_dandy_environment

if TYPE_CHECKING:
    from dandy import AsyncFuture

EXECUTION_MODE_FULL = 'full'
EXECUTION_MODE_QUICK = 'quick'

_LAZY_IMPORTS: dict[str, tuple[str, str]] = {
    'Agent': ('dandy.application.agent.agent', 'Agent'),
    'AgentExternalError': ('dandy.application.agent.exceptions', 'AgentExternalError'),
    'ATTACHMENT_KIND_IMAGE': ('dandy.application.agent.attachments.kinds', 'ATTACHMENT_KIND_IMAGE'),
    'ATTACHMENT_KIND_PROJECT_FILE': (
        'dandy.application.agent.attachments.kinds',
        'ATTACHMENT_KIND_PROJECT_FILE',
    ),
    'TurnAttachment': ('dandy.application.agent.attachments.kinds', 'TurnAttachment'),
    'SessionStore': ('dandy.application.agent.session_store', 'SessionStore'),
    'IdeCodingAgent': (
        'dandy_ide.infrastructure.intelligence.agents.coding_agent',
        'IdeCodingAgent',
    ),
    'save_flight_recording': ('dandy.infrastructure.recorder.flight', 'save_flight_recording'),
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


SESSION_NAME_SANITIZE_PATTERN = re.compile(r'[^a-zA-Z0-9_-]+')
_STOP_WAIT_POLL_SECONDS = 0.05
_STOP_WAIT_TIMEOUT_SECONDS = 15.0


def sanitize_agent_history(agent: object) -> int:
    """Drop an unclosed trailing tool round from an agent's history before a resumed turn."""
    sanitize_method = getattr(agent, 'sanitize_history', None)
    if callable(sanitize_method):
        return int(sanitize_method())
    history = getattr(agent, 'history', None)
    messages = getattr(history, 'messages', None)
    if not isinstance(messages, list) or not messages:
        return 0
    tail = messages[-1]
    role = getattr(tail, 'role', None)
    if role != 'tool' and not (role == 'assistant' and getattr(tail, 'tool_calls', None)):
        return 0
    original_len = len(messages)
    while messages:
        current = messages[-1]
        if getattr(current, 'role', None) == 'assistant' and not getattr(
            current, 'tool_calls', None
        ):
            break
        messages.pop()
    return original_len - len(messages)


def normalize_session_name(session_key: str | None) -> str | None:
    if not session_key or not session_key.strip():
        return None
    cleaned = SESSION_NAME_SANITIZE_PATTERN.sub('-', session_key.strip()).strip('-')
    if not cleaned:
        return None
    return f'ide-{cleaned}'


class DandyAgentRunner:
    """Runs coding-agent turns asynchronously with per-run cancellation and project scoping."""

    def __init__(self, config_name: str | None = None, max_tool_rounds: int | None = None) -> None:
        ensure_dandy_environment()
        self.config_name = config_name
        self.max_tool_rounds = max_tool_rounds
        self._futures: dict[str, AsyncFuture[object]] = {}
        self._run_tokens: dict[str, CancellationToken] = {}
        self._stopping_runs: list[tuple[AsyncFuture[object], object | None]] = []
        self._lock = threading.Lock()
        self._generation: int = 0
        self._active_token: CancellationToken | None = None
        self._activity: queue.Queue = queue.Queue()
        self._active_agent: object | None = None
        self._active_session_scope: tuple[Path, str | None, str] | None = None
        self._pending_steering: list[str] = []

    def steer(self, note: str) -> None:
        cleaned = note.strip()
        if not cleaned:
            return
        with self._lock:
            self._pending_steering.append(cleaned)

    def _drain_steering(self) -> str | None:
        with self._lock:
            if not self._pending_steering:
                return None
            notes = list(self._pending_steering)
            self._pending_steering.clear()
        return '\n'.join(f'- {note}' for note in notes)

    def reap_stopped(self) -> bool:
        agents_to_close: list[object] = []
        with self._lock:
            still_running: list[tuple[AsyncFuture[object], object | None]] = []
            for future, agent in self._stopping_runs:
                if future.done():
                    if agent is not None:
                        agents_to_close.append(agent)
                else:
                    still_running.append((future, agent))
            self._stopping_runs = still_running
            has_pending = bool(still_running)

        for agent in agents_to_close:
            self._close_agent(agent)
        return has_pending

    def start(
        self,
        prompt: str,
        working_directory: str = '',
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = EXECUTION_MODE_FULL,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        verify_on_finish: bool = True,
    ) -> str:
        ensure_dandy_environment()
        normalized_mode = (
            EXECUTION_MODE_QUICK if execution_mode == EXECUTION_MODE_QUICK else EXECUTION_MODE_FULL
        )
        project_root = Path(working_directory).resolve() if working_directory else Path.cwd()
        session_name = normalize_session_name(session_key)
        run_id = uuid.uuid4().hex
        run_token = CancellationToken()

        still_stopping = self.reap_stopped()
        with self._lock:
            run_generation = self._generation
            self._active_token = run_token
            self._pending_steering.clear()
            pending_stops = list(self._stopping_runs) if still_stopping else []

        if not pending_stops:
            with project_context_scope(project_root), cancellation_scope(run_token):
                agent = self._acquire_agent(
                    project_root, session_name, yolo=yolo, execution_mode=normalized_mode
                )
                sanitize_agent_history(agent)
                future = dandy.process_to_future(
                    self._run_turn,
                    agent,
                    prompt,
                    project_root,
                    session_name,
                    run_token,
                    run_generation,
                    tuple(image_paths),
                    tuple(file_paths),
                    verify_on_finish,
                )
            with self._lock:
                self._futures[run_id] = future
                self._run_tokens[run_id] = run_token
            return run_id

        with project_context_scope(project_root), cancellation_scope(run_token):
            future = dandy.process_to_future(
                self._wait_and_run_turn,
                prompt,
                project_root,
                session_name,
                yolo,
                run_token,
                run_generation,
                normalized_mode,
                tuple(image_paths),
                tuple(file_paths),
                verify_on_finish,
            )
        with self._lock:
            self._futures[run_id] = future
            self._run_tokens[run_id] = run_token
        return run_id

    def _wait_and_run_turn(
        self,
        prompt: str,
        project_root: Path,
        session_name: str | None,
        yolo: bool,
        run_token: CancellationToken,
        run_generation: int,
        execution_mode: str = EXECUTION_MODE_FULL,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        verify_on_finish: bool = True,
    ) -> object:
        deadline = time.monotonic() + _STOP_WAIT_TIMEOUT_SECONDS
        while self.reap_stopped():
            with self._lock:
                if self._generation != run_generation or run_token.is_cancelled:
                    error_message = 'Run stopped by user.'
                    raise DandyFlowError(error_message)
            if time.monotonic() >= deadline:
                error_message = (
                    'Previous halted agent run did not exit in time; try resuming again.'
                )
                raise RuntimeError(error_message)
            time.sleep(_STOP_WAIT_POLL_SECONDS)

        with self._lock:
            if self._generation != run_generation or run_token.is_cancelled:
                error_message = 'Run stopped by user.'
                raise DandyFlowError(error_message)

        with project_context_scope(project_root), cancellation_scope(run_token):
            agent = self._acquire_agent(
                project_root, session_name, yolo=yolo, execution_mode=execution_mode
            )
            sanitize_agent_history(agent)
        return self._run_turn(
            agent,
            prompt,
            project_root,
            session_name,
            run_token,
            run_generation,
            image_paths,
            file_paths,
            verify_on_finish,
        )

    def _acquire_agent(
        self,
        project_root: Path,
        session_name: str | None,
        *,
        yolo: bool,
        execution_mode: str = EXECUTION_MODE_FULL,
    ) -> object:
        scope = (project_root, session_name, execution_mode)
        if (
            self._active_agent is not None
            and session_name is not None
            and self._active_session_scope == scope
        ):
            return self._active_agent

        self._close_active_agent()
        agent = _lazy('IdeCodingAgent')(
            project_root,
            config_name=self.config_name,
            max_tool_rounds=self.max_tool_rounds,
            yolo=yolo,
            execution_mode=execution_mode,
        )
        if session_name is not None:
            self._try_load_session(agent, project_root, session_name)
            sanitize_agent_history(agent)
        self._active_agent = agent
        self._active_session_scope = scope
        return agent

    @staticmethod
    def _try_load_session(agent: object, project_root: Path, session_name: str) -> None:
        agent_external_error = _lazy('AgentExternalError')
        try:
            store = _lazy('SessionStore').for_project(project_root)
            saved_session = store.load(session_name)
            agent.load_session(saved_session)  # type: ignore[attr-defined]
        except (agent_external_error, OSError):
            return

    @staticmethod
    def _save_session_best_effort(
        agent: object, project_root: Path, session_name: str | None
    ) -> None:
        if session_name is None:
            return
        try:
            store = _lazy('SessionStore').for_project(project_root)
            store.save(session_name, agent.save_session())  # type: ignore[attr-defined]
        except Exception:
            # Declared best-effort boundary (verified-live): session snapshot persistence must never
            # replace the turn's own result or error.
            return

    @staticmethod
    def _build_attachments(
        project_root: Path, image_paths: tuple[str, ...], file_paths: tuple[str, ...] = ()
    ) -> list[object]:
        if not image_paths and not file_paths:
            return []
        attachment_cls = _lazy('TurnAttachment')
        image_kind = _lazy('ATTACHMENT_KIND_IMAGE')
        file_kind = _lazy('ATTACHMENT_KIND_PROJECT_FILE')
        resolved: list[object] = []
        for kind, raw_paths in ((image_kind, image_paths), (file_kind, file_paths)):
            for raw_path in raw_paths:
                cleaned = raw_path.strip()
                if not cleaned:
                    continue
                candidate = Path(cleaned)
                target = (
                    candidate if candidate.is_absolute() else project_root / candidate
                ).resolve()
                if target.is_relative_to(project_root) and target.is_file():
                    resolved.append(
                        attachment_cls(source_path=target, kind=kind, delivery_path=target)
                    )
        return resolved

    def _run_turn(
        self,
        agent: object,
        prompt: str,
        project_root: Path,
        session_name: str | None,
        run_token: CancellationToken,
        run_generation: int = 0,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        verify_on_finish: bool = True,
    ) -> object:
        failed_or_stopped = False
        try:
            with project_context_scope(project_root), cancellation_scope(run_token):
                set_edit_verification = getattr(agent, 'set_edit_verification_enabled', None)
                if callable(set_edit_verification):
                    set_edit_verification(verify_on_finish)
                reload_agents_md = getattr(agent, 'reload_agents_md', None)
                if callable(reload_agents_md):
                    reload_agents_md()
                attachments = self._build_attachments(project_root, image_paths, file_paths)
                turn_kwargs: dict[str, Any] = {
                    'progress_callback': self._activity.put,
                    'steering_provider': self._drain_steering,
                }
                if attachments:
                    turn_kwargs['attachments'] = attachments
                return agent.turn(prompt, **turn_kwargs)  # type: ignore[attr-defined]
        except DandyFlowError:
            failed_or_stopped = True
            raise
        except Exception:
            # Declared diagnostic boundary (verified-live): capture flight recording on any turn failure before re-raising.
            failed_or_stopped = True
            turn_number = getattr(agent, 'turn_count', 0)
            _lazy('save_flight_recording')(
                project_root, session_name or 'ide-task', f'turn-{turn_number}'
            )
            raise
        finally:
            if failed_or_stopped:
                sanitize_agent_history(agent)
            with self._lock:
                still_current = run_generation == self._generation
                no_newer_agent = self._active_agent is None or self._active_agent is agent
            if still_current or not failed_or_stopped or no_newer_agent:
                self._save_session_best_effort(agent, project_root, session_name)

    def poll(self, run_id: str) -> AgentResult | None:
        self.reap_stopped()
        with self._lock:
            future = self._futures.get(run_id)
        if future is None:
            return AgentResult(success=False, output='unknown run')
        if not future.done():
            return None
        with self._lock:
            self._futures.pop(run_id, None)
            self._run_tokens.pop(run_id, None)
        try:
            agent_output = future.get_result()
        except DandyFlowError as stop_error:
            return AgentResult(success=False, output=str(stop_error), stopped=True)
        except Exception as error:
            # Declared worker boundary (verified-live): agent future errors report as failed AgentResult instead of crashing the UI loop.
            record_diagnostic_exception('DandyAgentRunner', error, context=f'run={run_id[:8]}')
            return AgentResult(success=False, output=f'{type(error).__name__}: {error}')
        text = getattr(agent_output, 'text', str(agent_output))
        return AgentResult(success=True, output=text, deviations=extract_deviations(text))

    def drain_activity(self) -> list[ActivityBeat]:
        self.reap_stopped()
        return drain_beats(self._activity)

    def stop(self) -> None:
        tokens_to_cancel: list[CancellationToken] = []
        with self._lock:
            self._generation += 1
            if self._active_token is not None:
                tokens_to_cancel.append(self._active_token)
                self._active_token = None
            active_agent = self._active_agent
            self._active_agent = None
            self._active_session_scope = None
            pending_futures = list(self._futures.values())
            tokens_to_cancel.extend(self._run_tokens.values())
            self._futures.clear()
            self._run_tokens.clear()
            self._pending_steering.clear()
            if pending_futures:
                for index, future in enumerate(pending_futures):
                    self._stopping_runs.append((future, active_agent if index == 0 else None))
                active_agent = None

        for token in tokens_to_cancel:
            token.cancel()
        if active_agent is not None:
            self._close_agent(active_agent)

    def reset_session(self, session_key: str | None = None) -> None:
        if session_key is None:
            self._close_active_agent()
            return
        target_name = normalize_session_name(session_key)
        if self._active_session_scope is not None and self._active_session_scope[1] == target_name:
            self._close_active_agent()

    @property
    def has_pending_workers(self) -> bool:
        if self.reap_stopped():
            return True
        with self._lock:
            return any(not future.done() for future in self._futures.values())

    def close(self, wait_timeout: float = 2.0) -> None:
        self.stop()
        deadline = time.monotonic() + max(0.0, wait_timeout)
        while self.reap_stopped():
            if time.monotonic() >= deadline:
                break
            time.sleep(_STOP_WAIT_POLL_SECONDS)
        self._close_active_agent()

    @staticmethod
    def _close_agent(agent: object) -> None:
        close_method = getattr(agent, 'close', None)
        if callable(close_method):
            # Declared best-effort boundary (verified-live): agent teardown errors during cleanup must not block shutdown.
            with contextlib.suppress(Exception):
                close_method()

    def _close_active_agent(self) -> None:
        if self._active_agent is not None:
            self._close_agent(self._active_agent)
        self._active_agent = None
        self._active_session_scope = None
