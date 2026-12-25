from typing import Literal

from pydantic import BaseModel

from dandy.domain.message.media import (
    MEDIA_KIND_AUDIO,
    MEDIA_KIND_IMAGE,
    audio_data_from_path,
    audio_payload_length_from_path,
    image_data_uri_from_path,
    media_placeholder_text,
)
from dandy.domain.tokens.estimate import (
    get_estimated_token_count_for_audio,
    get_estimated_token_count_for_audio_length,
    get_estimated_token_count_for_image,
    get_estimated_token_count_for_string,
)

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
