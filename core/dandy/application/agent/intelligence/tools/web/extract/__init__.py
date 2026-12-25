"""The repo's shared HTML reader: parse a document, scrub its chrome, render it.

One reason to change per module:

- `scrub` — which subtrees count as page chrome or markup payload, and the
  `tag` / `.class` / `#id` selection vocabulary.
- `parser` — the html.parser walk that collects content blocks carrying
  inline markdown.
- `render` — turning blocks into markdown or markup-free text.
- `blocks` — the value objects the pipeline hands around.

The package path `dandy.application.agent.intelligence.tools.web.extract` is
the import surface `fetch.py`, the browser fallback, and the tests use; the
module was promoted to this package when the parser, the chrome-scrub policy,
and the renderer became three reasons to change in one 652-line file.
"""

from dandy.application.agent.intelligence.tools.web.extract.blocks import (
    Block,
    PageContent,
    plain_text_from_raw_body,
)
from dandy.application.agent.intelligence.tools.web.extract.constants import (
    TEXT_CONTENT_TYPES,
    USER_AGENT,
)
from dandy.application.agent.intelligence.tools.web.extract.parser import _ContentParser
from dandy.application.agent.intelligence.tools.web.extract.render import (
    render_markdown,
    render_plain_text,
)
from dandy.application.agent.intelligence.tools.web.extract.scrub import parse_selectors

__all__ = [
    'TEXT_CONTENT_TYPES',
    'USER_AGENT',
    'Block',
    'PageContent',
    'extract_page_content',
    'plain_text_from_raw_body',
    'render_markdown',
    'render_plain_text',
]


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
        title=' '.join(parser.title.split()),
        markdown=render_markdown(blocks),
        text=render_plain_text(blocks),
        links=parser.links,
    )
