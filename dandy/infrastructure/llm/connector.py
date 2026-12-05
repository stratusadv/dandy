from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import ValidationError

from dandy.domain.intel.factory import IntelFactory
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.prompt.prompt import Prompt
from dandy.domain.request.exceptions import LlmExternalError, LlmUsageError
from dandy.domain.request.prompts import (
    service_empty_completion_prompt,
    service_system_validation_error_prompt,
)
from dandy.domain.tool.arguments import canonical_tool_calls, is_tool_call_rejection
from dandy.domain.tool.intel import ToolCallIntel, ToolCallsIntel
from dandy.domain.tool.tool import ToolType, to_tool_instances
from dandy.infrastructure.http.connector import HttpConnector, retry_backoff_seconds
from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.llm.fenced_json import extract_single_code_fence_body
from dandy.infrastructure.recorder.llm_events import (
    recorder_add_llm_failure_event,
    recorder_add_llm_request_event,
    recorder_add_llm_response_event,
    recorder_add_llm_retry_event,
    recorder_add_llm_success_event,
)
from dandy.infrastructure.recorder.tool_events import recorder_add_tool_call_event
from dandy.shared.cancellation import stop_signal
from dandy.shared.connector.connector import BaseConnector
from dandy.shared.constants import EMPTY_COMPLETION_RETRY_COUNT
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic.main import IncEx

    from dandy.application.diligence.handler import DiligenceHandler
    from dandy.domain.intel.typing import IntelType
    from dandy.domain.message.message import MessageHistory
    from dandy.infrastructure.http.intel import HttpResponseIntel
    from dandy.infrastructure.llm.config import LlmConfig


