"""The html.parser walk that collects a document's content as blocks."""

from collections.abc import Callable
from html.parser import HTMLParser
from urllib.parse import urljoin

from dandy.application.agent.intelligence.tools.web.extract.blocks import Block
from dandy.application.agent.intelligence.tools.web.extract.scrub import (
    Selector,
    is_chrome,
    is_payload,
    matches_any,
)


def _collapse(text: str) -> str:
    return ' '.join(text.split())


_HEADING_TAGS = ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')

# Tags that never take an end tag. Counting them as open elements would strand
# the skip and selection depths on real pages, silencing everything that
# followed the first `<input>` or `<br>`.
_VOID_TAGS = frozenset(
    {
        'area',
        'base',
        'br',
        'col',
        'embed',
        'hr',
        'img',
        'input',
        'link',
        'meta',
        'param',
        'source',
        'track',
        'wbr',
    }
)

_EMPHASIS_MARKERS = {'b': '**', 'code': '`', 'em': '*', 'i': '*', 'strong': '**'}


def _image_markdown(attributes: dict[str, str | None], absolute: Callable[[str], str]) -> str:
    """Render an `img` as markdown, or nothing when it names no source."""
    source = (attributes.get('src') or '').strip()

    if not source:
        return ''

    alt = _collapse(attributes.get('alt') or '') or 'image'

    return f'![{alt}]({absolute(source)})'


