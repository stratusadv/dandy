"""A directory tree rendered as an unordered list."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

from dandy.domain.prompt.snippet.base import BaseSnippet
from dandy.domain.prompt.snippet.unordered_list import UnorderedListSnippet
from dandy.shared.files import get_directory_listing, get_directory_path_or_exception

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(kw_only=True)
class DirectoryListSnippet(BaseSnippet):
    directory_path: str | Path
    max_depth: int | None = None
    file_extensions: Sequence[str] | None = None

    def _to_str(self) -> str:
        dir_path = get_directory_path_or_exception(dir_path=self.directory_path)

        return UnorderedListSnippet(
            items=get_directory_listing(
                dir_path=dir_path, max_depth=self.max_depth, file_extensions=self.file_extensions
            )
        ).to_str()