class LlmConnector(BaseConnector):
    def __init__(
        self,
        recorder_event_id: str,
        llm_config: LlmConfig,
        intel_class: type[IntelType] | None,
        system_prompt: Prompt | str,
        post_diligence_handler: DiligenceHandler | None = None,
        pre_diligence_handler: DiligenceHandler | None = None,
    ) -> None:
        self.recorder_event_id = recorder_event_id

        self.llm_config = llm_config

        self.intel = None
        self.intel_class = intel_class

        self.prompt_retry_attempt = 0
        self.empty_completion_attempt = 0
        self.retry_history_mark = None

        self.request_body = self.llm_config.generate_request_body()
        self.response_str = None
        self.tool_calls = None
        self.finish_reason = None

        self.system_prompt_str = str(system_prompt)

        self.post_diligence_handler = post_diligence_handler
        self.pre_diligence_handler = pre_diligence_handler

    @property
    def has_retry_attempts_available(self) -> bool:
        return self.prompt_retry_attempt < self.llm_config.prompt_retry_count

    def _http_request_to_response_str(self) -> None:
        http_connector = HttpConnector()

        try:
            response_intel = self._send_http_request(http_connector)
        except HttpConnectorError as error:
            if not self._heal_rejected_tool_calls(str(error)):
                raise

            response_intel = self._send_http_request(http_connector)

        choice = self._first_choice(response_intel.json_data)
        response_message = choice['message']

        self.response_str = response_message.get('content') or ''
        self.tool_calls = response_message.get('tool_calls') or None
        self.finish_reason = choice.get('finish_reason')

    def _send_http_request(self, http_connector: HttpConnector) -> HttpResponseIntel:
        request_intel = self.llm_config.http_request_intel.model_copy(
            update={'json_data': self.request_body.model_dump(), 'stream': self.request_body.stream}
        )

        return http_connector.request_to_response(request_intel=request_intel)

    def _heal_rejected_tool_calls(self, error_text: str) -> bool:
        """Rewrite stored tool calls when the endpoint rejected them.

        Strict endpoints validate the history they are sent, so one assistant tool
        call whose ``function.arguments`` is not JSON or whose ``function.name`` is
        empty (a stream that stopped mid argument or never carried the name, or a
        session saved before calls were canonicalized) 400s every later request.
        Repairing the stored messages in place is the only way the conversation
        recovers, and it also heals the session on the next save.
        Returns whether anything changed, so an unrelated failure still propagates.
        """
        if not is_tool_call_rejection(error_text):
            return False

        changed = self.request_body.messages.canonicalize_tool_calls()

        if not changed:
            return False

        recorder_add_llm_retry_event(
            'The endpoint rejected a tool call in the history (its arguments were not '
            'valid JSON or its function name was empty); '
            f'rewrote {changed} of them and retried the request.',
            self.recorder_event_id,
        )

        return True

    @staticmethod
    def _first_choice(json_data: dict | list | None) -> dict:
        """The first completion choice, or a clear error naming what came back.

        A gateway can answer 200 with a body that carries no choices or a choice
        without a message object (an error payload, an overloaded reply), which
        would otherwise surface as a bare ``KeyError`` or ``AttributeError`` with
        nothing to tell the user which response shape broke.
        """
        choices = json_data.get('choices') if isinstance(json_data, dict) else None

        if (
            not choices
            or not isinstance(choices[0], dict)
            or not isinstance(choices[0].get('message'), dict)
        ):
            message = (
                f'The LLM response carried no completion choice. Received: {str(json_data)[:500]}'
            )
            raise LlmExternalError(message)

        return choices[0]

    def _prepend_system_message(self) -> None:
        self.request_body.messages.add_message(
            role='system', text=self.system_prompt_str, prepend=True
        )

    def prompt_to_intel(
        self,
        prompt: Prompt | str | None = None,
        intel_class: type[IntelType] | None = None,
        intel_object: IntelType | None = None,
        audio_urls: list[str] | None = None,
        audio_file_paths: list[str | Path] | None = None,
        audio_base64_strings: list[str] | None = None,
        image_urls: list[str] | None = None,
        image_file_paths: list[str | Path] | None = None,
        image_base64_strings: list[str] | None = None,
        include_fields: IncEx | None = None,
        exclude_fields: IncEx | None = None,
        tools: list[ToolType] | None = None,
        tool_choice: str | dict | None = None,
        message_history: MessageHistory | None = None,
        replace_message_history: bool = False,
    ) -> IntelType:
        self._update_request_body()

        self._set_intel(intel_class=intel_class, intel_object=intel_object)

        if tools is None:
            if self.request_body.response_format is None:
                self.request_body.reset_response_format()

            self.request_body.json_schema = IntelFactory.intel_to_json_inc_ex_schema(
                intel=self.intel, include=include_fields, exclude=exclude_fields
            )

        self._update_request_body_options(
            tools=tools,
            tool_choice=tool_choice,
            message_history=message_history,
            replace_message_history=replace_message_history,
            prompt=prompt,
            audio_urls=audio_urls,
            audio_file_paths=audio_file_paths,
            audio_base64_strings=audio_base64_strings,
            image_urls=image_urls,
            image_file_paths=image_file_paths,
            image_base64_strings=image_base64_strings,
        )

        if len(self.request_body.messages) <= 1:
            message = (
                'You cannot prompt the LlmService without at least one system and one user message.'
            )
            raise LlmUsageError(message)

        if self.pre_diligence_handler is not None:
            self.pre_diligence_handler.apply(llm_connector=self)

        try:
            response_intel_object = self._request_to_intel()

            if self.post_diligence_handler is not None:
                self.post_diligence_handler.apply(llm_connector=self)

                if self.post_diligence_handler.requires_new_llm_request:
                    response_intel_object = self._request_to_intel()
        except Exception:
            # Cleanup-and-rethrow: the retry chain can surface any provider,
            # validation, or transport failure, and none of them may leave the
            # retry prompts in the caller's history.
            self._roll_back_retry_history()
            raise
        finally:
            self.prompt_retry_attempt = 0
            self.empty_completion_attempt = 0
            self.retry_history_mark = None

        return response_intel_object

    def _update_request_body_options(
        self,
        tools: list[ToolType] | None,
        tool_choice: str | dict | None,
        message_history: MessageHistory | None,
        replace_message_history: bool,
        prompt: Prompt | str | None,
        audio_urls: list[str] | None,
        audio_file_paths: list[str | Path] | None,
        audio_base64_strings: list[str] | None,
        image_urls: list[str] | None,
        image_file_paths: list[str | Path] | None,
        image_base64_strings: list[str] | None,
    ) -> None:
        if tools is not None:
            self.request_body.tools = [tool.to_function_dict() for tool in to_tool_instances(tools)]
            self.request_body.response_format = None
            self.request_body.tool_choice = tool_choice
        else:
            self.request_body.tools = None
            self.request_body.tool_choice = None

        if message_history is not None:
            if replace_message_history:
                self.request_body.messages = message_history
            else:
                self.request_body.messages.extend(message_history.messages)

        if not self.request_body.messages.has_system_message:
            self._prepend_system_message()

        if prompt is not None:
            self.request_body.messages.add_message(role='user', text=Prompt(prompt).to_str())

        if audio_urls or audio_file_paths or audio_base64_strings:
            self.request_body.messages.add_message(
                role='user',
                audio_urls=audio_urls,
                audio_file_paths=audio_file_paths,
                audio_base64_strings=audio_base64_strings,
            )

        if image_urls or image_file_paths or image_base64_strings:
            self.request_body.messages.add_message(
                role='user',
                image_urls=image_urls,
                image_file_paths=image_file_paths,
                image_base64_strings=image_base64_strings,
            )

    def reset(self) -> None:
        self.llm_config.reset()
        self.request_body = self.llm_config.generate_request_body()

    def set_llm_config(self, llm_config: LlmConfig) -> None:
        """Swap in a new config, keeping the current conversation intact."""
        messages = self.request_body.messages

        self.llm_config = llm_config
        self.request_body = llm_config.generate_request_body()
        self.request_body.messages = messages

    def _request_to_intel(self) -> IntelType:
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        recorder_add_llm_request_event(self.request_body, self.recorder_event_id)

        self._http_request_to_response_str()

        recorder_add_llm_response_event(
            message_content=self.response_str, event_id=self.recorder_event_id
        )

        if self.tool_calls:
            canonical_calls = canonical_tool_calls(self.tool_calls)
            self.request_body.messages.add_message(role='assistant', tool_calls=canonical_calls)

            return self._parse_tool_calls_to_intel(canonical_calls)

        if not self.response_str:
            return self._retry_empty_completion()

        try:
            intel_object = IntelFactory.json_str_to_intel_object(
                json_str=self.response_str, intel=self.intel
            )

            if intel_object is not None:
                recorder_add_llm_success_event(
                    description='Validated response from prompt into intel object.',
                    event_id=self.recorder_event_id,
                    intel=intel_object,
                )

                self.request_body.messages.add_message(role='assistant', text=self.response_str)

                return intel_object

            message = 'Failed to validate response from prompt into intel object.'
            raise LlmExternalError(message)

        except ValueError as error:
            fenced_intel_object = self._validate_fenced_json_response()

            if fenced_intel_object is not None:
                return fenced_intel_object

            if self._should_fallback_to_default_text(error):
                default_intel = DefaultIntel(text=self.response_str)

                recorder_add_llm_success_event(
                    description='Response was plain text; stored it in DefaultIntel.',
                    event_id=self.recorder_event_id,
                    intel=default_intel,
                )

                self.request_body.messages.add_message(role='assistant', text=self.response_str)

                return default_intel

            recorder_add_llm_failure_event(error, self.recorder_event_id)

            return self.retry_request_to_intel(
                retry_event_description=(
                    'Validation of response to intel object failed, '
                    'retrying with validation errors prompt.'
                ),
                retry_user_prompt=service_system_validation_error_prompt(error),
            )

    def _should_fallback_to_default_text(self, error: ValueError) -> bool:
        if not self.response_str:
            return False

        if not isinstance(self.intel, DefaultIntel) and self.intel is not DefaultIntel:
            return False

        if isinstance(error, ValidationError):
            return {entry['type'] for entry in error.errors()} == {'json_invalid'}

        return True

    def _validate_fenced_json_response(self) -> IntelType | None:
        """Validate a JSON answer the model wrapped in a markdown code fence.

        Live models sometimes wrap the required JSON (with or without a short
        narration line before it) in a fenced block such as ```javascript```.
        That normally fails ``json_invalid`` and, for ``DefaultIntel``, the raw
        fenced text is stored -- so the CLI would show the raw block instead of
        the answer rendered as markdown. Validating the block body here avoids
        that. Returns ``None`` when there is no single fenced JSON block or the
        body does not validate, so the caller falls through to the existing
        fallback/retry handling.
        """
        fenced_json = extract_single_code_fence_body(self.response_str or '')

        if fenced_json is None:
            return None

        try:
            intel_object = IntelFactory.json_str_to_intel_object(
                json_str=fenced_json, intel=self.intel
            )
        except ValueError:
            return None

        if intel_object is None:
            return None

        recorder_add_llm_success_event(
            description='Validated fenced JSON response into intel object.',
            event_id=self.recorder_event_id,
            intel=intel_object,
        )

        self.request_body.messages.add_message(role='assistant', text=fenced_json)

        return intel_object

    def _parse_tool_calls_to_intel(self, canonical_calls: list[dict]) -> ToolCallsIntel:
        """The loop's view of the calls: canonical name and id, raw argument text.

        The name and id come from the canonical copy so the tool results the
        loop stores carry the same ids the history replays; the arguments stay
        raw so invalid-argument feedback tells the model what it actually sent.
        """
        tool_calls_intel = ToolCallsIntel(summary=(self.response_str or '').strip())

        for raw_call, canonical_call in zip(self.tool_calls or [], canonical_calls, strict=True):
            raw_function = raw_call.get('function') or {}
            tool_calls_intel.append(
                ToolCallIntel(
                    id=canonical_call.get('id'),
                    name=canonical_call['function']['name'],
                    arguments=raw_function.get('arguments') or '',
                )
            )

        recorder_add_tool_call_event(tool_calls_intel, self.recorder_event_id)

        return tool_calls_intel

    def retry_request_to_intel(
        self, retry_event_description: str, retry_user_prompt: Prompt | str
    ) -> IntelType:
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        if self.has_retry_attempts_available:
            self.prompt_retry_attempt += 1

            recorder_add_llm_retry_event(
                retry_event_description,
                self.recorder_event_id,
                remaining_attempts=self.llm_config.prompt_retry_count - self.prompt_retry_attempt,
            )

            self._mark_retry_history()

            self.request_body.messages.add_message(
                role='user', text=Prompt(retry_user_prompt).to_str()
            )

            return self._request_to_intel()

        self._roll_back_retry_history()

        message = (
            f'Failed to get the correct response from the LlmService after '
            f'{self.llm_config.prompt_retry_count} attempts. '
            f'Last reply: {self._last_response_summary()}'
        )
        raise LlmExternalError(message)

    def _retry_empty_completion(self) -> IntelType:
        """Re-ask after a completion that carried neither text nor a tool call.

        An empty reply is a provider-side hiccup -- a reasoning pass that spent the
        whole completion budget, or a stream that ended early -- not a formatting
        mistake. So it gets its own attempts with a short backoff and an honest
        prompt, instead of the validation-error prompt that would blame the model
        for JSON it never actually sent.
        """
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        if self.empty_completion_attempt < EMPTY_COMPLETION_RETRY_COUNT:
            self.empty_completion_attempt += 1

            recorder_add_llm_retry_event(
                f'Response was empty (finish reason: {self.finish_reason or "unknown"}), '
                'retrying the request.',
                self.recorder_event_id,
                remaining_attempts=(EMPTY_COMPLETION_RETRY_COUNT - self.empty_completion_attempt),
            )

            if stop_signal.wait(retry_backoff_seconds(self.empty_completion_attempt - 1)):
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

            self._mark_retry_history()

            self.request_body.messages.add_message(
                role='user',
                text=Prompt(service_empty_completion_prompt(self.finish_reason)).to_str(),
            )

            return self._request_to_intel()

        self._roll_back_retry_history()

        message = (
            f'The LLM returned {EMPTY_COMPLETION_RETRY_COUNT + 1} empty responses in a row '
            f'(finish reason: {self.finish_reason or "unknown"}).'
        )

        if self.finish_reason == 'length':
            message += (
                ' The model used the whole completion budget before it could answer; '
                "raise 'max_completion_tokens' in the LLM config or shorten the conversation."
            )

        raise LlmExternalError(message)

    def _mark_retry_history(self) -> None:
        """Remember where the retry scaffolding starts, so a failure can undo it."""
        if self.retry_history_mark is None:
            self.retry_history_mark = len(self.request_body.messages)

    def _roll_back_retry_history(self) -> None:
        """Drop the retry scaffolding a failed request left in the conversation.

        The connector may write straight into the caller's persistent history, so a
        failed request would otherwise leave unanswered 'your answer was invalid'
        prompts behind -- messages the model then reads as part of the conversation
        on every later turn.
        """
        if self.retry_history_mark is None:
            return

        del self.request_body.messages.messages[self.retry_history_mark :]

        self.retry_history_mark = None

    def _last_response_summary(self) -> str:
        response_str = self.response_str or ''
        preview = ' '.join(response_str.split())[:200]

        return (
            f'finish_reason={self.finish_reason or "unknown"}, '
            f'{len(response_str)} characters: "{preview}"'
        )

    def _set_intel(
        self, intel_class: type[IntelType] | None = None, intel_object: IntelType | None = None
    ) -> None:
        if intel_class and intel_object:
            message = 'Cannot specify both intel_class and intel_object.'
            raise LlmUsageError(message)

        if intel_class is None and intel_object is None:
            if self.intel_class:
                intel_class = self.intel_class
            else:
                message = (
                    'Must specify either intel_class, intel_object or '
                    'llm_intel_class on the processor.'
                )
                raise LlmUsageError(message)

        self.intel = intel_class or intel_object

    def _update_request_body(self) -> None:
        self.request_body.model = self.llm_config.model

        for key, value in self.llm_config.options.model_dump(exclude_none=True).items():
            setattr(self.request_body, key, value)
