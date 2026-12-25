"""A bulleted list whose item order is reshuffled on every render."""

from dataclasses import dataclass
from random import shuffle

from dandy.domain.prompt.snippet.unordered_list import UnorderedListSnippet


@dataclass(kw_only=True)
class UnorderedRandomListSnippet(UnorderedListSnippet):
    def _to_str(self) -> str:
        shuffle(self.items)
        return super()._to_str()
