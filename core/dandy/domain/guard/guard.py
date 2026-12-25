from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, ClassVar, Sequence

from dandy.domain.request.exceptions import LlmExternalError

if TYPE_CHECKING:
    from dandy.domain.intel.typing import IntelType
    from dandy.domain.prompt.prompt import Prompt

# measured: across thousands of distinct tool calls a long-lived agent's
# per-guard signature tables grew without bound.
MAX_TRACKED_SIGNATURES = 10_000


def bump_signature_count(counts: dict[str, int], signature: str) -> int:
    """Count one sighting of a signature, keeping the table bounded.

    A signature seen again is moved to the end, so eviction drops the least
    recently sighted entry rather than the oldest one ever recorded: a hot
    signature that had already accumulated corrections must not age out of the
    table and silently restart its count.
    """
    if signature in counts:
        counts[signature] += 1
        counts.move_to_end(signature)
        return counts[signature]

    if len(counts) >= MAX_TRACKED_SIGNATURES:
        counts.popitem(last=False)

    counts[signature] = 1

    return 1


@dataclass(frozen=True)
class GuardEvent:
    """One observed moment in a tool loop, everything a guard may need.

    Tool call events carry the executed call (name, validated arguments,
    result text, round number) plus the loop's context pressure (the
    conversation's estimated token count for that round, measured once before
    its first request and refreshed if the round compacts, against the resolved
    context window), so guards that watch the conversation shape can run off the
    same event stream as guards that watch the calls themselves and every guard
    in a round sees one agreed conversation size.
    """

    tool_name: str
    arguments: dict
    result_text: str
    round_number: int
    history_token_count: int
    context_window: int


@dataclass
class GuardOutcome:
    """A guard's verdict on one event.

    ``note`` is a steering text to append to the tool result fed back to the
    model (the live course correction), ``compact`` asks the loop to compact
    the conversation before the next LLM round, ``failure_message`` stops the
    loop (raised by the chain as ``LlmExternalError``), and ``verbose_line``
    is an optional debug line for the loop's verbose callback.
    """

    note: str | None = None
    compact: bool = False
    failure_message: str | None = None
    verbose_line: str | None = None


