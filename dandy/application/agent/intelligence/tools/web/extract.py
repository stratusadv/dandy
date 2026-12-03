import re
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin

# Content types a fetch may turn into page text; anything else is reported to
# the model as a type the extractor cannot read.
TEXT_CONTENT_TYPES = ('text/', 'application/json', 'application/xml', 'application/xhtml')

USER_AGENT = 'Mozilla/5.0 (compatible; DandyBot/1.0)'

# Tags whose whole subtree is markup payload or embedded media, never prose.
# `head` is not skipped because its `title` names the page.
_PAYLOAD_TAGS = frozenset({'iframe', 'noscript', 'script', 'style', 'svg', 'template'})

# Tags whose whole subtree is page chrome rather than the content the reader
# came for: scrubbing them is what keeps navigation, cookie banners and
# copyright footers out of the extraction.
_CHROME_TAGS = frozenset({'aside', 'button', 'footer', 'form', 'header', 'input', 'nav'})

_NEVER_RENDERED_TAGS = _PAYLOAD_TAGS | _CHROME_TAGS

# Landmarks that name themselves through ARIA rather than a semantic tag.
_CHROME_ROLES = frozenset({'banner', 'complementary', 'contentinfo', 'navigation', 'search'})

# Class or id words that name page chrome. Deliberately narrow: `nav`, `menu`,
# `sidebar` and friends are almost never the content a reader asked for, while
# an ambiguous word like `header` is left to the tag and role rules so a
# section named "header" keeps its text.
_CHROME_NAME_WORDS = frozenset(
    {
        'advert',
        'advertisement',
        'ads',
        'banner',
        'breadcrumb',
        'breadcrumbs',
        'cookie',
        'cookies',
        'footer',
        'masthead',
        'menu',
        'menubar',
        'nav',
        'navigation',
        'navbar',
        'newsletter',
        'pagination',
        'related',
        'share',
        'sharing',
        'sidebar',
        'social',
        'subscribe',
        'toc',
    }
)

_NAME_WORD_SPLIT = re.compile(r'[^a-z0-9]+')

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

# Inline tags that map to markdown emphasis, rendered on the same line.
_EMPHASIS_MARKERS = {'b': '**', 'code': '`', 'em': '*', 'i': '*', 'strong': '**'}


class Selector:
    """A `tag`, `.class`, or `#id` matcher — deliberately not a CSS grammar."""

    def __init__(self, text: str) -> None:
        text = text.strip()
        self.tag = text.lower()
        self.css_class = ''
        self.identifier = ''

        if text.startswith('#'):
            self.tag, self.identifier = '', text[1:]
        elif text.startswith('.'):
            self.tag, self.css_class = '', text[1:]

    def matches(self, tag: str, attributes: dict[str, str | None]) -> bool:
        if self.tag and tag != self.tag:
            return False

        if self.identifier:
            return (attributes.get('id') or '') == self.identifier

        if self.css_class:
            return self.css_class in (attributes.get('class') or '').split()

        return True


def parse_selectors(expression: str) -> list[Selector]:
    """Parse a comma-separated `tag`, `.class`, `#id` filter into matchers."""
    return [Selector(part) for part in expression.split(',') if part.strip()]


@dataclass
class Block:
    """One extracted block of content, tagged for rendering."""

    kind: str
    text: str
    depth: int = 0
    level: int = 0
    cells: tuple[str, ...] = ()


