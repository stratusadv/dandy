from dataclasses import dataclass

from dandy_ide.domain.discover.links import IdeLink


@dataclass(frozen=True)
class InlineSpan:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strikethrough: bool = False
    link_url: str | None = None
    ide_link: IdeLink | None = None


@dataclass(frozen=True)
class HeadingBlock:
    level: int
    spans: tuple[InlineSpan, ...]


@dataclass(frozen=True)
class ParagraphBlock:
    lines: tuple[tuple[InlineSpan, ...], ...]


@dataclass(frozen=True)
class CodeBlock:
    language: str
    display_language: str
    lines: tuple[str, ...]


@dataclass(frozen=True)
class ListItem:
    marker: str
    indent: int
    spans: tuple[InlineSpan, ...]
    checked: bool | None = None


@dataclass(frozen=True)
class ListBlock:
    ordered: bool
    items: tuple[ListItem, ...]


@dataclass(frozen=True)
class QuoteBlock:
    blocks: tuple['MarkdownBlock', ...]


@dataclass(frozen=True)
class RuleBlock:
    pass


@dataclass(frozen=True)
class TableBlock:
    headers: tuple[tuple[InlineSpan, ...], ...]
    alignments: tuple[str, ...]
    rows: tuple[tuple[tuple[InlineSpan, ...], ...], ...]


MarkdownBlock = (
    HeadingBlock | ParagraphBlock | CodeBlock | ListBlock | QuoteBlock | RuleBlock | TableBlock
)
