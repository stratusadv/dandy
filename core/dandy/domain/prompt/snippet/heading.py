"""A level-two heading."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class HeadingSnippet(BaseSnippet):
    heading: str

    def _to_str(self) -> str:
        return f'## {self.heading}\n'
