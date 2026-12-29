from __future__ import annotations

from dandy.domain.guard.guard import Guard, GuardEvent, GuardOutcome

_MUTATING_FILE_TOOLS: frozenset[str] = frozenset(
    {'edit_file', 'write_file', 'delete_file', 'search_and_replace'}
)
_VERIFICATION_TOOLS: frozenset[str] = frozenset({'run_tests', 'run_command'})


class ScoutWrapUpGuard(Guard):
    """Softly nudges ``IdeScoutAgent`` to submit its brief after deep exploration.

    Never raises a hard iteration error so complex tasks can dig deeper when
    genuinely needed; instead injects a gentle wrap-up note on milestone rounds
    until ``submit_task_brief`` has been called.
    """

    name = 'scout wrap-up'

    def __init__(self, nudge_rounds: tuple[int, ...] = (6, 12, 18)) -> None:
        super().__init__()
        self._nudge_rounds: frozenset[int] = frozenset(nudge_rounds)
        self._nudged_rounds: set[int] = set()
        self._submitted: bool = False

    def reset(self) -> None:
        super().reset()
        self._nudged_rounds.clear()
        self._submitted = False

    def observe(self, event: GuardEvent) -> GuardOutcome:
        if event.tool_name == 'submit_task_brief':
            if not event.result_text.startswith('Error:'):
                self._submitted = True
            return GuardOutcome()
        if (
            not self._submitted
            and event.round_number in self._nudge_rounds
            and event.round_number not in self._nudged_rounds
        ):
            self._nudged_rounds.add(event.round_number)
            return GuardOutcome(
                note=(
                    f'\n\n[Note: you have completed {event.round_number} reconnaissance rounds. '
                    'If you have located the key files, symbols, and relevant test targets for '
                    'this task, call `submit_task_brief` now so the coding agent can start '
                    'immediately. Otherwise, focus only on what is still unknown.]'
                )
            )
        return GuardOutcome()


class ZeroStateWrapUpGuard(Guard):
    """Softly nudges ``IdeZeroStateAgent`` to submit its zero-state analysis after milestone rounds.

    Never raises a hard iteration error so complex specs can inspect deeper when
    needed; instead injects a gentle wrap-up reminder on milestone rounds until
    ``submit_zero_state`` has been called.
    """

    name = 'zero-state wrap-up'

    def __init__(self, nudge_rounds: tuple[int, ...] = (6, 12, 18)) -> None:
        super().__init__()
        self._nudge_rounds: frozenset[int] = frozenset(nudge_rounds)
        self._nudged_rounds: set[int] = set()
        self._submitted: bool = False

    def reset(self) -> None:
        super().reset()
        self._nudged_rounds.clear()
        self._submitted = False

    def observe(self, event: GuardEvent) -> GuardOutcome:
        if event.tool_name == 'submit_zero_state':
            if not event.result_text.startswith('Error:'):
                self._submitted = True
            return GuardOutcome()
        if (
            not self._submitted
            and event.round_number in self._nudge_rounds
            and event.round_number not in self._nudged_rounds
        ):
            self._nudged_rounds.add(event.round_number)
            return GuardOutcome(
                note=(
                    f'\n\n[Note: you have completed {event.round_number} reconnaissance rounds. '
                    'If you have observed the key files, symbols, and existing behavior for '
                    'this specification, call `submit_zero_state` now with your verified facts, '
                    'concise end state, criteria, and mapped files. Otherwise focus only on '
                    'what is still unknown.]'
                )
            )
        return GuardOutcome()


class ValidatorWrapUpGuard(Guard):
    """Softly nudges ``IdeValidatorAgent`` to wrap up verification after milestone rounds.

    Never raises a hard iteration error so thorough verification can continue
    when needed; instead injects a gentle wrap-up reminder on milestone rounds.
    """

    name = 'validator wrap-up'

    def __init__(self, nudge_rounds: tuple[int, ...] = (6, 12, 18)) -> None:
        super().__init__()
        self._nudge_rounds: frozenset[int] = frozenset(nudge_rounds)
        self._nudged_rounds: set[int] = set()

    def reset(self) -> None:
        super().reset()
        self._nudged_rounds.clear()

    def observe(self, event: GuardEvent) -> GuardOutcome:
        if (
            event.round_number in self._nudge_rounds
            and event.round_number not in self._nudged_rounds
        ):
            self._nudged_rounds.add(event.round_number)
            return GuardOutcome(
                note=(
                    f'\n\n[Note: you have completed {event.round_number} verification rounds. '
                    'If you have gathered enough evidence for the outstanding criteria, finish '
                    'calling `mark_criterion_verified` / `propose_follow_up_plan` now and write '
                    'your concise Completion Summary. Otherwise focus only on what remains unverified.]'
                )
            )
        return GuardOutcome()


class EditVerificationGuard(Guard):
    """Reminds the coding agent once per turn if it edited files without verifying afterward."""

    name = 'edit verification'

    def __init__(self, *, enabled: bool = True) -> None:
        super().__init__()
        self.enabled: bool = enabled
        self._mutated_since_verify: bool = False
        self._reminded_this_turn: bool = False

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled

    def reset(self) -> None:
        super().reset()
        self._mutated_since_verify = False
        self._reminded_this_turn = False

    def on_turn_start(
        self,
        turn_number: int,  # noqa: ARG002
        message: object,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        self._mutated_since_verify = False
        self._reminded_this_turn = False
        return GuardOutcome()

    def observe(self, event: GuardEvent) -> GuardOutcome:
        if not self.enabled:
            return GuardOutcome()
        if event.tool_name in _MUTATING_FILE_TOOLS and not event.result_text.startswith('Error:'):
            self._mutated_since_verify = True
        elif event.tool_name in _VERIFICATION_TOOLS:
            self._mutated_since_verify = False
        return GuardOutcome()

    def on_final_response(
        self,
        result: object,  # noqa: ARG002
        round_number: int,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        if not self.enabled:
            return GuardOutcome()
        if self._mutated_since_verify and not self._reminded_this_turn:
            self._reminded_this_turn = True
            return GuardOutcome(
                note=(
                    'You modified project files without running a verification check afterward. '
                    'Run the relevant targeted check (prefer `run_tests` or `run_command`) to '
                    'verify your edits, then give your concise summary grounded in the actual '
                    'result. If no automated check applies to this change, say so briefly.'
                )
            )
        return GuardOutcome()
