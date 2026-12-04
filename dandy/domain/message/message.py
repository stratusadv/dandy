from pathlib import Path
from typing import Any, Iterator, Literal

from pydantic import BaseModel, Field, PrivateAttr, field_validator
from dandy.domain.tokens.estimate import (
    TOKEN_COUNT_REQUEST_OVERHEAD,
    TOKEN_COUNT_ROLE_OVERHEAD,
    TOKEN_COUNT_TOOL_CALL_ID_OVERHEAD,
    get_estimated_token_count_for_audio,
    get_estimated_token_count_for_audio_length,
    get_estimated_token_count_for_image,
    get_estimated_token_count_for_string,
    get_estimated_token_count_for_tool_calls,
)
from dandy.domain.message.media import (
    MEDIA_KIND_AUDIO,
    MEDIA_KIND_IMAGE,
    audio_data_from_path,
    audio_payload_length_from_path,
    image_data_uri_from_path,
    media_placeholder_text,
    path_size_or_zero,
)
from dandy.domain.tool.arguments import canonical_tool_calls
from dandy.shared.files import get_file_extension_from_url_string
from dandy.shared.hashing import HashMixin, dump_model
from dandy.shared.media import (
    get_audio_format_from_base64_string,
    get_image_mime_type_from_base64_string,
)

RoleLiteralStr = Literal['user', 'assistant', 'system', 'tool']
DetailLiteralStr = Literal['auto', 'low', 'high']
TypeLiteralStr = Literal['text', 'image_url', 'input_audio']


class ImageUrl(BaseModel):
    url: str = ''
    detail: DetailLiteralStr = 'auto'


class InputAudio(BaseModel):
    data: str = ''
    format: str = ''

    def as_data_encoded_base64(self) -> str:
        return f'data:audio/{self.format};base64,{self.data}'


class MessageContent(BaseModel):
    type: TypeLiteralStr
    text: str | None = None
    image_url: ImageUrl | None = None
    input_audio: InputAudio | None = None
    media_path: str | None = None

    """A media part with `media_path` carries no payload of its own.

    The payload lives on disk and is encoded into the request body when the
    request is built, so the conversation, its token estimate, its hash, and a
    saved session never hold megabytes of base64. A part whose file cannot be
    read reaches the model as a text placeholder instead of failing the turn.
    """

    @property
    def is_path_media(self) -> bool:
        return self.media_path is not None and self.type in {'image_url', 'input_audio'}

    def as_str(self) -> str:
        if self.type == 'text' and self.text:
            return self.text

        if self.is_path_media:
            return str(self.media_path)

        if self.type == 'image_url' and self.image_url:
            return self.image_url.__str__()

        if self.type == 'input_audio' and self.input_audio:
            return self.input_audio.as_data_encoded_base64()

        return self.__str__()

    def wire_part(self) -> dict:
        """The OpenAI wire shape of this part, reading path media from disk."""
        if not self.is_path_media:
            return self.model_dump(exclude_none=True)

        if self.type == 'image_url':
            data_uri = image_data_uri_from_path(self.media_path or '')

            if data_uri is None:
                return {
                    'type': 'text',
                    'text': media_placeholder_text(MEDIA_KIND_IMAGE, self.media_path or ''),
                }

            detail = self.image_url.detail if self.image_url is not None else 'auto'

            return {'type': 'image_url', 'image_url': {'url': data_uri, 'detail': detail}}

        encoded = audio_data_from_path(self.media_path or '')

        if encoded is None:
            return {
                'type': 'text',
                'text': media_placeholder_text(MEDIA_KIND_AUDIO, self.media_path or ''),
            }

        audio_format, payload = encoded

        return {'type': 'input_audio', 'input_audio': {'data': payload, 'format': audio_format}}

    def estimated_token_count(self) -> int:
        if self.type == 'text' and self.text:
            return get_estimated_token_count_for_string(self.text)

        if self.type == 'image_url':
            detail = self.image_url.detail if self.image_url is not None else 'auto'

            return get_estimated_token_count_for_image(detail)

        if self.type == 'input_audio':
            if self.is_path_media:
                return get_estimated_token_count_for_audio_length(
                    audio_payload_length_from_path(self.media_path or '')
                )

            if self.input_audio is not None:
                return get_estimated_token_count_for_audio(self.input_audio.data)

        return 0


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


class MessageHistory(HashMixin, BaseModel):
    messages: list[Message] = Field(default_factory=list)

    def __len__(self) -> int:
        return len(self.messages)

    def __getitem__(self, index: int) -> list[Message] | Message:
        return self.messages[index]

    def __iter__(self) -> Iterator[Message]:
        yield from self.messages

    def __setitem__(self, index: int, message: Message) -> None:
        self.messages[index] = message

    @property
    def estimated_token_count(self) -> int:
        return TOKEN_COUNT_REQUEST_OVERHEAD + sum(
            message.estimated_token_count for message in self.messages
        )

    @property
    def has_system_message(self) -> bool:
        return len(self.messages) > 0 and self.messages[0].role == 'system'

    def canonicalize_tool_calls(self) -> int:
        """Make every stored tool call and result replayable.

        Repairs each declaration through ``Message.canonicalize_tool_calls``
        and claims a declared id for each following result that is missing one
        (the loop stores results with the id the endpoint sent, so an idless
        call leaves its results dangling too). Returns how many messages
        changed.
        """
        changed = 0
        unclaimed_ids: list[str] = []

        for message in self.messages:
            if message.tool_calls:
                changed += message.canonicalize_tool_calls()
                unclaimed_ids = [
                    tool_call['id']
                    for tool_call in message.tool_calls
                    if isinstance(tool_call.get('id'), str) and tool_call['id']
                ]
                continue

            if message.role == 'tool' and not message.tool_call_id and unclaimed_ids:
                message.tool_call_id = unclaimed_ids.pop(0)
                changed += 1

        return changed

    def add_message(
        self,
        role: RoleLiteralStr,
        text: str | None = None,
        image_urls: list[str] | None = None,
        image_file_paths: list[Path | str] | None = None,
        image_base64_strings: list[str] | None = None,
        audio_urls: list[str] | None = None,
        audio_file_paths: list[Path | str] | None = None,
        audio_base64_strings: list[str] | None = None,
        tool_call_id: str | None = None,
        tool_calls: list[dict] | None = None,
        prepend: bool = False,
    ) -> None:
        message = Message(role=role, tool_call_id=tool_call_id, tool_calls=tool_calls)

        if text is not None:
            message.add_content_from_text(text=text)

        for image_url in image_urls or []:
            message.add_content_from_image_url(image_url=image_url)

        for image_file_path in image_file_paths or []:
            message.add_content_from_image_file_path(image_file_path=image_file_path)

        for image_base64_string in image_base64_strings or []:
            message.add_content_from_image_base64_string(image_base64_string=image_base64_string)

        for audio_url in audio_urls or []:
            message.add_content_from_input_audio_url(input_audio_url=audio_url)

        for audio_file_path in audio_file_paths or []:
            message.add_content_from_input_audio_file_path(input_audio_file_path=audio_file_path)

        for audio_base64_string in audio_base64_strings or []:
            message.add_content_from_input_audio_base64_string(
                input_audio_base64_string=audio_base64_string
            )

        if prepend:
            self.prepend(message)
        else:
            self.append(message)

    def append(self, message: Message) -> None:
        self.messages.append(message)

    def extend(self, messages: list[Message]) -> None:
        self.messages.extend(messages)

    def prepend(self, message: Message) -> None:
        self.messages.insert(0, message)
