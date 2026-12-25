"""A line of text, optionally labeled."""

from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class TextSnippet(BaseSnippet):
    text: str
    label: str = ''

    def _to_str(self) -> str:
        if self.label != '':
            return f'**{self.label}**: {self.text}\n'
        return f'{self.text}\n'
