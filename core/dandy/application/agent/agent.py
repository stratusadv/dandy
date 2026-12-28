from __future__ import annotations

import traceback
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Sequence

from pydantic import ValidationError

from dandy.application.agent.attachments import (
    ATTACHMENT_KIND_AUDIO,
    ATTACHMENT_KIND_IMAGE,
    TurnAttachment,
    attachments_token_count,
)
from dandy.application.agent.compaction import summarize_and_compact_history
from dandy.application.agent.exceptions import AgentExternalError, AgentUsageError
from dandy.application.agent.intel import (
    TURN_LOG_ENTRY_LIMIT,
    TURN_OUTCOME_ERROR,
    TURN_OUTCOME_STOPPED,
    TURN_OUTCOME_SUCCESS,
    AgentSession,
    AgentTurnIntel,
    TurnErrorIntel,
    TurnOutcomeIntel,
)
from dandy.application.agent.prompts import continuation_prompt
from dandy.domain.guard.defaults import default_guards
from dandy.domain.guard.guard import GuardChain
from dandy.domain.message.compaction import (
    DEFAULT_CONTEXT_WINDOW,
    compaction_target_tokens,
    compaction_trigger_tokens,
    drop_incomplete_tool_round,
)
from dandy.domain.message.history import MessageHistory
from dandy.domain.prompt.prompt import Prompt
from dandy.domain.request.exceptions import LlmExternalError
from dandy.domain.skill.skill import BaseSkill, to_skill_instances
from dandy.domain.tokens.estimate import get_estimated_token_count_for_string
from dandy.domain.tool.beat import StoryBeat
from dandy.shared.cancellation import CancellationToken, cancellation_scope, check_cancelled
from dandy.shared.context import project_context_scope
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.utils import truncate_output

if TYPE_CHECKING:
    from dandy.application.bot.bot import Bot
    from dandy.application.llm.service import LlmService
    from dandy.domain.guard.guard import Guard
    from dandy.domain.intel.typing import IntelType
    from dandy.domain.message.message import Message
    from dandy.domain.skill.skill import SkillType
    from dandy.domain.tool.policy import ToolPolicy
    from dandy.domain.tool.tool import ToolType

# measured: with a finite round cap the guard chain never got a chance to steer
# a stuck model before the loop simply gave up; the RepeatGuard and the
# ContextPressureGuard bound a degenerate loop or an over-window conversation,
# so no fixed round count is needed to protect the API budget. Pass a finite
# max_tool_rounds to a specific Agent to cap its turns anyway.
AGENT_MAX_TOOL_ROUNDS_DEFAULT = None


