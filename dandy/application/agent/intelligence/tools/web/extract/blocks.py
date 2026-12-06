"""The value objects the extraction pipeline hands around."""

import re
from dataclasses import dataclass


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


def plain_text_from_raw_body(body: str) -> str:
    """Normalize a body that was never HTML (JSON, XML, plain text)."""
    collapsed = re.sub(r'\n{3,}', '\n\n', body.replace('\r\n', '\n'))

    return '\n'.join(line.rstrip() for line in collapsed.split('\n')).strip()
