"""A bulleted list, nested lists allowed."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet
from dandy.domain.prompt.snippet.lists import list_to_str


@dataclass(kw_only=True)
class UnorderedListSnippet(BaseSnippet):
    items: list

    def _to_str(self) -> str:
        return f'{list_to_str(items=self.items, ordered=False)}'
