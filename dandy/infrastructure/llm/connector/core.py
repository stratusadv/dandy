"""The connector class: one request/response cycle of the conversation with a model."""

from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.request.exceptions import LlmExternalError, LlmUsageError
from dandy.domain.request.prompts import service_system_validation_error_prompt
from dandy.domain.tool.arguments import canonical_tool_calls, is_tool_call_rejection
from dandy.infrastructure.http.connector import HttpConnector
from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.llm.connector.request import (
    MediaParts,
    apply_request_options,
    request_json_schema,
    sync_request_body_with_config,
)
from dandy.infrastructure.llm.connector.response import (
    first_choice,
    parse_tool_calls,
    should_fallback_to_default_text,
    validate_fenced_json_response,
    validate_response_to_intel,
)
from dandy.infrastructure.llm.connector.retry import (
    retry_on_empty_completion,
    retry_with_prompt,
    roll_back_retry_history,
)
from dandy.infrastructure.llm.usage import prompt_cache_summary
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
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic.main import IncEx

    from dandy.application.diligence.handler import DiligenceHandler
    from dandy.domain.intel.typing import IntelType
    from dandy.domain.message.history import MessageHistory
    from dandy.domain.prompt.prompt import Prompt
    from dandy.domain.request.request import LlmRequestBody
    from dandy.domain.tool.intel import ToolCallIntel, ToolCallsIntel
    from dandy.domain.tool.tool import ToolType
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
        self.recorder_event_id: str = recorder_event_id

        self.llm_config: LlmConfig = llm_config

        self.intel: IntelType | None = None
        self.intel_class: type[IntelType] | None = intel_class

        self.prompt_retry_attempt: int = 0
        self.empty_completion_attempt: int = 0
        self.retry_history_mark: int | None = None

        self.request_body: LlmRequestBody = self.llm_config.generate_request_body()
        self.response_str: str | None = None
        self.tool_calls: list[ToolCallIntel] | None = None
        self.finish_reason: str | None = None
        self.cache_summary: str | None = None

        self.system_prompt_str: str = str(system_prompt)

        self.post_diligence_handler: DiligenceHandler | None = post_diligence_handler
        self.pre_diligence_handler: DiligenceHandler | None = pre_diligence_handler

    @property
    def has_retry_attempts_available(self) -> bool:
        return self.prompt_retry_attempt < self.llm_config.prompt_retry_count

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
        sync_request_body_with_config(self.request_body, self.llm_config)

        self._set_intel(intel_class=intel_class, intel_object=intel_object)

        if tools is None:
            if self.request_body.response_format is None:
                self.request_body.reset_response_format()

            self.request_body.json_schema = request_json_schema(
                self.intel, include_fields, exclude_fields
            )

        apply_request_options(
            request_body=self.request_body,
            system_prompt_str=self.system_prompt_str,
            tools=tools,
            tool_choice=tool_choice,
            message_history=message_history,
            replace_message_history=replace_message_history,
            prompt=prompt,
            media=MediaParts(
                audio_urls=audio_urls,
                audio_file_paths=audio_file_paths,
                audio_base64_strings=audio_base64_strings,
                image_urls=image_urls,
                image_file_paths=image_file_paths,
                image_base64_strings=image_base64_strings,
            ),
        )

        if len(self.request_body.messages) <= 1:
            message = (
                'You cannot prompt the LlmService without at least one system and one user message.'
            )
            raise LlmUsageError(message)

        if self.pre_diligence_handler is not None:
            self.pre_diligence_handler.apply(llm_connector=self)

        try:
            response_intel_object = self.request_to_intel()

            if self.post_diligence_handler is not None:
                self.post_diligence_handler.apply(llm_connector=self)

                if self.post_diligence_handler.requires_new_llm_request:
                    response_intel_object = self.request_to_intel()
        except Exception:
            # Cleanup-and-rethrow: the retry chain can surface any provider,
            # validation, or transport failure, and none of them may leave the
            # retry prompts in the caller's history.
            roll_back_retry_history(self)
            raise
        finally:
            self.prompt_retry_attempt = 0
            self.empty_completion_attempt = 0
            self.retry_history_mark = None

        return response_intel_object

    def reset(self) -> None:
        self.llm_config.reset()
        self.request_body = self.llm_config.generate_request_body()

    def set_llm_config(self, llm_config: LlmConfig) -> None:
        """Swap in a new config, keeping the current conversation intact."""
        messages = self.request_body.messages

        self.llm_config = llm_config
        self.request_body = llm_config.generate_request_body()
        self.request_body.messages = messages

    def request_to_intel(self) -> IntelType:
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        recorder_add_llm_request_event(self.request_body, self.recorder_event_id)

        self._http_request_to_response_str()

        recorder_add_llm_response_event(
            message_content=self.response_str,
            event_id=self.recorder_event_id,
            cache_summary=self.cache_summary,
        )

        if self.tool_calls:
            canonical_calls = canonical_tool_calls(self.tool_calls)
            self.request_body.messages.add_message(role='assistant', tool_calls=canonical_calls)

            return self._parse_tool_calls_to_intel(canonical_calls)

        if not self.response_str:
            return retry_on_empty_completion(self)

        return self._validate_text_response()

    def retry_request_to_intel(
        self, retry_event_description: str, retry_user_prompt: Prompt | str
    ) -> IntelType:
        return retry_with_prompt(self, retry_event_description, retry_user_prompt)

    def _validate_text_response(self) -> IntelType:
        """Store and return the text reply, or steer the model until it complies.

        Prose where the schema demands JSON takes two repairs before the retry
        chain: a single fenced JSON block is unwrapped, and prose aimed at a
        DefaultIntel target is kept as text. Anything else re-prompts with the
        validation errors.
        """
        try:
            intel_object = validate_response_to_intel(self.response_str, self.intel)
        except ValueError as error:
            return self._repair_unparsable_response(error)

        if intel_object is None:
            message = 'Failed to validate response from prompt into intel object.'
            raise LlmExternalError(message)

        self._store_assistant_text(self.response_str)

        recorder_add_llm_success_event(
            description='Validated response from prompt into intel object.',
            event_id=self.recorder_event_id,
            intel=intel_object,
        )

        return intel_object

    def _repair_unparsable_response(self, error: ValueError) -> IntelType:
        """Rescue an unparsable reply, or re-prompt with the validation errors."""
        fenced = validate_fenced_json_response(self.response_str, self.intel)

        if fenced is not None:
            fenced_intel, fenced_json = fenced
            self._store_assistant_text(fenced_json)

            recorder_add_llm_success_event(
                description='Validated fenced JSON response into intel object.',
                event_id=self.recorder_event_id,
                intel=fenced_intel,
            )

            return fenced_intel

        if should_fallback_to_default_text(self.response_str, self.intel, error):
            default_intel = DefaultIntel(text=self.response_str)
            self._store_assistant_text(self.response_str)

            recorder_add_llm_success_event(
                description='Response was plain text; stored it in DefaultIntel.',
                event_id=self.recorder_event_id,
                intel=default_intel,
            )

            return default_intel

        recorder_add_llm_failure_event(error, self.recorder_event_id)

        return retry_with_prompt(
            self,
            'Validation of response to intel object failed, '
            'retrying with validation errors prompt.',
            service_system_validation_error_prompt(error),
        )

    def _store_assistant_text(self, text: str) -> None:
        self.request_body.messages.add_message(role='assistant', text=text)

    def _http_request_to_response_str(self) -> None:
        http_connector = HttpConnector()

        try:
            response_intel = self._send_http_request(http_connector)
        except HttpConnectorError as error:
            if not self._heal_rejected_tool_calls(str(error)):
                raise

            response_intel = self._send_http_request(http_connector)

        choice = first_choice(response_intel.json_data)
        response_message = choice['message']

        self.response_str = response_message.get('content') or ''
        self.tool_calls = response_message.get('tool_calls') or None
        self.finish_reason = choice.get('finish_reason')
        self.cache_summary = prompt_cache_summary(response_intel.json_data)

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

    def _parse_tool_calls_to_intel(self, canonical_calls: list[dict]) -> ToolCallsIntel:
        tool_calls_intel = parse_tool_calls(
            self.tool_calls or [], canonical_calls, self.response_str or ''
        )

        recorder_add_tool_call_event(tool_calls_intel, self.recorder_event_id)

        return tool_calls_intel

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
