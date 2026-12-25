"""A level-three heading."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class SubHeadingSnippet(BaseSnippet):
    sub_heading: str

    def _to_str(self) -> str:
        return f'### {self.sub_heading}\n'
