from __future__ import annotations

import importlib
import inspect
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from random import randint, shuffle
from typing import TYPE_CHECKING, Sequence

from dandy.shared.files import (
    get_directory_listing,
    get_directory_path_or_exception,
    get_file_path_or_exception,
    read_from_file,
)

if TYPE_CHECKING:
    from pathlib import Path

    from dandy.domain.intel.intel import BaseIntel
    from dandy.domain.prompt.prompt import Prompt


def _append_list_to_parts(
    parts: list[str],
    items: list | tuple | set,
    ordered: bool,
    indent: int,
    ordered_number_prefix: str,
) -> None:
    ordered_correction = 1
    indent_str = '    ' * indent

    for item_index, item in enumerate(items):
        parts.append(indent_str)

        if isinstance(item, (list, tuple, set)):
            ordered_correction -= 1
            _append_list_to_parts(
                parts=parts,
                items=item,
                ordered=ordered,
                indent=indent + 1,
                ordered_number_prefix=f'{ordered_number_prefix}{item_index + ordered_correction}.',
            )
        elif ordered:
            parts.append(f'{ordered_number_prefix}{item_index + ordered_correction}. {item}\n')
        else:
            parts.append(f'- {item}\n')


def list_to_str(
    items: list, ordered: bool = False, indent: int = 0, ordered_number_prefix: str = ''
) -> str:
    parts: list[str] = []
    _append_list_to_parts(
        parts=parts,
        items=items,
        ordered=ordered,
        indent=indent,
        ordered_number_prefix=ordered_number_prefix,
    )
    return ''.join(parts)


@dataclass(kw_only=True)
class BaseSnippet(ABC):
    triple_backtick: bool = False
    triple_backtick_inner_label: str | None = None
    triple_backtick_outer_label: str | None = None

    def __str__(self) -> str:
        return self.to_str()

    def to_str(self) -> str:
        snippet_str = ''

        if self.triple_backtick:
            if self.triple_backtick_outer_label:
                snippet_str += f'**{self.triple_backtick_outer_label}**\n'

            inner_label = self.triple_backtick_inner_label or ''
            body = self._to_str()
            opening_newline = '' if body.startswith('\n') else '\n'
            closing_newline = '' if body.endswith('\n') else '\n'

            snippet_str += f'```{inner_label}{opening_newline}{body}{closing_newline}```\n'
        else:
            snippet_str += self._to_str()

        return snippet_str

    @abstractmethod
    def _to_str(self) -> str:
        pass


@dataclass(kw_only=True)
class ArraySnippet(BaseSnippet):
    items: list[str]

    def _to_str(self) -> str:
        return '[\n' + ',\n'.join(f'"{item}"' for item in self.items) + '\n]\n'


@dataclass(kw_only=True)
class ArrayRandomOrderSnippet(ArraySnippet):
    def _to_str(self) -> str:
        shuffle(self.items)
        return super()._to_str()


@dataclass(kw_only=True)
class DictionarySnippet(BaseSnippet):
    dictionary: dict

    def _to_str(self) -> str:
        return json.dumps(self.dictionary, indent=4) + '\n'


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


@dataclass(kw_only=True)
class DividerSnippet(BaseSnippet):
    def _to_str(self) -> str:
        return '----------\n'


@dataclass(kw_only=True)
class FileSnippet(BaseSnippet):
    file_path: str | Path
    relative_parents: int = 0
    encoding: str = 'utf-8'

    def _to_str(self) -> str:
        self.file_path = get_file_path_or_exception(file_path=self.file_path)

        return read_from_file(self.file_path, encoding=self.encoding) + '\n'


@dataclass(kw_only=True)
class HeadingSnippet(BaseSnippet):
    heading: str

    def _to_str(self) -> str:
        return f'## {self.heading}\n'


@dataclass(kw_only=True)
class LineBreakSnippet(BaseSnippet):
    def _to_str(self) -> str:
        return '\n'


@dataclass(kw_only=True)
class IntelSnippet(BaseSnippet):
    intel: BaseIntel

    def _to_str(self) -> str:
        return self.intel.model_dump_json(indent=4) + '\n'


@dataclass(kw_only=True)
class IntelSchemaSnippet(BaseSnippet):
    intel_class: type[BaseIntel]

    def _to_str(self) -> str:
        return str(json.dumps(self.intel_class.model_json_schema(), indent=4)) + '\n'


@dataclass(kw_only=True)
class ModuleSourceSnippet(BaseSnippet):
    module_name: str

    def _to_str(self) -> str:
        source = inspect.getsource(importlib.import_module(self.module_name))

        return f'\n{source}\n'


@dataclass(kw_only=True)
class ObjectSourceSnippet(BaseSnippet):
    object_module_name: str

    def _to_str(self) -> str:
        module_name = '.'.join(self.object_module_name.split('.')[:-1])
        object_name = self.object_module_name.split('.')[-1]

        module = importlib.import_module(module_name)

        source = inspect.getsource(getattr(module, object_name))

        return f'\n{source}\n'


@dataclass(kw_only=True)
class OrderedListSnippet(BaseSnippet):
    items: list

    def _to_str(self) -> str:
        return f'{list_to_str(items=self.items, ordered=True)}'


@dataclass(kw_only=True)
class PromptSnippet(BaseSnippet):
    prompt: Prompt | str

    def _to_str(self) -> str:
        if isinstance(self.prompt, str):
            return f'{self.prompt}\n'

        return f'{self.prompt.to_str()}\n'


@dataclass(kw_only=True)
class RandomChoiceSnippet(BaseSnippet):
    choices: list[str]

    def _to_str(self) -> str:
        return f'{self.choices[randint(0, len(self.choices) - 1)]}\n'


@dataclass(kw_only=True)
class SubHeadingSnippet(BaseSnippet):
    sub_heading: str

    def _to_str(self) -> str:
        return f'### {self.sub_heading}\n'


@dataclass(kw_only=True)
class TextSnippet(BaseSnippet):
    text: str
    label: str = ''

    def _to_str(self) -> str:
        if self.label != '':
            return f'**{self.label}**: {self.text}\n'
        return f'{self.text}\n'


@dataclass(kw_only=True)
class TitleSnippet(BaseSnippet):
    title: str

    def _to_str(self) -> str:
        return f'# {self.title}\n'


@dataclass(kw_only=True)
class UnorderedListSnippet(BaseSnippet):
    items: list

    def _to_str(self) -> str:
        return f'{list_to_str(items=self.items, ordered=False)}'


@dataclass(kw_only=True)
class UnorderedRandomListSnippet(UnorderedListSnippet):
    def _to_str(self) -> str:
        shuffle(self.items)
        return super()._to_str()
