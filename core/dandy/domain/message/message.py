from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator
from dandy.domain.message.content import ImageUrl, InputAudio, MessageContent
from dandy.domain.tokens.estimate import (
    TOKEN_COUNT_ROLE_OVERHEAD,
    TOKEN_COUNT_TOOL_CALL_ID_OVERHEAD,
    get_estimated_token_count_for_string,
    get_estimated_token_count_for_tool_calls,
)
from dandy.domain.message.media import path_size_or_zero
from dandy.domain.tool.arguments import canonical_tool_calls
from dandy.shared.files import get_file_extension_from_url_string
from dandy.shared.hashing import HashMixin, dump_model
from dandy.shared.media import (
    get_audio_format_from_base64_string,
    get_image_mime_type_from_base64_string,
)

RoleLiteralStr = Literal['user', 'assistant', 'system', 'tool']


class Message(HashMixin, BaseModel):
    role: RoleLiteralStr
    content: list[MessageContent] = Field(default_factory=list)
    tool_call_id: str | None = None
    tool_calls: list[dict] | None = None

    _token_count_cache: tuple | None = PrivateAttr(default=None)

    def hash_state(self) -> Any:
        return dump_model(super().model_dump)

    @field_validator('content', mode='before')
    @classmethod
    def _coerce_wire_content(cls, value: object) -> object:
        """Accept the OpenAI wire shape, where tool content is a plain string."""
        if value is None:
            return []

        if isinstance(value, str):
            return [MessageContent(type='text', text=value)]

        return value

    @property
    def text_content(self) -> str:
        return ''.join(
            message_content.text or '' for message_content in self.content if message_content.text
        )

    def canonicalize_tool_calls(self) -> int:
        """Rewrite this message's tool calls so the endpoint accepts them replayed.

        Returns how many calls changed, so a caller can tell whether the
        repair is worth a retry.
        """
        if not self.tool_calls:
            return 0

        canonical_calls = canonical_tool_calls(self.tool_calls)
        changed = sum(
            1
            for original, canonical in zip(self.tool_calls, canonical_calls, strict=True)
            if original is not canonical
        )

        if changed:
            self.tool_calls = canonical_calls

        return changed

    def _token_count_fingerprint(self) -> tuple:
        content_key = tuple(
            (
                message_content.type,
                hash(message_content.text) if message_content.text is not None else 0,
                message_content.image_url.detail if message_content.image_url is not None else None,
                len(message_content.input_audio.data)
                if message_content.input_audio is not None
                else 0,
                hash(message_content.media_path) if message_content.media_path is not None else 0,
                path_size_or_zero(message_content.media_path),
            )
            for message_content in self.content
        )

        if self.tool_calls:
            tool_calls_parts = []
            for tool_call in self.tool_calls:
                function = tool_call.get('function') or {}
                arguments = function.get('arguments', '')
                arguments_hash = (
                    hash(arguments) if isinstance(arguments, str) else hash(str(arguments))
                )
                tool_calls_parts.append((tool_call.get('id'), function.get('name'), arguments_hash))
            tool_calls_key: tuple | None = tuple(tool_calls_parts)
        else:
            tool_calls_key = None

        return (self.role, self.tool_call_id, content_key, tool_calls_key)

    @property
    def estimated_token_count(self) -> int:
        fingerprint = self._token_count_fingerprint()
        cached = self._token_count_cache

        if cached is not None and cached[0] == fingerprint:
            return cached[1]

        token_count = TOKEN_COUNT_ROLE_OVERHEAD

        if self.tool_call_id:
            token_count += TOKEN_COUNT_TOOL_CALL_ID_OVERHEAD + get_estimated_token_count_for_string(
                self.tool_call_id
            )

        if self.tool_calls:
            token_count += get_estimated_token_count_for_tool_calls(self.tool_calls)
        else:
            for message_content in self.content:
                token_count += message_content.estimated_token_count()

        self._token_count_cache = (fingerprint, token_count)

        return token_count

    def model_dump(self, *args, **kwargs) -> dict:
        kwargs['exclude_none'] = True

        if self.role == 'tool' or self.tool_calls:
            caller_exclude = kwargs.get('exclude')
            if caller_exclude is None:
                kwargs['exclude'] = {'content'}
            elif isinstance(caller_exclude, set):
                kwargs['exclude'] = caller_exclude | {'content'}
            elif isinstance(caller_exclude, dict):
                kwargs['exclude'] = {**caller_exclude, 'content': True}
            else:
                kwargs['exclude'] = {*caller_exclude, 'content'}

        model_dict = super().model_dump(*args, **kwargs)

        if self.role == 'tool':
            model_dict['content'] = self.text_content
        elif self.tool_calls:
            model_dict['content'] = None
        elif 'content' in model_dict:
            model_dict['content'] = [
                message_content.wire_part() for message_content in self.content
            ]

        return model_dict

    def add_content_from_text(self, text: str) -> None:
        self.content.append(MessageContent(type='text', text=text))

    def add_content_from_image_url(self, image_url: str) -> None:
        self.content.append(MessageContent(type='image_url', image_url=ImageUrl(url=image_url)))

    def add_content_from_image_file_path(self, image_file_path: Path | str) -> None:
        self.content.append(
            MessageContent(
                type='image_url', image_url=ImageUrl(detail='auto'), media_path=str(image_file_path)
            )
        )

    def add_content_from_image_base64_string(self, image_base64_string: str) -> None:
        self.content.append(
            MessageContent(
                type='image_url',
                image_url=ImageUrl(
                    url=f'data:{get_image_mime_type_from_base64_string(image_base64_string)};base64,{image_base64_string}'
                ),
            )
        )

    def add_content_from_input_audio_url(self, input_audio_url: str) -> None:
        self.content.append(
            MessageContent(
                type='input_audio',
                input_audio=InputAudio(
                    data=input_audio_url, format=get_file_extension_from_url_string(input_audio_url)
                ),
            )
        )

    def add_content_from_input_audio_file_path(self, input_audio_file_path: Path | str) -> None:
        self.content.append(
            MessageContent(
                type='input_audio', input_audio=InputAudio(), media_path=str(input_audio_file_path)
            )
        )

    def add_content_from_input_audio_base64_string(self, input_audio_base64_string: str) -> None:
        self.content.append(
            MessageContent(
                type='input_audio',
                input_audio=InputAudio(
                    data=input_audio_base64_string,
                    format=get_audio_format_from_base64_string(input_audio_base64_string),
                ),
            )
        )
