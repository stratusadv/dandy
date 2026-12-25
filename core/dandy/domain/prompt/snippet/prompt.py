"""Another Prompt (or a bare string) nested into this one."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from dandy.domain.prompt.snippet.base import BaseSnippet

if TYPE_CHECKING:
    from dandy.domain.prompt.prompt import Prompt


@dataclass(kw_only=True)
class PromptSnippet(BaseSnippet):
    prompt: Prompt | str

    def _to_str(self) -> str:
        if isinstance(self.prompt, str):
            return f'{self.prompt}\n'

        return f'{self.prompt.to_str()}\n'
