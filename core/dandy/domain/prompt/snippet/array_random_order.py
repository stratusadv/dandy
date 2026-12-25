"""An array whose item order is reshuffled on every render."""

from dataclasses import dataclass
from random import shuffle

from dandy.domain.prompt.snippet.array import ArraySnippet


@dataclass(kw_only=True)
class ArrayRandomOrderSnippet(ArraySnippet):
    def _to_str(self) -> str:
        shuffle(self.items)
        return super()._to_str()
