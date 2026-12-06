"""The retry chains and the history scaffolding they leave behind."""

from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.domain.prompt.prompt import Prompt
from dandy.domain.request.exceptions import LlmExternalError
from dandy.domain.request.prompts import service_empty_completion_prompt
from dandy.infrastructure.http.connector import retry_backoff_seconds
from dandy.infrastructure.recorder.llm_events import recorder_add_llm_retry_event
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import EMPTY_COMPLETION_RETRY_COUNT
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

if TYPE_CHECKING:
    from dandy.domain.intel.typing import IntelType
    from dandy.infrastructure.llm.connector.core import LlmConnector


def mark_retry_history(connector: LlmConnector) -> None:
    """Remember where the retry scaffolding starts, so a failure can undo it."""
    if connector.retry_history_mark is None:
        connector.retry_history_mark = len(connector.request_body.messages)


def roll_back_retry_history(connector: LlmConnector) -> None:
    """Drop the retry scaffolding a failed request left in the conversation.

    The connector may write straight into the caller's persistent history, so a
    failed request would otherwise leave unanswered 'your answer was invalid'
    prompts behind -- messages the model then reads as part of the conversation
    on every later turn.
    """
    if connector.retry_history_mark is None:
        return

    del connector.request_body.messages.messages[connector.retry_history_mark :]

    connector.retry_history_mark = None


def retry_with_prompt(
    connector: LlmConnector, event_description: str, user_prompt: Prompt | str
) -> IntelType:
    """Re-send the conversation with one more user prompt, on the retry budget.

    When the budget is exhausted the scaffolding is rolled back and the failure
    is raised with a summary of the last reply, so the caller can tell the user
    what the model actually kept saying.
    """
    if stop_signal.is_set():
        raise RunStoppedError(RUN_STOPPED_MESSAGE)

    llm_config = connector.llm_config

    if connector.has_retry_attempts_available:
        connector.prompt_retry_attempt += 1

        recorder_add_llm_retry_event(
            event_description,
            connector.recorder_event_id,
            remaining_attempts=llm_config.prompt_retry_count - connector.prompt_retry_attempt,
        )

        mark_retry_history(connector)

        connector.request_body.messages.add_message(role='user', text=Prompt(user_prompt).to_str())

        return connector.request_to_intel()

    roll_back_retry_history(connector)

    message = (
        f'Failed to get the correct response from the LlmService after '
        f'{llm_config.prompt_retry_count} attempts. '
        f'Last reply: {last_response_summary(connector)}'
    )
    raise LlmExternalError(message)


def retry_on_empty_completion(connector: LlmConnector) -> IntelType:
    """Re-ask after a completion that carried neither text nor a tool call.

    An empty reply is a provider-side hiccup -- a reasoning pass that spent the
    whole completion budget, or a stream that ended early -- not a formatting
    mistake. So it gets its own attempts with a short backoff and an honest
    prompt, instead of the validation-error prompt that would blame the model
    for JSON it never actually sent.
    """
    if stop_signal.is_set():
        raise RunStoppedError(RUN_STOPPED_MESSAGE)

    if connector.empty_completion_attempt < EMPTY_COMPLETION_RETRY_COUNT:
        connector.empty_completion_attempt += 1

        recorder_add_llm_retry_event(
            f'Response was empty (finish reason: {connector.finish_reason or "unknown"}), '
            'retrying the request.',
            connector.recorder_event_id,
            remaining_attempts=(EMPTY_COMPLETION_RETRY_COUNT - connector.empty_completion_attempt),
        )

        if stop_signal.wait(retry_backoff_seconds(connector.empty_completion_attempt - 1)):
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        mark_retry_history(connector)

        connector.request_body.messages.add_message(
            role='user',
            text=Prompt(service_empty_completion_prompt(connector.finish_reason)).to_str(),
        )

        return connector.request_to_intel()

    roll_back_retry_history(connector)

    message = (
        f'The LLM returned {EMPTY_COMPLETION_RETRY_COUNT + 1} empty responses in a row '
        f'(finish reason: {connector.finish_reason or "unknown"}).'
    )

    if connector.finish_reason == 'length':
        message += (
            ' The model used the whole completion budget before it could answer; '
            "raise 'max_completion_tokens' in the LLM config or shorten the conversation."
        )

    raise LlmExternalError(message)


def last_response_summary(connector: LlmConnector) -> str:
    response_str = connector.response_str or ''
    preview = ' '.join(response_str.split())[:200]

    return (
        f'finish_reason={connector.finish_reason or "unknown"}, '
        f'{len(response_str)} characters: "{preview}"'
    )
