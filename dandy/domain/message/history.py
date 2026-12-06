from pathlib import Path
from typing import Iterator

from pydantic import BaseModel, Field
from dandy.domain.message.message import Message, RoleLiteralStr
from dandy.domain.tokens.estimate import TOKEN_COUNT_REQUEST_OVERHEAD
from dandy.shared.hashing import HashMixin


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
