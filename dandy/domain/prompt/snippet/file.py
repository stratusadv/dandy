"""A file's contents."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from dandy.domain.prompt.snippet.base import BaseSnippet
from dandy.shared.files import get_file_path_or_exception, read_from_file

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(kw_only=True)
class FileSnippet(BaseSnippet):
    file_path: str | Path
    relative_parents: int = 0
    encoding: str = 'utf-8'

    def _to_str(self) -> str:
        self.file_path = get_file_path_or_exception(file_path=self.file_path)

        return read_from_file(self.file_path, encoding=self.encoding) + '\n'
