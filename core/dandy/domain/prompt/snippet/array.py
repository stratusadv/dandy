"""A JSON-style array of quoted items."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class ArraySnippet(BaseSnippet):
    items: list[str]

    def _to_str(self) -> str:
        return '[\n' + ',\n'.join(f'"{item}"' for item in self.items) + '\n]\n'
