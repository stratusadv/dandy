"""A blank line."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class LineBreakSnippet(BaseSnippet):
    def _to_str(self) -> str:
        return '\n'
