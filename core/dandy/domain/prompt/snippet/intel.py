"""An Intel object rendered as its JSON dump."""

from dataclasses import dataclass

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class IntelSnippet(BaseSnippet):
    intel: BaseIntel

    def _to_str(self) -> str:
        return self.intel.model_dump_json(indent=4) + '\n'
