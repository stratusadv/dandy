"""Filling the LLM request body from the config and the call's arguments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from dandy.domain.intel.factory import IntelFactory
from dandy.domain.prompt.prompt import Prompt
from dandy.domain.tool.tool import to_tool_instances

if TYPE_CHECKING:
    from pathlib import Path

    from pydantic.main import IncEx

    from dandy.domain.intel.typing import IntelType
    from dandy.domain.message.history import MessageHistory
    from dandy.domain.request.request import LlmRequestBody
    from dandy.domain.tool.tool import ToolType
    from dandy.infrastructure.llm.config import LlmConfig


def sync_request_body_with_config(request_body: LlmRequestBody, llm_config: LlmConfig) -> None:
    """Copy the live config's model and options onto the request body."""
    request_body.model = llm_config.model

    for key, value in llm_config.options.model_dump(exclude_none=True).items():
        setattr(request_body, key, value)

    if llm_config.prompt_cache_key is not None:
        request_body.prompt_cache_key = llm_config.prompt_cache_key


@dataclass(frozen=True)
class MediaParts:
    """The audio and image attachments that ride along as extra user messages."""

    audio_urls: list[str] | None = None
    audio_file_paths: list[str | Path] | None = None
    audio_base64_strings: list[str] | None = None
    image_urls: list[str] | None = None
    image_file_paths: list[str | Path] | None = None
    image_base64_strings: list[str] | None = None

    def apply_to(self, messages: MessageHistory) -> None:
        if self.audio_urls or self.audio_file_paths or self.audio_base64_strings:
            messages.add_message(
                role='user',
                audio_urls=self.audio_urls,
                audio_file_paths=self.audio_file_paths,
                audio_base64_strings=self.audio_base64_strings,
            )

        if self.image_urls or self.image_file_paths or self.image_base64_strings:
            messages.add_message(
                role='user',
                image_urls=self.image_urls,
                image_file_paths=self.image_file_paths,
                image_base64_strings=self.image_base64_strings,
            )


def apply_request_options(
    request_body: LlmRequestBody,
    system_prompt_str: str,
    tools: list[ToolType] | None,
    tool_choice: str | dict | None,
    message_history: MessageHistory | None,
    replace_message_history: bool,
    prompt: Prompt | str | None,
    media: MediaParts,
) -> None:
    """Shape the request body for one call: tools, history, prompt, and media."""
    if tools is not None:
        request_body.tools = [tool.to_function_dict() for tool in to_tool_instances(tools)]
        request_body.response_format = None
        request_body.tool_choice = tool_choice
    else:
        request_body.tools = None
        request_body.tool_choice = None

    if message_history is not None:
        if replace_message_history:
            request_body.messages = message_history
        else:
            request_body.messages.extend(message_history.messages)

    if not request_body.messages.has_system_message:
        request_body.messages.add_message(role='system', text=system_prompt_str, prepend=True)

    if prompt is not None:
        request_body.messages.add_message(role='user', text=Prompt(prompt).to_str())

    media.apply_to(request_body.messages)


def request_json_schema(
    intel: IntelType, include_fields: IncEx | None, exclude_fields: IncEx | None
) -> dict:
    return IntelFactory.intel_to_json_inc_ex_schema(
        intel=intel, include=include_fields, exclude=exclude_fields
    )
