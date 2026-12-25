"""One choice picked at random from a list."""

from dataclasses import dataclass
from random import randint

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class RandomChoiceSnippet(BaseSnippet):
    choices: list[str]

    def _to_str(self) -> str:
        return f'{self.choices[randint(0, len(self.choices) - 1)]}\n'
