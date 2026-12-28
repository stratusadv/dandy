from typing import Any, Literal
from urllib.parse import urlparse

from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.intelligence.tools.web.fetch import content_to_page, fetch_url
from dandy.domain.tool.tool import BaseTool
from dandy.shared.utils import truncate_output

FetchFormat = Literal['markdown', 'text']


class WebFetchTool(BaseTool):
    name = 'web_fetch'
    description = (
        'Fetch a web page or other web resource over plain HTTP and return the document '
        'itself with its page chrome scrubbed out — navigation, headers, footers, sidebars, '
        'forms, scripts and styles are removed. Default output is markdown '
        'with headings, lists, quotes, code blocks and inline links preserved; set output_format '
        'to "text" for the same content with no markup. Pass select (a comma-separated list of '
        'tag, .class or #id names such as "article, .post-body, #docs") to read only those '
        'elements. JSON, XML and plain-text bodies arrive verbatim. JavaScript never runs, so a '
        'JavaScript-rendered page needs the browser tool instead.'
    )

    action_label = 'Fetching'

    def action_output(self, **kwargs: Any) -> str:
        return _target_description(str(kwargs.get('url', '')))

    @tool_error('fetching a web page')
    def handle(
        self,
        url: str,
        output_format: FetchFormat = 'markdown',
        select: str = '',
        timeout_seconds: int = 0,
    ) -> str:
        effective_timeout = max(1, min(int(timeout_seconds or 30), 60))
        content = fetch_url(url, timeout_seconds=effective_timeout)
        page = content_to_page(content, select=select)

        if select and not (page.markdown or page.text).strip():
            return (
                f'{url} was fetched but no element matched select="{select}". '
                'Retry without select to see the whole page, or check the element names.'
            )

        body = page.markdown if output_format == 'markdown' else page.text
        body = body.strip() or '(no readable content)'

        return truncate_output(_render(page.url, page.status_code, page.title, output_format, body))


def _render(url: str, status_code: int, title: str, output_format: str, body: str) -> str:
    lines = [f'URL: {url}', f'HTTP status: {status_code}', f'Format: {output_format}']

    if title:
        lines.append(f'Title: {title}')

    lines.extend(['', body])

    return '\n'.join(lines)


def _target_description(url: str) -> str:
    """The story detail for a fetch: host plus a trimmed path, never the whole URL."""
    parsed = urlparse(url if '://' in url else f'https://{url}')

    if not parsed.netloc:
        return url

    path = '/'.join(parsed.path.strip('/').split('/'))[:40]

    if not path:
        return parsed.netloc

    return f'{parsed.netloc}/{path}'
