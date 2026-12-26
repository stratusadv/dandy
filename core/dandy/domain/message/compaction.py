from dandy.domain.message.message import Message
from dandy.domain.message.history import MessageHistory
from dandy.domain.tokens.estimate import TOKEN_COUNT_REQUEST_OVERHEAD

DEFAULT_CONTEXT_WINDOW = 65536

COMPACTION_TARGET_RATIO = 0.70

# measured: with trigger equal to target, a loop whose rounds keep re-adding
# about what compaction just dropped re-compacted on every round; compaction
# triggers at the higher share and compacts back down to the target.
COMPACTION_TRIGGER_RATIO = 0.80

# Cap the post-compaction target at 256k tokens so 1M+ context models still
# compact before latency, cost, and long-context attention degrade.
COMPACTION_MAX_TARGET_TOKENS = 262_144

COMPACTION_RECENT_TAIL_TOKENS = 16384


def compaction_target_tokens(context_window: int) -> int:
    """Return the post-compaction target budget: 70% of ``context_window``, capped at 256k."""
    if context_window <= 0:
        return 1
    return max(1, min(int(context_window * COMPACTION_TARGET_RATIO), COMPACTION_MAX_TARGET_TOKENS))


def compaction_trigger_tokens(
    context_window: int, trigger_ratio: float = COMPACTION_TRIGGER_RATIO
) -> int:
    """Return the token threshold that triggers compaction.

    When 70% of ``context_window`` fits within ``COMPACTION_MAX_TARGET_TOKENS`` (256k),
    returns ``int(context_window * trigger_ratio)``. When the 256k cap engages (e.g. on
    1M-token models), scales the trigger proportionally above the 256k cap so compaction
    still fires with the same hysteresis instead of waiting for 80% of the full window.
    """
    if context_window <= 0:
        return 1
    uncapped_trigger = max(1, int(context_window * trigger_ratio))
    if int(context_window * COMPACTION_TARGET_RATIO) <= COMPACTION_MAX_TARGET_TOKENS:
        return uncapped_trigger
    capped_trigger = max(
        1,
        min(
            context_window,
            int(COMPACTION_MAX_TARGET_TOKENS * (trigger_ratio / COMPACTION_TARGET_RATIO)),
        ),
    )
    return min(uncapped_trigger, capped_trigger)


def _collect_droppable_candidates(
    messages: list[Message], opening_end_index: int, per_message_token_counts: list[int]
) -> tuple[list[tuple[int, int, int]], list[int]]:
    message_count = len(messages)
    tool_rounds: list[tuple[int, int, int]] = []
    plain_indices: list[int] = []
    index = opening_end_index

    while index < message_count:
        message = messages[index]

        if message.role == 'assistant' and message.tool_calls:
            end_index = index + 1
            while end_index < message_count and messages[end_index].role == 'tool':
                end_index += 1

            round_tokens = sum(per_message_token_counts[index:end_index])
            tool_rounds.append((index, end_index, round_tokens))
            index = end_index
            continue

        if message.role == 'user' or (message.role == 'assistant' and not message.tool_calls):
            plain_indices.append(index)

        index += 1

    return tool_rounds, plain_indices


def _drop_plain_messages(
    plain_indices: list[int],
    per_message_token_counts: list[int],
    dropped: list[bool],
    effective_last_index: int,
    total_token_count: int,
    max_context_tokens: int,
) -> bool:
    any_dropped = False
    for plain_index in plain_indices:
        if total_token_count <= max_context_tokens or plain_index >= effective_last_index:
            break
        dropped[plain_index] = True
        any_dropped = True
        total_token_count -= per_message_token_counts[plain_index]
    return any_dropped


def compact_message_history(history: MessageHistory, max_context_tokens: int) -> None:
    """Trim ``history`` until its estimated token count fits the budget.

    The message in the system slot (position 0) is always kept, as is the
    opening exchange: the first user message is the original request, and
    dropping it leaves the model working toward a goal it can no longer see.
    When the opening exchange is a tool-use round, its assistant declaration
    and tool results are protected along with it. The newest message is kept
    unless it is a ``tool`` result: when the newest message is a tool result,
    its whole round (the assistant tool-call declaration plus all its results)
    is dropped, because a tool result without its declaration is invalid on
    the wire. Tool-use rounds are dropped oldest first because they consume
    the most tokens, then oldest plain exchanges.

    Does not raise when the history cannot be brought under budget, it simply
    drops everything droppable.
    """
    messages = history.messages
    message_count = len(messages)

    per_message_token_counts = [message.estimated_token_count for message in messages]
    total_token_count = TOKEN_COUNT_REQUEST_OVERHEAD + sum(per_message_token_counts)

    if total_token_count <= max_context_tokens or message_count < 2:
        return

    opening_end_index = _opening_exchange_end_index(history)
    effective_last_index = message_count - 1

    if opening_end_index >= effective_last_index:
        return

    tool_rounds, plain_indices = _collect_droppable_candidates(
        messages, opening_end_index, per_message_token_counts
    )

    dropped = [False] * message_count
    any_dropped = False

    for start_index, end_index, round_tokens in tool_rounds:
        if total_token_count <= max_context_tokens:
            break

        if start_index >= effective_last_index:
            continue

        for drop_index in range(start_index, end_index):
            dropped[drop_index] = True

        any_dropped = True
        total_token_count -= round_tokens

        if end_index - 1 >= effective_last_index:
            while effective_last_index >= 0 and dropped[effective_last_index]:
                effective_last_index -= 1

    if total_token_count > max_context_tokens:
        any_dropped = (
            _drop_plain_messages(
                plain_indices,
                per_message_token_counts,
                dropped,
                effective_last_index,
                total_token_count,
                max_context_tokens,
            )
            or any_dropped
        )

    if any_dropped:
        history.messages = [
            message for message_index, message in enumerate(messages) if not dropped[message_index]
        ]


