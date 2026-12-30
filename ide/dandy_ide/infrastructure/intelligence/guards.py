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


def _command_output_failed(result_text: str) -> bool:
    stripped = result_text.lstrip()
    if stripped.startswith('Error:'):
        return True
    first_line = stripped.splitlines()[0] if stripped else ''
    if first_line.startswith('Exit code:'):
        code_text = first_line.removeprefix('Exit code:').strip()
        if code_text and code_text != '0':
            return True
    return (
        'Traceback (most recent call last):' in result_text
        or '\nFAILED ' in result_text
        or stripped.startswith('FAILED ')
        or 'OperationalError:' in result_text
    )


class CodingChurnGuard(Guard):
    """Advisory-only guard that steers the coding agent away from thrashing loops.

    Never raises a hard stop and never nudges solely based on round count, so
    complex tasks stay free to take as many rounds as needed. Instead injects
    concise steering notes only when the turn shows demonstrable churn: repeated
    small edits to the same file or consecutive command failures with no
    intervening edits.
    """

    name = 'coding churn'

    def __init__(
        self,
        *,
        same_file_edit_threshold: int = 8,
        same_file_edit_step: int = 6,
        consecutive_failure_threshold: int = 3,
    ) -> None:
        super().__init__()
        self._same_file_edit_threshold: int = same_file_edit_threshold
        self._same_file_edit_step: int = same_file_edit_step
        self._consecutive_failure_threshold: int = consecutive_failure_threshold
        self._file_edit_counts: dict[str, int] = {}
        self._consecutive_command_failures: int = 0

    def _clear_turn_state(self) -> None:
        self._file_edit_counts.clear()
        self._consecutive_command_failures = 0

    def reset(self) -> None:
        super().reset()
        self._clear_turn_state()

    def on_turn_start(
        self,
        turn_number: int,  # noqa: ARG002
        message: object,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        self._clear_turn_state()
        return GuardOutcome()

    def observe(self, event: GuardEvent) -> GuardOutcome:
        note: str | None = None
        if event.tool_name in _MUTATING_FILE_TOOLS and not event.result_text.startswith('Error:'):
            self._consecutive_command_failures = 0
            if event.tool_name == 'edit_file':
                note = self._observe_file_edit(event.arguments)
        elif event.tool_name in _VERIFICATION_TOOLS:
            note = self._observe_verification_command(event.result_text)

        if note:
            return GuardOutcome(note=note)
        return GuardOutcome()

    def _observe_file_edit(self, arguments: dict[str, object]) -> str | None:
        raw_path = arguments.get('file_path')
        if not isinstance(raw_path, str) or not raw_path.strip():
            return None
        normalized_path = raw_path.strip().replace('\\', '/')
        count = self._file_edit_counts.get(normalized_path, 0) + 1
        self._file_edit_counts[normalized_path] = count
        if (
            count >= self._same_file_edit_threshold
            and (count - self._same_file_edit_threshold) % self._same_file_edit_step == 0
        ):
            return (
                f'\n\n[Note: you have called `edit_file` on "{normalized_path}" {count} times '
                'in this turn. Avoid micro-editing a few words per round: batch remaining '
                'changes into one `edit_file(..., edits=[...])` call (or rewrite the section '
                'cohesively) and verify once. File line and byte counts are already included '
                'in each edit response.]'
            )
        return None

    def _observe_verification_command(self, result_text: str) -> str | None:
        if not _command_output_failed(result_text):
            self._consecutive_command_failures = 0
            return None
        self._consecutive_command_failures += 1
        count = self._consecutive_command_failures
        if (
            count >= self._consecutive_failure_threshold
            and (count - self._consecutive_failure_threshold) % self._consecutive_failure_threshold
            == 0
        ):
            return (
                f'\n\n[Note: the last {count} verification command(s) failed with no file edits '
                'in between. Do not keep retrying the same failing command or debugging '
                'pre-existing failures in untouched files — either fix the root cause in your '
                'scope, verify only the files you changed, or report the blocker concisely.]'
            )
        return None
