from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.application.diligence.diligence import BaseDiligence
from dandy.application.diligence.vowel_removal.constants import VOWELS

if TYPE_CHECKING:
    from dandy.infrastructure.llm.connector import LlmConnector

_VOWEL_TRANSLATION_TABLE = str.maketrans('', '', ''.join(VOWELS))


class VowelRemovalDiligence(BaseDiligence):
    _SYSTEM_INSTRUCTION: str = 'Assume Vowels'

    @classmethod
    def apply(cls, llm_connector: LlmConnector) -> None:
        for message_or_group in llm_connector.request_body.messages:
            messages = (
                message_or_group if isinstance(message_or_group, list) else (message_or_group,)
            )
            for message in messages:
                for content_item in message.content:
                    if (
                        content_item.text is not None
                        and content_item.text != cls._SYSTEM_INSTRUCTION
                    ):
                        content_item.text = cls.remove_vowels(content_item.text)

        cls._prepend_system_instruction(llm_connector, cls._SYSTEM_INSTRUCTION)

    @staticmethod
    def remove_vowels(text: str) -> str:
        return text.lower().translate(_VOWEL_TRANSLATION_TABLE)