class Guard:
    """A watcher over an agent's tool loop and turn boundaries that
    course-corrects the model's behavior.

    Guards are middleware for the loop: each one observes the same events
    (turn starts, round starts, executed tool calls, turn ends) and returns a
    verdict. A guard that sees the same signature trip it again after it
    already issued a correction for that signature counts an identical
    failure: the correction did not change the behavior. Identical failures
    piling up is what fails the loop, so a stuck model costs a bounded number
    of rounds instead of burning the whole tool-iteration cap.

    Subclasses set ``name`` (used in loop error messages) and implement the
    hooks they care about; a hook that is not implemented stays a no-op, so a
    guard can watch only one kind of event.
    """

    name: ClassVar[str] = 'guard'

    def __init__(self) -> None:
        self._corrections_issued: OrderedDict[str, int] = OrderedDict()

    def observe(self, event: GuardEvent) -> GuardOutcome:  # noqa: ARG002
        """Watch one executed tool call and return the correction to apply."""
        return GuardOutcome()

    def on_round_start(self, history_token_count: int, context_window: int) -> GuardOutcome:  # noqa: ARG002
        """Watch the loop's context pressure at the start of a round."""
        return GuardOutcome()

    def on_turn_start(
        self,
        turn_number: int,  # noqa: ARG002
        message: Prompt | str | None,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        """Watch a turn start: after the message is prepared, before any LLM spend."""
        return GuardOutcome()

    def on_turn_end(
        self,
        turn_number: int,  # noqa: ARG002
        result: IntelType,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        """Watch a turn end, with the turn's final result.

        A ``note`` verdict steers the next turn: the agent appends the
        combined note to the continuation prompt of the next ``run()`` turn.
        """
        return GuardOutcome()

    def on_final_response(
        self,
        result: IntelType,  # noqa: ARG002
        round_number: int,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        """Watch a model's proposed final response before exiting the tool loop.

        Returning a ``note`` feeds that steering message back into the loop so
        the model can take one more action (for example, running verification
        checks after editing files) before finalizing.
        """
        return GuardOutcome()

    def reset(self) -> None:
        """Clear the state this guard has accumulated so far.

        ``Agent.clear()`` calls this on every guard it was given, so a fresh
        conversation starts from clean guard state. Subclasses clear their
        own state and call ``super().reset()``.
        """
        self._corrections_issued = OrderedDict()

    def record_correction(self, signature: str) -> int:
        """Count a correction issued for a signature and return the new count.

        A signature that re-trips a guard after a correction was already
        issued for it is an identical failure: the correction did not change
        the behavior, and repeated identical failures are what fail the loop.
        """
        return bump_signature_count(self._corrections_issued, signature)


class GuardChain:
    """Run an ordered set of guards over one tool loop and one agent conversation.

    Every guard sees every event; the chain raises ``LlmExternalError``
    the moment any guard reports a failure (before the next HTTP call on
    loop events, before any LLM spend on turn events), appends every guard's
    steering notes to the tool result fed back to the model, and forwards any
    guard's compaction request to the loop. On turn events the combined
    ``note`` is returned to the caller (the agent appends it to the next
    ``run()`` continuation); ``compact`` is ignored there, because the
    agent's pre-turn compaction and the round-start context guard already
    govern window pressure.
    """

    def __init__(self, guards: Sequence[Guard]) -> None:
        self._guards: list[Guard] = list(guards)

    def on_round_start(self, history_token_count: int, context_window: int) -> GuardOutcome:
        """Watch a round start through every guard; returns the combined verdict."""
        outcome = GuardOutcome()

        for guard in self._guards:
            guard_outcome = guard.on_round_start(history_token_count, context_window)

            if guard_outcome.failure_message:
                raise LlmExternalError(guard_outcome.failure_message)

            if guard_outcome.compact:
                outcome.compact = True

        return outcome

    def on_turn_start(
        self,
        turn_number: int,
        message: Prompt | str | None,
        history_token_count: int,
        context_window: int,
        verbose_callback: Callable[[str], None] | None = None,
    ) -> GuardOutcome:
        """Watch a turn start through every guard; returns the combined verdict."""
        outcome = GuardOutcome()

        for guard in self._guards:
            guard_outcome = guard.on_turn_start(
                turn_number, message, history_token_count, context_window
            )

            if guard_outcome.failure_message:
                raise LlmExternalError(guard_outcome.failure_message)

            if guard_outcome.verbose_line and verbose_callback is not None:
                verbose_callback(guard_outcome.verbose_line)

            if guard_outcome.note is not None:
                outcome.note = (
                    f'{outcome.note}{guard_outcome.note}'
                    if outcome.note is not None
                    else guard_outcome.note
                )

        return outcome

    def on_turn_end(
        self,
        turn_number: int,
        result: IntelType,
        history_token_count: int,
        context_window: int,
        verbose_callback: Callable[[str], None] | None = None,
    ) -> GuardOutcome:
        """Watch a turn end through every guard; returns the combined verdict."""
        outcome = GuardOutcome()

        for guard in self._guards:
            guard_outcome = guard.on_turn_end(
                turn_number, result, history_token_count, context_window
            )

            if guard_outcome.failure_message:
                raise LlmExternalError(guard_outcome.failure_message)

            if guard_outcome.verbose_line and verbose_callback is not None:
                verbose_callback(guard_outcome.verbose_line)

            if guard_outcome.note is not None:
                outcome.note = (
                    f'{outcome.note}{guard_outcome.note}'
                    if outcome.note is not None
                    else guard_outcome.note
                )

        return outcome

    def on_final_response(
        self,
        result: IntelType,
        round_number: int,
        history_token_count: int,
        context_window: int,
        verbose_callback: Callable[[str], None] | None = None,
    ) -> GuardOutcome:
        """Watch a proposed final response through every guard before leaving the loop."""
        outcome = GuardOutcome()

        for guard in self._guards:
            guard_outcome = guard.on_final_response(
                result, round_number, history_token_count, context_window
            )

            if guard_outcome.failure_message:
                raise LlmExternalError(guard_outcome.failure_message)

            if guard_outcome.verbose_line and verbose_callback is not None:
                verbose_callback(guard_outcome.verbose_line)

            if guard_outcome.note is not None:
                outcome.note = (
                    f'{outcome.note}\n\n{guard_outcome.note}'
                    if outcome.note is not None
                    else guard_outcome.note
                )

        return outcome

    def on_tool_call(
        self, event: GuardEvent, verbose_callback: Callable[[str], None] | None = None
    ) -> str:
        """Watch an executed tool call through every guard.

        Returns the result text to feed back to the model with any steering
        notes appended, and raises ``LlmExternalError`` when a guard fails
        the loop.
        """
        result_text = event.result_text

        for guard in self._guards:
            guard_outcome = guard.observe(event)

            if guard_outcome.failure_message:
                raise LlmExternalError(guard_outcome.failure_message)

            if guard_outcome.verbose_line and verbose_callback is not None:
                verbose_callback(guard_outcome.verbose_line)

            if guard_outcome.note:
                result_text += guard_outcome.note

        return result_text
