"""The JSON schema of an Intel class."""

import json
from dataclasses import dataclass

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class IntelSchemaSnippet(BaseSnippet):
    intel_class: type[BaseIntel]

    def _to_str(self) -> str:
        return str(json.dumps(self.intel_class.model_json_schema(), indent=4)) + '\n'