class Agent:
    """A stateful agent built around a Bot, designed to be looped.

    A turn is one exchange: a message goes in, the agent works (possibly across
    many tool rounds), and a final answer comes out; the conversation
    accumulates in the agent's history. run drives turns until the agent's
    result signals the request is done or the turn budget is exhausted.
    """

    def __init__(
        self,
        bot: Bot,
        tools: list[ToolType] | None = None,
        skills: list[SkillType] | None = None,
        max_turns: int | None = None,
        max_tool_rounds: int | None = AGENT_MAX_TOOL_ROUNDS_DEFAULT,
        intel_class: type[IntelType] | None = None,
        guards: Sequence[Guard] | None = None,
        project_base_path: Path | str | None = None,
        cancellation_token: CancellationToken | None = None,
        tool_policy: ToolPolicy | None = None,
    ) -> None:
        self.bot: Bot = bot
        self.tools: list[ToolType] | None = tools
        self.skills: list[BaseSkill] = to_skill_instances(skills)
        self.max_turns: int | None = max_turns
        self.max_tool_rounds: int | None = max_tool_rounds
        self.intel_class: type[IntelType] = intel_class or AgentTurnIntel
        self.project_base_path: Path | None = (
            Path(project_base_path) if project_base_path is not None else None
        )
        self.cancellation_token: CancellationToken | None = cancellation_token
        self.tool_policy: ToolPolicy | None = tool_policy
        # measured: with per-loop guards the repeat counts restarted every turn,
        # so a model stuck across turns in a day-long session never tripped them,
        # and the turn boundaries had no watcher at all. Guards live for the
        # conversation, not for one tool loop.
        self.guards: list[Guard] = list(guards) if guards is not None else default_guards()
        self.history: MessageHistory = MessageHistory()
        self.max_context_tokens: int = self._resolve_context_size()
        self.last_request: str | None = None
        self._guard_chain: GuardChain = GuardChain(self.guards)
        self._turn_count: int = 0
        self._pending_turn_note: str | None = None
        self.last_turn_outcome: str | None = None
        self.last_turn_error: TurnErrorIntel | None = None
        self.turn_log: list[TurnOutcomeIntel] = []
        self.interrupted_round: list[Message] = []

        if self.skills:
            self.bot.llm.skills.register(self.skills)
            self.bot.llm.append_system_prompt(self.bot.llm.skills.system_prompt_section())

    def _resolve_context_size(self) -> int:
        """The bot's LLM config ``CONTEXT_SIZE``, or a safe default."""
        context_size = self.bot.llm.config.context_size
        return context_size if context_size > 0 else DEFAULT_CONTEXT_WINDOW

    @property
    def llm(self) -> LlmService:
        return self.bot.llm

    @property
    def turn_count(self) -> int:
        """How many turns this conversation has run (reset by ``clear()``)."""
        return self._turn_count

    def turn(
        self,
        message: Prompt | str | None = None,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
        tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
        attachments: list[TurnAttachment] | None = None,
        cancellation_token: CancellationToken | None = None,
        steering_provider: Callable[[], str | None] | None = None,
    ) -> IntelType:
        """Run one exchange: prepare, compact, work through any tool rounds, return the answer.

        The conversation accumulates in ``self.history`` across turns. When
        ``tool_call_callback`` is given, it is called once per executed tool
        call with the tool name and its validated keyword arguments. The
        agent's guards (when given) watch the turn boundaries: a turn-start
        failure stops the turn before any LLM spend, and a combined
        turn-end ``note`` is appended to the next ``run()`` continuation.
        ``attachments`` join the incoming message: image and audio
        attachments become native content parts on the same user message,
        and project-file attachments are named in the message text for the
        agent to read with its tools.
        """
        active_token = (
            cancellation_token if cancellation_token is not None else self.cancellation_token
        )
        with ExitStack() as scope_stack:
            if self.project_base_path is not None:
                scope_stack.enter_context(project_context_scope(self.project_base_path))
            if active_token is not None:
                scope_stack.enter_context(cancellation_scope(active_token))

            return self._execute_turn(
                message=message,
                progress_callback=progress_callback,
                verbose_callback=verbose_callback,
                tool_call_callback=tool_call_callback,
                attachments=attachments,
                steering_provider=steering_provider,
            )

    def _execute_turn(
        self,
        message: Prompt | str | None = None,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
        tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
        attachments: list[TurnAttachment] | None = None,
        steering_provider: Callable[[], str | None] | None = None,
    ) -> IntelType:
        phase = 'start'

        try:
            self._raise_if_stopped()

            self._turn_count += 1
            self.last_request = self._message_as_str(message)
            self.max_context_tokens = self._resolve_context_size()
            phase = 'prepare'
            message = self._prepare_message(message, progress_callback, verbose_callback)
            phase = 'guard_start'
            self._watch_turn_start(message, verbose_callback)
            attachments = attachments or []
            incoming_tokens = self._incoming_token_count(message) + attachments_token_count(
                attachments
            )
            phase = 'compaction'
            self._compact_history_for_next_message(
                message, progress_callback, incoming_token_count=incoming_tokens
            )
            phase = 'context_fit'
            self._ensure_history_fits(message, attachments, incoming_token_count=incoming_tokens)

            prompt = message

            if attachments:
                self._append_attachment_message(message, attachments)
                prompt = None

            phase = 'tool_loop'
            result = self.bot.llm.tools.prompt_to_intel(
                prompt=prompt,
                tools=self.tools,
                intel_class=self.intel_class,
                message_history=self.history,
                replace_message_history=True,
                progress_callback=progress_callback,
                verbose_callback=verbose_callback,
                tool_call_callback=tool_call_callback,
                max_tool_iterations=self.max_tool_rounds,
                guards=self.guards,
                tool_policy=self.tool_policy,
                steering_provider=steering_provider,
            )

            phase = 'guard_end'
            self._watch_turn_end(result, verbose_callback)
        except (RunStoppedError, KeyboardInterrupt) as error:
            self._quarantine_interrupted_round()
            self._record_turn_outcome(TURN_OUTCOME_STOPPED, error, phase)
            raise
        except Exception as error:
            # Declared boundary: quarantine and outcome logging must run for
            # any failure kind (a skipped quarantine leaves dangling tool_calls
            # that 400 the replayed session), and the DDD contracts forbid
            # naming the infrastructure exception types this layer can raise.
            self._quarantine_interrupted_round()
            self._record_turn_outcome(TURN_OUTCOME_ERROR, error, phase)
            raise
        else:
            self._record_turn_outcome(TURN_OUTCOME_SUCCESS)

        return result

    def sanitize_history(self) -> int:
        """Drop an incomplete trailing tool round from ``self.history`` and return drop count."""
        return len(drop_incomplete_tool_round(self.history))

    def _quarantine_interrupted_round(self) -> None:
        """Drop an incomplete trailing tool round when a turn ends badly.

        A stop or error mid tool round leaves a tool-call declaration whose
        results never arrived; replaying that round would 400 on strict
        endpoints, so it is removed from the live history the moment the turn
        fails (not only at ``save_session``) and preserved in
        ``interrupted_round`` as evidence for the next turn's summary note.
        """
        dropped_messages = drop_incomplete_tool_round(self.history)

        if dropped_messages:
            self.interrupted_round = [*self.interrupted_round, *dropped_messages]

    @staticmethod
    def _raise_if_stopped() -> None:
        check_cancelled()

    def _record_turn_outcome(
        self, outcome: str, error: BaseException | None = None, phase: str = ''
    ) -> None:
        """Record how the turn ended so the session snapshot can carry it."""
        self.last_turn_outcome = outcome
        self.last_turn_error = None

        if error is not None:
            traceback_text = (
                truncate_output(''.join(traceback.format_exception(error)))
                if outcome == TURN_OUTCOME_ERROR
                else ''
            )
            self.last_turn_error = TurnErrorIntel(
                error_type=type(error).__name__,
                message=str(error),
                traceback_text=traceback_text,
                turn_number=self._turn_count,
                phase=phase,
            )

        self.turn_log.append(
            TurnOutcomeIntel(
                turn_number=self._turn_count,
                outcome=outcome,
                error_type=self.last_turn_error.error_type if self.last_turn_error else None,
                error_message=self.last_turn_error.message if self.last_turn_error else None,
            )
        )
        del self.turn_log[:-TURN_LOG_ENTRY_LIMIT]

    def _prepare_message(
        self,
        message: Prompt | str | None,
        _progress_callback: Callable[[StoryBeat], None] | None = None,
        _verbose_callback: Callable[[str], None] | None = None,
    ) -> Prompt | str | None:
        """Subclass hook to shape the incoming message before it goes to the bot."""
        return message

    def _append_attachment_message(
        self, message: Prompt | str | None, attachments: list[TurnAttachment]
    ) -> None:
        """Add the incoming message to the history together with its attachments.

        Image and audio attachments join the message as native content parts
        on the same user message (the LLM sees them as one turn of input);
        project-file attachments are already copied into the project and are
        named in the message text so the agent reads them with its tools.
        """
        text = self._message_as_str(message) or ''
        image_file_paths = [
            attachment.delivery_path or attachment.source_path
            for attachment in attachments
            if attachment.kind == ATTACHMENT_KIND_IMAGE
        ]
        audio_file_paths = [
            attachment.delivery_path or attachment.source_path
            for attachment in attachments
            if attachment.kind == ATTACHMENT_KIND_AUDIO
        ]

        for attachment in attachments:
            if attachment.kind == 'project_file' and attachment.delivery_path:
                text = f'{text}\nRead the attached file at {attachment.delivery_path}.'

        self.history.add_message(
            role='user',
            text=text or None,
            image_file_paths=image_file_paths,
            audio_file_paths=audio_file_paths,
        )

    def _watch_turn_start(
        self, message: Prompt | str | None, verbose_callback: Callable[[str], None] | None
    ) -> None:
        """Run the turn-start guards; a failure stops the turn before any LLM spend."""
        try:
            self._guard_chain.on_turn_start(
                turn_number=self._turn_count,
                message=message,
                history_token_count=self.history.estimated_token_count,
                context_window=self.max_context_tokens,
                verbose_callback=verbose_callback,
            )
        except LlmExternalError as error:
            raise AgentExternalError(str(error)) from error

    def _watch_turn_end(
        self, result: IntelType, verbose_callback: Callable[[str], None] | None
    ) -> None:
        """Run the turn-end guards; a combined note steers the next run() continuation."""
        try:
            outcome = self._guard_chain.on_turn_end(
                turn_number=self._turn_count,
                result=result,
                history_token_count=self.history.estimated_token_count,
                context_window=self.max_context_tokens,
                verbose_callback=verbose_callback,
            )
        except LlmExternalError as error:
            raise AgentExternalError(str(error)) from error

        if outcome.note is not None:
            self._pending_turn_note = outcome.note

    def _continuation_with_pending_note(self) -> Prompt:
        continuation = continuation_prompt()

        if self._pending_turn_note is not None:
            continuation.text(self._pending_turn_note)
            self._pending_turn_note = None

        return continuation

    def _ensure_history_fits(
        self,
        message: Prompt | str | None,
        attachments: list[TurnAttachment] | None = None,
        *,
        incoming_token_count: int | None = None,
    ) -> None:
        """Fail clearly when compaction could not bring the conversation under the window.

        Compaction drops everything it can drop and then gives up without
        raising; when what remains still exceeds the whole context window no
        valid request can be built, so callers see this instead of an opaque
        provider 400.
        """
        incoming_tokens = (
            incoming_token_count
            if incoming_token_count is not None
            else self._incoming_token_count(message) + attachments_token_count(attachments or [])
        )
        history_tokens = self.history.estimated_token_count
        total_token_count = history_tokens + incoming_tokens

        if total_token_count <= self.max_context_tokens:
            return

        error_message = (
            f'The conversation ({history_tokens} tokens) plus your '
            f'message still exceeds the {self.max_context_tokens} token context window '
            'after dropping everything droppable. Clear the conversation and retry, '
            'with a shorter message if possible.'
        )
        raise AgentExternalError(error_message)

    def run(
        self,
        request: Prompt | str,
        is_done: Callable[[IntelType], bool] | None = None,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
        tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> IntelType:
        """Drive turns until the request is complete or the turn budget is exhausted.

        The first turn receives the request; later turns receive a
        continuation nudge. Completion comes from ``is_done(result)`` when
        given, otherwise from a ``done`` field on the turn result.
        """
        if is_done is None and not self._has_done_field():
            message = (
                f'Agent.run cannot tell when the request is complete: '
                f'{self.intel_class.__name__} has no `done` field and no `is_done` '
                f'callback was given.'
            )
            raise AgentUsageError(message)

        self._pending_turn_note = None

        result = self.turn(
            request,
            progress_callback=progress_callback,
            verbose_callback=verbose_callback,
            tool_call_callback=tool_call_callback,
            cancellation_token=cancellation_token,
        )
        turn_count = 1

        while not self._is_done(result, is_done):
            check_cancelled(
                cancellation_token if cancellation_token is not None else self.cancellation_token
            )

            if self.max_turns is not None and turn_count >= self.max_turns:
                message = (
                    f'Agent gave up after {self.max_turns} turns without the request '
                    f'being complete.'
                )
                raise AgentExternalError(message)

            result = self.turn(
                self._continuation_with_pending_note(),
                progress_callback=progress_callback,
                verbose_callback=verbose_callback,
                tool_call_callback=tool_call_callback,
                cancellation_token=cancellation_token,
            )
            turn_count += 1

        return result

    def clear(self) -> None:
        """Reset the conversation history, the bot, and the guard state."""
        self.history = MessageHistory()
        self.last_request = None
        self.bot.reset()
        self._turn_count = 0
        self._pending_turn_note = None
        self.last_turn_outcome = None
        self.last_turn_error = None
        self.turn_log = []
        self.interrupted_round = []

        for guard in self.guards:
            guard.reset()

    def save_session(self) -> AgentSession:
        """Snapshot the conversation and LLM context for later loading.

        A crash mid tool round can leave the history ending on a tool-call
        declaration whose results never arrived; that round is invalid on
        the wire, so it is dropped from the live history before the snapshot
        and the next turn continues from a well-formed conversation. The
        dropped round joins the snapshot's ``interrupted_round`` alongside any
        round an earlier failed turn already quarantined, so the evidence for a
        conversation that failed repeatedly is not silently replaced.
        """
        dropped_messages = drop_incomplete_tool_round(self.history)

        if dropped_messages:
            self.interrupted_round = [*self.interrupted_round, *dropped_messages]

        return AgentSession(
            messages=list(self.history.messages),
            last_request=self.last_request,
            model=self.bot.llm.config.model,
            config=self.bot.llm.config.name,
            token_count=self.history.estimated_token_count,
            last_turn_outcome=self.last_turn_outcome,
            last_error=self.last_turn_error,
            turn_log=list(self.turn_log),
            interrupted_round=list(self.interrupted_round),
            activated_skills=self.bot.llm.skills.activated_names,
            activated_mcp_servers=self.bot.llm.mcp.activated_names,
        )

    def load_session(self, session: AgentSession) -> None:
        """Replace the conversation with a saved snapshot and reset the bot."""
        sanitized_messages = self._sanitize_restored_messages(list(session.messages))
        self.history = MessageHistory(messages=sanitized_messages)
        self.last_request = session.last_request
        self.last_turn_outcome = session.last_turn_outcome
        self.last_turn_error = session.last_error
        self.turn_log = list(session.turn_log)
        self.interrupted_round = list(session.interrupted_round)
        self._turn_count = max((entry.turn_number for entry in self.turn_log), default=0)

        # verified-live: the reset below clears the skill load bookkeeping, but
        # the restored history already tells the model which skill prompts it has
        # read and which gated skill tools are live, so the registry state must
        # be rebuilt from the saved snapshot or those tools vanish mid-run.
        self.bot.reset()
        self.bot.llm.skills.restore_activated(session.activated_skills)
        self.bot.llm.mcp.restore_activated(session.activated_mcp_servers)

    def _sanitize_restored_messages(self, messages: list) -> list:
        """Drop out-of-project `media_path` references on session restore."""
        if self.project_base_path is None:
            return messages
        resolved_root = self.project_base_path.resolve()
        for message in messages:
            content = getattr(message, 'content', None)
            if not isinstance(content, list):
                continue
            for part in content:
                media_path = getattr(part, 'media_path', None)
                if not isinstance(media_path, str) or not media_path:
                    continue
                try:
                    resolved_media = Path(media_path).expanduser().resolve()
                except OSError:
                    resolved_media = None
                if resolved_media is None or not resolved_media.is_relative_to(resolved_root):
                    part.type = 'text'
                    part.text = '[media attachment outside project root omitted on restore]'
                    part.media_path = None
                    part.image_url = None
                    part.input_audio = None
        return messages

    def save_session_json(self) -> str:
        """The conversation snapshot as a JSON string for external storage."""
        return self.save_session().model_dump_json()

    def load_session_json(self, session_json: str) -> None:
        """Replace the conversation with a snapshot from save_session_json."""
        try:
            session = AgentSession.model_validate_json(session_json)
        except ValidationError:
            message = 'The session JSON is not a valid agent session snapshot.'
            raise AgentExternalError(message) from None

        self.load_session(session)

    def _has_done_field(self) -> bool:
        return 'done' in getattr(self.intel_class, 'model_fields', {})

    def _is_done(self, result: IntelType, is_done: Callable[[IntelType], bool] | None) -> bool:
        if is_done is not None:
            return bool(is_done(result))

        return bool(getattr(result, 'done', False))

    def _message_as_str(self, message: Prompt | str | None) -> str | None:
        if message is None:
            return None

        if isinstance(message, Prompt):
            return message.to_str()

        return message

    def _incoming_token_count(self, message: Prompt | str | None) -> int:
        if message is None:
            return 0

        if isinstance(message, Prompt):
            return message.estimated_token_count

        return get_estimated_token_count_for_string(message)

    def _compaction_target_token_count(self) -> int:
        """A fraction of the max context (capped at 256k), reserving headroom for output."""
        return compaction_target_tokens(self.max_context_tokens)

    def _compaction_trigger_token_count(self) -> int:
        """The higher fraction at which compaction kicks in, above the target."""
        return max(
            self._compaction_target_token_count() + 1,
            compaction_trigger_tokens(self.max_context_tokens),
        )

    def _compact_history_for_next_message(
        self,
        message: Prompt | str | None,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        *,
        incoming_token_count: int | None = None,
    ) -> None:
        incoming_tokens = (
            incoming_token_count
            if incoming_token_count is not None
            else self._incoming_token_count(message)
        )
        target_token_count = max(1, self._compaction_target_token_count() - incoming_tokens)
        trigger_token_count = self._compaction_trigger_token_count() - incoming_tokens
        current_token_count = self.history.estimated_token_count

        if current_token_count <= trigger_token_count:
            return

        if progress_callback is not None:
            progress_callback(
                StoryBeat(
                    description='... Compacting my thoughts into a more manageable size',
                    kind='compaction',
                )
            )

        summarize_and_compact_history(self.history, target_token_count)
