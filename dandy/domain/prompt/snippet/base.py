"""The snippet ABC: a chunk of prompt content that renders itself to a string."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(kw_only=True)
class BaseSnippet(ABC):
    triple_backtick: bool = False
    triple_backtick_inner_label: str | None = None
    triple_backtick_outer_label: str | None = None

    def __str__(self) -> str:
        return self.to_str()

    def to_str(self) -> str:
        snippet_str = ''

        if self.triple_backtick:
            if self.triple_backtick_outer_label:
                snippet_str += f'**{self.triple_backtick_outer_label}**\n'

            inner_label = self.triple_backtick_inner_label or ''
            body = self._to_str()
            opening_newline = '' if body.startswith('\n') else '\n'
            closing_newline = '' if body.endswith('\n') else '\n'

            snippet_str += f'```{inner_label}{opening_newline}{body}{closing_newline}```\n'
        else:
            snippet_str += self._to_str()

        return snippet_str

    @abstractmethod
    def _to_str(self) -> str:
        pass
