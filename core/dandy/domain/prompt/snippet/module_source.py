"""The source of an importable module."""

import importlib
import inspect
from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class ModuleSourceSnippet(BaseSnippet):
    module_name: str

    def _to_str(self) -> str:
        source = inspect.getsource(importlib.import_module(self.module_name))

        return f'\n{source}\n'
