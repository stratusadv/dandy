from __future__ import annotations

import hashlib
import json
from collections import OrderedDict

from dandy.domain.guard.guard import Guard, GuardEvent, GuardOutcome, bump_signature_count
from dandy.shared.hashing import canonicalize

# measured: a stuck model burned the whole tool-iteration cap one identical call
# at a time before the note/threshold pair existed; from the warning threshold
# the tool result fed back carries a steering note, and at the stop threshold the
# loop fails fast.
REPEATED_CALL_WARNING_THRESHOLD = 3
REPEATED_CALL_STOP_THRESHOLD = 10


_SIGNATURE_STEERING_NOTE = (
    '\n\n[Note: you have now run this exact same call '
    '{count} times in this conversation. Running it again will not '
    'change anything. Either change your approach (for example, edit the '
    'code or run a different command) or stop calling tools and give '
    'your final answer.]'
)


def canonical_tool_arguments(kwargs: dict, shallow: bool = False) -> str:
    """Canonical form of validated tool arguments for repeat-call signatures.

    Whitespace runs in every string value fold to a single space and the dict
    dumps as sorted-key compact JSON, so re-typed calls that differ only in
    line wraps, indentation, or key order share one signature. In the shallow
    level, long string values additionally fold to a length plus head and
    tail fingerprint, keeping the signature cheap at volume.
    """
    return json.dumps(canonicalize(kwargs, shallow=shallow), sort_keys=True, separators=(',', ':'))


class RepeatGuard(Guard):
    """Steer a model out of degenerate repeat loops, or fail the loop fast.

    Counts consecutive unchanged executions against a full signature (tool name
    plus a digest of the exact canonical arguments): arguments are canonicalized
    (whitespace runs folded, sorted-key compact JSON), so a re-typed call that
    differs only in line wraps, indentation, or key order shares one signature
    and accumulates, while different arguments never accumulate against each
    other. When a repeated call produces a different result (for example,
    re-running ``wc -c`` or tests after editing a file), progress occurred and
    that signature's streak resets to 1 rather than falsely stopping the loop.
    A model that keeps re-running the same call with the same unchanged result
    gets a steering note at the warning threshold and stops the loop at the
    stop threshold. Given to an ``Agent`` (so it lives across turns), each turn
    start halves the counts: repeats spread over a day-long conversation are
    normal work, repeats within a turn are the degenerate loop.
    """

    name = 'repeated call'

    def __init__(
        self,
        warning_threshold: int = REPEATED_CALL_WARNING_THRESHOLD,
        stop_threshold: int = REPEATED_CALL_STOP_THRESHOLD,
        turn_decay: bool = True,
    ) -> None:
        super().__init__()
        self.warning_threshold: int = warning_threshold
        self.stop_threshold: int = stop_threshold
        self.turn_decay: int = turn_decay
        self._full_counts: OrderedDict[str, int] = OrderedDict()
        self._last_result_digests: OrderedDict[str, str] = OrderedDict()
        self._decay_counts_at_turn: int = 0

    def reset(self) -> None:
        super().reset()
        self._full_counts = OrderedDict()
        self._last_result_digests = OrderedDict()
        self._decay_counts_at_turn = 0

    def on_turn_start(
        self,
        turn_number: int,
        message: object,  # noqa: ARG002
        history_token_count: int,  # noqa: ARG002
        context_window: int,  # noqa: ARG002
    ) -> GuardOutcome:
        """Cool the counts between turns of one long conversation.

        A conversation that spans a day legitimately re-reads the same file or
        re-runs the same command once per turn, and those repeats must not add
        up toward failing the loop; a model stuck in a degenerate loop repeats
        within a turn, and halving still lets those counts reach the stop
        threshold. The correction note that already steered an earlier turn is
        treated as spent, so a signature starts each turn from half its count.
        The first turn of a conversation is left undecayed so the shipped
        thresholds mean what they say for a run that never leaves turn one.
        """
        if self.turn_decay and turn_number > 1 and turn_number != self._decay_counts_at_turn:
            self._decay_counts_at_turn = turn_number
            self._decay_counts()

        return GuardOutcome()

    def _decay_counts(self) -> None:
        decayed = {key: count // 2 for key, count in self._full_counts.items() if count // 2}
        self._full_counts = OrderedDict(decayed)
        self._last_result_digests = OrderedDict(
            (key, digest)
            for key, digest in self._last_result_digests.items()
            if key in self._full_counts
        )

    def observe(self, event: GuardEvent) -> GuardOutcome:
        """Count one executed call and return the correction to apply.

        The verdict is unchanged below the warning threshold, carries a
        steering note from the warning threshold on, and fails the loop at
        the stop threshold. If the tool's output changed since the previous
        sighting of the same signature, the streak resets because state moved.
        """
        signature = self._full_signature(event)
        result_digest = self._result_digest(event.result_text)
        previous_digest = self._last_result_digests.get(signature)
        if previous_digest is not None and previous_digest != result_digest:
            self._full_counts[signature] = 1
            self._full_counts.move_to_end(signature)
            self._record_result_digest(signature, result_digest)
            return GuardOutcome()

        full_count = self._count_signature(signature)
        self._record_result_digest(signature, result_digest)

        if full_count >= self.stop_threshold:
            message = (
                f'LLM Tool Service stopped the loop: the model repeated the '
                f'identical tool call "{event.tool_name}" {full_count} times '
                'in this conversation. Running it again will not change '
                'anything, so the loop stopped.'
            )
            return GuardOutcome(failure_message=message)

        if full_count >= self.warning_threshold:
            self.record_correction(signature)
            return GuardOutcome(
                note=_SIGNATURE_STEERING_NOTE.format(count=full_count),
                verbose_line=f'  - {event.tool_name} repeated {full_count}x: steering note added',
            )

        return GuardOutcome()

    def _count_signature(self, signature: str) -> int:
        return bump_signature_count(self._full_counts, signature)

    def _record_result_digest(self, signature: str, result_digest: str) -> None:
        self._last_result_digests[signature] = result_digest
        self._last_result_digests.move_to_end(signature)
        while len(self._last_result_digests) > len(self._full_counts):
            self._last_result_digests.popitem(last=False)

    @staticmethod
    def _result_digest(result_text: str) -> str:
        return hashlib.sha256(result_text.encode('utf-8')).hexdigest()[:16]

    @staticmethod
    def _full_signature(event: GuardEvent) -> str:
        canonical = canonical_tool_arguments(event.arguments)
        digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:32]
        return f'{event.tool_name}::{digest}'
