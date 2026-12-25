from __future__ import annotations

import re
from typing import TYPE_CHECKING

from dandy.application.diligence.diligence import BaseDiligence
from dandy.application.diligence.stop_word_removal.constants import STOP_WORDS

if TYPE_CHECKING:
    from dandy.infrastructure.llm.connector import LlmConnector

_STOP_WORDS_PATTERN = re.compile(r'\b(' + '|'.join(re.escape(word) for word in STOP_WORDS) + r')\b')
_WHITESPACE_PATTERN = re.compile(r'\s+')


class StopWordRemovalDiligence(BaseDiligence):
    requires_new_llm_request: bool = False
    _SYSTEM_INSTRUCTION: str = 'Assume Stop Words'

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
                        content_item.text = cls.remove_stop_words(content_item.text)

        cls._prepend_system_instruction(llm_connector, cls._SYSTEM_INSTRUCTION)

    @staticmethod
    def remove_stop_words(text: str) -> str:
        cleaned_text = _STOP_WORDS_PATTERN.sub('', text.lower())

        return _WHITESPACE_PATTERN.sub(' ', cleaned_text).strip()