def drop_incomplete_tool_round(history: MessageHistory) -> list[Message]:
    """Drop the trailing tool round when its results never all arrived.

    A crash mid round leaves an assistant tool-call declaration followed by
    fewer tool results than declared calls (possibly none); replaying that
    round is invalid on the wire, so the whole round is dropped and the
    conversation ends at the last complete exchange. Complete conversations
    are untouched. The dropped messages are returned so callers can preserve
    them as evidence of the interrupted attempt.
    """
    messages = history.messages

    if not messages:
        return []

    last_index = len(messages) - 1
    last_message = messages[last_index]

    if last_message.role == 'tool':
        declaration_index = last_index

        while declaration_index >= 0 and messages[declaration_index].role == 'tool':
            declaration_index -= 1

        if (
            declaration_index < 0
            or messages[declaration_index].role != 'assistant'
            or not messages[declaration_index].tool_calls
        ):
            return []

        result_ids = {
            message.tool_call_id for message in messages[declaration_index + 1 : last_index + 1]
        }
    elif last_message.role == 'assistant' and last_message.tool_calls:
        declaration_index = last_index
        result_ids = set()
    else:
        return []

    declaration = messages[declaration_index]
    declared_ids = {tool_call.get('id') for tool_call in declaration.tool_calls}

    if declared_ids <= result_ids:
        return []

    dropped_messages = messages[declaration_index : last_index + 1]
    del history.messages[declaration_index : last_index + 1]

    return dropped_messages


def _opening_exchange_end_index(history: MessageHistory) -> int:
    """Return the index just past the opening exchange, which compaction never drops.

    The first user message is the original request; dropping it leaves the
    model working on a goal it can no longer see. When that exchange is a
    tool-use round, the assistant declaration and its tool results are
    protected as well, so the kept prefix stays valid on the wire.
    """
    messages = history.messages

    for index in range(len(messages)):
        if messages[index].role != 'user':
            continue

        end_index = index + 1

        if (
            end_index < len(messages)
            and messages[end_index].role == 'assistant'
            and messages[end_index].tool_calls
        ):
            end_index += 1
            while end_index < len(messages) and messages[end_index].role == 'tool':
                end_index += 1

        return end_index

    return 0


def summarizable_middle_range(
    history: MessageHistory, recent_tail_tokens: int = COMPACTION_RECENT_TAIL_TOKENS
) -> tuple[int, int]:
    """Bound the summarizable middle as ``(head_end_index, tail_start_index)``.

    The head is the system slot plus the opening exchange; the tail is the
    newest rounds up to ``recent_tail_tokens``, cut at a round boundary so it
    stays wire-valid on its own. When there is nothing to summarize the two
    indices meet and the middle is empty.
    """
    head_end_index = _opening_exchange_end_index(history)
    tail_start_index = _recent_tail_start_index(history, recent_tail_tokens)

    tail_start_index = max(tail_start_index, head_end_index)

    return head_end_index, tail_start_index


def replace_middle_with_summary(
    history: MessageHistory, head_end_index: int, tail_start_index: int, summary_message: Message
) -> None:
    """Replace the middle of ``history`` with one summary message, keeping head and tail."""
    history.messages = [
        *history.messages[:head_end_index],
        summary_message,
        *history.messages[tail_start_index:],
    ]


def _recent_tail_start_index(history: MessageHistory, recent_tail_tokens: int) -> int:
    messages = history.messages

    if not messages:
        return 0

    total_token_count = 0
    start_index = len(messages)

    for index in range(len(messages) - 1, -1, -1):
        total_token_count += messages[index].estimated_token_count

        if total_token_count > recent_tail_tokens:
            break

        if messages[index].role in ('user', 'assistant'):
            start_index = index

    if start_index == len(messages):
        for index in range(len(messages) - 1, -1, -1):
            if messages[index].role in ('user', 'assistant'):
                return index

    return start_index