@dataclass(frozen=True)
class PageContent:
    """The extraction of one HTML document, ready for either output mode."""

    url: str
    status_code: int
    title: str
    markdown: str
    text: str
    links: list[tuple[str, str]]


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
        self.base_url = base_url
        self.selectors = selectors or []
        self.title = ''
        self.links: list[tuple[str, str]] = []
        self.blocks: list[Block] = []

        self._open_tags: list[str] = []
        self._skip_below: int | None = None
        self._selected_below: int | None = None
        self._in_title = False
        self._in_pre = False
        self._pre_lines: list[str] = []
        self._heading_level = 0
        self._list_stack: list[str] = []
        self._quote_depth = 0
        self._row_cells: list[str] = []
        self._in_cell = False
        self._inline: list[str] = []
        self._link: tuple[str, int] | None = None

    # -- parser callbacks --------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)

        if tag not in _VOID_TAGS:
            self._open_tags.append(tag)

        if tag == 'title':
            self._in_title = True

        if self._skip_below is not None:
            return

        if tag in _PAYLOAD_TAGS:
            self._skip_below = len(self._open_tags) - 1
            return

        # A void element never sends an end tag, so skipping "below" it would
        # never end; an `<input>` is chrome by itself and needs no subtree skip.
        chrome = tag not in _VOID_TAGS and _is_chrome(tag, attributes)

        if self._selected_below is None and self.selectors:
            if _matches_any(self.selectors, tag, attributes):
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

    # -- tag handling ------------------------------------------------------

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


def _matches_any(selectors: list[Selector], tag: str, attributes: dict) -> bool:
    return any(selector.matches(tag, attributes) for selector in selectors)


def _is_chrome(tag: str, attributes: dict[str, str | None]) -> bool:
    """Say whether an element is page chrome by its tag, ARIA role, or name.

    A site's navigation, related-links strip, table of contents, cookie
    warning, and footer usually live in a `role` or a `nav`/`menu`/`sidebar`
    class rather than a semantic element, so the tag rule alone leaves them
    behind on real documentation sites.
    """
    if tag in _CHROME_TAGS:
        return True

    if (attributes.get('role') or '').lower().strip() in _CHROME_ROLES:
        return True

    names = f'{attributes.get("class") or ""} {attributes.get("id") or ""}'.lower()

    return any(word in _CHROME_NAME_WORDS for word in _NAME_WORD_SPLIT.split(names) if word)


def _collapse(text: str) -> str:
    return ' '.join(text.split())


def _squeeze(text: str) -> str:
    """Trim leading and trailing blank lines; no run of blanks ever exceeds two.

    Blank lines inside a fenced code block are content, so the collapse only
    applies outside fences.
    """
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    kept: list[str] = []
    blanks = 0
    in_fence = False

    for line in lines:
        if line.lstrip().startswith('```'):
            in_fence = not in_fence

        if not line:
            blanks += 1

            if blanks > 1 and not in_fence:
                continue

        else:
            blanks = 0

        kept.append(line)

    while kept and not kept[0]:
        kept.pop(0)

    while kept and not kept[-1]:
        kept.pop()

    return '\n'.join(kept)


def _list_marker_index(block: Block, previous: Block | None, running: int) -> int:
    """The list marker number: continuing a run counts on, a new run restarts."""
    continues_run = (
        previous is not None and previous.kind == block.kind and previous.depth == block.depth
    )

    return running + 1 if continues_run else 1


def render_markdown(blocks: list[Block]) -> str:
    """Render extracted blocks as markdown."""
    lines: list[str] = []
    counters: list[int] = []

    for index, block in enumerate(blocks):
        is_list_item = block.kind in ('bullet', 'ordered')
        is_table = block.kind == 'row'
        previous = blocks[index - 1] if index else None
        previous_is_list = previous is not None and previous.kind in ('bullet', 'ordered')
        continues_group = (is_list_item and previous_is_list) or (
            is_table and previous is not None and previous.kind == 'row'
        )

        if lines and not continues_group:
            lines.append('')

        if is_table:
            counters = []
            lines.extend(_render_table_row(block, previous))
            continue

        if is_list_item:
            while len(counters) <= block.depth:
                counters.append(0)

            del counters[block.depth + 1 :]

            counters[block.depth] = _list_marker_index(block, previous, counters[block.depth])
            marker = f'{counters[block.depth]}. ' if block.kind == 'ordered' else '- '
            lines.append(f'{"  " * block.depth}{marker}{block.text}')
            continue

        counters = []

        if block.kind == 'rule':
            lines.append('---')
        elif block.kind == 'code':
            lines.extend(['```', block.text, '```'])
        elif block.kind == 'heading':
            lines.append(f'{"#" * block.level} {block.text}')
        elif block.kind == 'quote':
            lines.append(f'> {block.text}')
        else:
            lines.append(block.text)

    return _squeeze('\n'.join(lines))


