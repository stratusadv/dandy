"""The browser tool's no-browser fallback, built on the shared web extractor.

The extraction itself lives in
`dandy.application.agent.intelligence.tools.web.extract` so the repo has one
HTML reader; this module keeps the shapes the browser tool reads.
"""

from dataclasses import dataclass
from urllib.parse import urljoin

from dandy.application.agent.intelligence.tools.web.extract import (
    TEXT_CONTENT_TYPES,
    PageContent,
    extract_page_content,
)
from dandy.application.agent.intelligence.tools.web.fetch import (
    FetchedContent,
    content_to_page,
    fetch_url,
)

# The longest extraction the fallback returns before truncating.
_FALLBACK_CHARACTER_LIMIT = 6000

__all__ = ['TEXT_CONTENT_TYPES', 'FetchedPage', 'extract_page_text', 'fetch_page', 'render_page']


@dataclass(frozen=True)
class FetchedPage:
    url: str
    status_code: int
    title: str
    text: str
    links: list[tuple[str, str]]


def extract_page_text(html: str, url: str, status_code: int = 200) -> FetchedPage:
    """Parse HTML into readable page content, chrome and payloads scrubbed."""
    content = extract_page_content(html, url, status_code)

    return FetchedPage(
        url=content.url,
        status_code=content.status_code,
        title=content.title,
        text=content.markdown,
        links=content.links,
    )


def render_page(page: FetchedPage, include_links: bool = True, link_limit: int = 40) -> str:
    """Render a fetched page as the tool text the model reads."""
    lines = [f'URL: {page.url}', f'HTTP status: {page.status_code}']

    if page.title:
        lines.append(f'Title: {page.title}')

    lines.extend(['', '--- page text ---', page.text[:_FALLBACK_CHARACTER_LIMIT]])

    if include_links and page.links:
        lines.extend(['', '--- links (text -> url) ---'])

        for label, href in page.links[:link_limit]:
            lines.append(f'- {label or "(no text)"} -> {urljoin(page.url, href)}')

        if len(page.links) > link_limit:
            lines.append(f'- ... and {len(page.links) - link_limit} more links')

    return '\n'.join(lines)


def fetch_page(url: str, timeout_seconds: float = 20) -> FetchedPage:
    """Fetch a URL and extract its text. Raises requests.RequestException on failure."""
    content: FetchedContent = fetch_url(url, timeout_seconds=timeout_seconds)
    page: PageContent = content_to_page(content)

    return FetchedPage(
        url=page.url,
        status_code=page.status_code,
        title=page.title,
        text=page.markdown,
        links=page.links,
    )
