"""A dictionary rendered as indented JSON."""

import json
from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class DictionarySnippet(BaseSnippet):
    dictionary: dict

    def _to_str(self) -> str:
        return json.dumps(self.dictionary, indent=4) + '\n'
