"""The source of one object inside an importable module."""

import importlib
import inspect
from dataclasses import dataclass

from dandy.domain.prompt.snippet.base import BaseSnippet


@dataclass(kw_only=True)
class ObjectSourceSnippet(BaseSnippet):
    object_module_name: str

    def _to_str(self) -> str:
        module_name = '.'.join(self.object_module_name.split('.')[:-1])
        object_name = self.object_module_name.split('.')[-1]

        module = importlib.import_module(module_name)

        source = inspect.getsource(getattr(module, object_name))

        return f'\n{source}\n'