def _render_table_row(block: Block, previous: Block | None) -> list[str]:
    """Render one table row, emitting the header separator after the first one."""
    cells = [cell or ' ' for cell in block.cells]
    row = '| ' + ' | '.join(cells) + ' |'

    if previous is None or previous.kind != 'row':
        return [row, '|' + '---|' * len(cells)]

    return [row]


def render_plain_text(blocks: list[Block]) -> str:
    """Render extracted blocks as markup-free text with its structure kept."""
    lines: list[str] = []
    counters: list[int] = []

    for index, block in enumerate(blocks):
        is_list_item = block.kind in ('bullet', 'ordered')
        previous = blocks[index - 1] if index else None
        previous_is_list = previous is not None and previous.kind in ('bullet', 'ordered')

        if lines and not (is_list_item and previous_is_list):
            lines.append('')

        if block.kind == 'row':
            counters = []
            lines.append(' | '.join(cell for cell in block.cells if cell))
            continue

        text = _strip_inline_markup(block.text)

        if block.kind == 'rule':
            counters = []

            if lines:
                lines.pop()

        elif block.kind == 'code':
            counters = []
            lines.extend(block.text.split('\n'))

        elif block.kind == 'heading':
            counters = []
            lines.append(text)

        elif block.kind == 'quote':
            counters = []
            lines.append(f'"{text}"')

        elif is_list_item:
            while len(counters) <= block.depth:
                counters.append(0)

            del counters[block.depth + 1 :]

            counters[block.depth] = _list_marker_index(block, previous, counters[block.depth])
            marker = f'{counters[block.depth]}. ' if block.kind == 'ordered' else '- '
            lines.append(f'{"  " * block.depth}{marker}{text}')

        else:
            counters = []
            lines.append(text)

    return _squeeze('\n'.join(lines))


def _strip_inline_markup(text: str) -> str:
    text = re.sub(r'!\[([^]]*)]\(([^)]*)\)', r'\1 (\2)', text)
    text = re.sub(r'\[([^]]*)]\(([^)]*)\)', r'\1 (\2)', text)
    text = re.sub(r'`([^`]*)`', r'\1', text)
    text = re.sub(r'\*\*([^*]*)\*\*', r'\1', text)

    return re.sub(r'\*([^*]*)\*', r'\1', text)


def extract_page_content(
    html: str, url: str, status_code: int = 200, select: str = ''
) -> PageContent:
    """Parse HTML into readable markdown plus its markup-free text twin.

    Page chrome (`nav`, `header`, `footer`, `aside`, forms, buttons) and markup
    payloads (`script`, `style`, `template`, `svg`, `iframe`) are scrubbed out
    with their whole subtree, so what remains is the document's content. When
    `select` names elements (a comma-separated list of `tag`, `.class`, `#id`
    matchers) only those subtrees are read.
    """
    parser = _ContentParser(base_url=url, selectors=parse_selectors(select))
    parser.feed(html)
    blocks = parser.finish()

    return PageContent(
        url=url,
        status_code=status_code,
        title=_collapse(parser.title),
        markdown=render_markdown(blocks),
        text=render_plain_text(blocks),
        links=parser.links,
    )


def plain_text_from_raw_body(body: str) -> str:
    """Normalize a body that was never HTML (JSON, XML, plain text)."""
    collapsed = re.sub(r'\n{3,}', '\n\n', body.replace('\r\n', '\n'))

    return '\n'.join(line.rstrip() for line in collapsed.split('\n')).strip()