class _ContentParser(HTMLParser):
    """Collect a document's content as blocks carrying inline markdown.

    Unlike a flat text dump this keeps the shapes that make prose readable —
    heading levels, nested lists, quotes, fenced code, inline links — so the
    model reads a document instead of a bag of lines.

    Nesting is tracked with a stack of open tags rather than a bare counter, so
    void elements cannot skew it and an end tag for something already closed is
    simply ignored. Skipped (payload and chrome) and selected subtrees end when
    the open stack returns to the depth the subtree started at, which keeps a
    stray unclosed tag from silencing the rest of a real-world page.

    When selectors are given, only the subtrees whose start tag matches are
    read. Payload tags stay skipped inside a selected subtree; chrome tags do
    not, so an explicitly selected `nav` still reads.
    """

    def __init__(self, base_url: str, selectors: list[Selector] | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url: str = base_url
        self.selectors: list[Selector] = selectors or []
        self.title: str = ''
        self.links: list[tuple[str, str]] = []
        self.blocks: list[Block] = []

        self._open_tags: list[str] = []
        self._skip_below: int | None = None
        self._selected_below: int | None = None
        self._in_title: bool = False
        self._in_pre: bool = False
        self._pre_lines: list[str] = []
        self._heading_level: int = 0
        self._list_stack: list[str] = []
        self._quote_depth: int = 0
        self._row_cells: list[str] = []
        self._in_cell: bool = False
        self._inline: list[str] = []
        self._link: tuple[str, int] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)

        if tag not in _VOID_TAGS:
            self._open_tags.append(tag)

        if tag == 'title':
            self._in_title = True

        if self._skip_below is not None:
            return

        if is_payload(tag):
            self._skip_below = len(self._open_tags) - 1
            return

        # A void element never sends an end tag, so skipping "below" it would
        # never end; an `<input>` is chrome by itself and needs no subtree skip.
        chrome = tag not in _VOID_TAGS and is_chrome(tag, attributes)

        if self._selected_below is None and self.selectors:
            if matches_any(self.selectors, tag, attributes):
                self._selected_below = len(self._open_tags) - 1
            elif chrome:
                self._skip_below = len(self._open_tags) - 1
                return
            else:
                return
        elif self._selected_below is None and chrome:
            self._skip_below = len(self._open_tags) - 1
            return

        self._enter(tag, attributes)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)
        elif self._skip_below is None:
            self._leave(tag)

    def handle_endtag(self, tag: str) -> None:
        was_open = tag in self._open_tags
        self._unwind_to(tag)

        if self._skip_below is not None:
            if len(self._open_tags) <= self._skip_below:
                self._skip_below = None

            return

        if tag == 'title':
            self._in_title = False

        inside_selection = self._selected_below is not None
        closes_selection = inside_selection and len(self._open_tags) <= self._selected_below

        if was_open and (inside_selection or not self.selectors):
            self._leave(tag)

        if closes_selection:
            self._flush()
            self._selected_below = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
            return

        if self._skip_below is not None:
            return

        if self._in_pre:
            self._pre_lines.append(data)
            return

        if self.selectors and self._selected_below is None:
            return

        self._inline.append(data)

    def finish(self) -> list[Block]:
        self.close()
        self._flush()

        return self.blocks

    def _enter(self, tag: str, attributes: dict[str, str | None]) -> None:
        if self._enter_block_boundary(tag):
            return

        if tag == 'blockquote':
            self._flush()
            self._quote_depth += 1

        elif tag in ('ul', 'ol'):
            self._list_stack.append(tag)

        elif tag == 'a':
            href = (attributes.get('href') or '').strip()
            self._link = (href, len(self._inline)) if href else None

        elif tag == 'img':
            self._inline.append(_image_markdown(attributes, self._absolute))

        elif tag in ('td', 'th'):
            if self._in_cell:
                self._flush()

            self._in_cell = True
            self._inline = []

        elif tag in _EMPHASIS_MARKERS and not self._in_pre:
            self._inline.append(_EMPHASIS_MARKERS[tag])

    def _enter_block_boundary(self, tag: str) -> bool:
        """Handle the tags that open or close a block; True when one was handled."""
        if tag == 'pre':
            self._flush()
            self._in_pre = True
            self._pre_lines = []

        elif tag in _HEADING_TAGS:
            self._flush()
            self._heading_level = _HEADING_TAGS.index(tag) + 1

        elif tag == 'hr':
            self._flush()
            self.blocks.append(Block(kind='rule', text=''))

        elif tag == 'br':
            self._inline.append('\n')

        elif tag in ('li', 'tr'):
            self._flush()

        else:
            return False

        return True

    def _leave(self, tag: str) -> None:
        if tag == 'pre' and self._in_pre:
            self._in_pre = False
            code = '\n'.join(self._pre_lines).strip('\n')

            if code.strip():
                self.blocks.append(Block(kind='code', text=code))

            self._pre_lines = []

        elif tag == 'blockquote':
            self._flush()
            self._quote_depth = max(0, self._quote_depth - 1)

        elif tag in ('ul', 'ol'):
            self._flush()

            if self._list_stack:
                self._list_stack.pop()

        elif tag in _HEADING_TAGS or tag in ('li', 'p'):
            self._flush()
            self._heading_level = 0

        elif tag == 'a' and self._link is not None:
            href, start = self._link
            label = _collapse(''.join(self._inline[start:]))
            self._inline = self._inline[:start]
            self._inline.append(f'[{label}]({self._absolute(href)})')
            self.links.append((label, href))
            self._link = None

        elif tag in ('td', 'th'):
            self._row_cells.append(_collapse(''.join(self._inline)))
            self._inline = []
            self._in_cell = False

        elif tag == 'tr':
            self._flush()

        elif tag in _EMPHASIS_MARKERS and not self._in_pre:
            self._inline.append(_EMPHASIS_MARKERS[tag])

    def _unwind_to(self, tag: str) -> None:
        """Close back down to `tag`; an end tag for nothing open changes nothing."""
        if tag in _VOID_TAGS or tag not in self._open_tags:
            return

        while self._open_tags and self._open_tags[-1] != tag:
            self._open_tags.pop()

        if self._open_tags:
            self._open_tags.pop()

    def _absolute(self, href: str) -> str:
        return urljoin(self.base_url, href)

    def _flush(self) -> None:
        text = _collapse(''.join(self._inline))
        self._inline = []

        if self._in_cell:
            self._row_cells.append(text)
            self._in_cell = False

        if self._row_cells:
            cells, self._row_cells = self._row_cells, []

            if any(cells):
                self.blocks.append(
                    Block(kind='row', text=' | '.join(cell for cell in cells if cell), cells=cells)
                )

            return

        if not text:
            return

        if self._heading_level:
            self.blocks.append(Block(kind='heading', text=text, level=self._heading_level))

        elif self._list_stack:
            list_tag = self._list_stack[-1]
            self.blocks.append(
                Block(
                    kind='ordered' if list_tag == 'ol' else 'bullet',
                    text=text,
                    depth=max(0, len(self._list_stack) - 1),
                )
            )

        elif self._quote_depth:
            self.blocks.append(Block(kind='quote', text=text))

        else:
            self.blocks.append(Block(kind='paragraph', text=text))
