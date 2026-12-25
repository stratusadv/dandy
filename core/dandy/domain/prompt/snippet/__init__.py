"""Prompt snippets: small pieces of content that render themselves into a prompt.

The module was promoted to this package because the 277-line registry of 21
snippet classes was edited for every new snippet; adding one is now a new
file. The package path stays the import surface — `prompt.py` and the tests
import `from dandy.domain.prompt import snippet` and reach every class (and
`list_to_str`) through this re-export.
"""

from dandy.domain.prompt.snippet.array import ArraySnippet
from dandy.domain.prompt.snippet.array_random_order import ArrayRandomOrderSnippet
from dandy.domain.prompt.snippet.base import BaseSnippet
from dandy.domain.prompt.snippet.directory_list import DirectoryListSnippet
from dandy.domain.prompt.snippet.divider import DividerSnippet
from dandy.domain.prompt.snippet.dictionary import DictionarySnippet
from dandy.domain.prompt.snippet.file import FileSnippet
from dandy.domain.prompt.snippet.heading import HeadingSnippet
from dandy.domain.prompt.snippet.intel import IntelSnippet
from dandy.domain.prompt.snippet.intel_schema import IntelSchemaSnippet
from dandy.domain.prompt.snippet.line_break import LineBreakSnippet
from dandy.domain.prompt.snippet.lists import list_to_str
from dandy.domain.prompt.snippet.module_source import ModuleSourceSnippet
from dandy.domain.prompt.snippet.object_source import ObjectSourceSnippet
from dandy.domain.prompt.snippet.ordered_list import OrderedListSnippet
from dandy.domain.prompt.snippet.prompt import PromptSnippet
from dandy.domain.prompt.snippet.random_choice import RandomChoiceSnippet
from dandy.domain.prompt.snippet.sub_heading import SubHeadingSnippet
from dandy.domain.prompt.snippet.text import TextSnippet
from dandy.domain.prompt.snippet.title import TitleSnippet
from dandy.domain.prompt.snippet.unordered_list import UnorderedListSnippet
from dandy.domain.prompt.snippet.unordered_random_list import UnorderedRandomListSnippet

__all__ = [
    'ArrayRandomOrderSnippet',
    'ArraySnippet',
    'BaseSnippet',
    'DictionarySnippet',
    'DirectoryListSnippet',
    'DividerSnippet',
    'FileSnippet',
    'HeadingSnippet',
    'IntelSchemaSnippet',
    'IntelSnippet',
    'LineBreakSnippet',
    'ModuleSourceSnippet',
    'ObjectSourceSnippet',
    'OrderedListSnippet',
    'PromptSnippet',
    'RandomChoiceSnippet',
    'SubHeadingSnippet',
    'TextSnippet',
    'TitleSnippet',
    'UnorderedListSnippet',
    'UnorderedRandomListSnippet',
    'list_to_str',
]
