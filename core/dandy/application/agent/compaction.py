from dandy.domain.message.compaction import (
    compact_message_history,
    replace_middle_with_summary,
    summarizable_middle_range,
)
from dandy.domain.message.message import Message
from dandy.domain.message.history import MessageHistory
from dandy.shared.exceptions import RunStoppedError

_MIDDLE_MESSAGE_CHARACTER_LIMIT = 1200
_MAX_COMPACTION_INPUT_CHARACTERS = 120_000
_TRUNCATION_NOTICE = '... (earlier messages truncated for compaction budget)'


def summarize_and_compact_history(history: MessageHistory, max_context_tokens: int) -> bool:
    """Fold the older middle of ``history`` into one summary message.

    The system slot, the opening exchange, and the newest rounds are kept
    verbatim; everything between is summarized by a fast bot and replaced by a
    single summary message. Returns ``True`` when a summary replaced the middle.
    When there is nothing to summarize, or the summarizer fails, the drop-only
    ``compact_message_history`` runs instead and ``False`` is returned, so the
    loop is never blocked. A user stop is re-raised, not swallowed.
    """
    head_end_index, tail_start_index = summarizable_middle_range(history)

    if tail_start_index <= head_end_index:
        compact_message_history(history, max_context_tokens)
        return False

    middle_messages = history.messages[head_end_index:tail_start_index]

    try:
        from dandy.application.agent.intelligence.bots.compaction_bot import (  # noqa: PLC0415
            CompactionBot,
        )

        summary_intel = CompactionBot().process(_messages_to_text(middle_messages))
        summary_message = Message(role='user')
        summary_message.add_content_from_text(summary_intel.to_summary_text())
    except RunStoppedError:
        raise
    except Exception:
        # Declared best-effort boundary: the drop-only compaction must run for
        # any summarizer failure (provider, transport, or validation — the DDD
        # contracts forbid naming those exception types here) so the turn is
        # never blocked by the summary attempt.
        compact_message_history(history, max_context_tokens)
        return False

    replace_middle_with_summary(history, head_end_index, tail_start_index, summary_message)

    if history.estimated_token_count > max_context_tokens:
        compact_message_history(history, max_context_tokens)

    return True


def _format_message_lines(message: Message) -> list[str]:
    if message.tool_calls:
        tool_lines: list[str] = []
        for tool_call in message.tool_calls:
            function = tool_call.get('function') or {}
            arguments = _clip(str(function.get('arguments', '')))
            tool_lines.append(f'assistant called {function.get("name", "?")} ({arguments})')
        return tool_lines

    if message.role == 'tool':
        return [f'tool result: {_clip(message.text_content)}']

    if message.text_content:
        return [f'{message.role}: {_clip(message.text_content)}']

    return []


def _messages_to_text(messages: list[Message]) -> str:
    # measured: walking oldest-to-newest dropped the most recent work right
    # before the verbatim tail whenever the middle exceeded the compaction
    # budget, so the walk runs newest-to-oldest.
    kept_reversed: list[str] = []
    total_chars = 0
    truncated = False

    for message in reversed(messages):
        for line in reversed(_format_message_lines(message)):
            if total_chars + len(line) > _MAX_COMPACTION_INPUT_CHARACTERS:
                truncated = True
                break
            kept_reversed.append(line)
            total_chars += len(line) + 1

        if truncated:
            break

    kept_reversed.reverse()
    if truncated:
        kept_reversed.insert(0, _TRUNCATION_NOTICE)

    return '\n'.join(kept_reversed)


def _clip(text: str) -> str:
    if len(text) <= _MIDDLE_MESSAGE_CHARACTER_LIMIT:
        return text

    return text[:_MIDDLE_MESSAGE_CHARACTER_LIMIT] + '...'
