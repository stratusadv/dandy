import re
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from dandy.application.agent.intelligence.tools.web.extract import (
    PageContent,
    USER_AGENT,
    extract_page_content,
    plain_text_from_raw_body,
)
from dandy.shared.constants import WEB_FETCH_MAX_BYTES

_HTML_CONTENT_TYPES = ('text/html', 'application/xhtml')

# A scheme cannot contain a colon, so a dotted prefix before the colon is a
# host with a port (`example.com:8080`), not a scheme.
_DECLARED_SCHEME = re.compile(r'^([A-Za-z][A-Za-z0-9+-]*):')


@dataclass(frozen=True)
class FetchedContent:
    """One fetched resource: the raw body, its type, and how it should read."""

    url: str
    status_code: int
    content_type: str
    body: str
    is_html: bool


def normalize_url(url: str) -> str:
    """Return a fetchable http(s) URL, defaulting a bare host to https.

    Raises `ValueError` for anything that is not a web URL, so the tool never
    hands a local path or an other-scheme target to the transport. A prefix
    without a dot before the colon declares a scheme (`javascript:` is refused,
    `C:` is refused), so a bare `host:port` is still read as a port.
    """
    candidate = url.strip()

    if not candidate:
        msg = 'no URL was given'
        raise ValueError(msg)

    if '://' not in candidate:
        declared = _DECLARED_SCHEME.match(candidate)

        if declared and declared.group(1).lower() not in ('http', 'https'):
            msg = f'{declared.group(1)}: URLs cannot be fetched, only http and https'
            raise ValueError(msg)

        candidate = f'https://{candidate}'

    parsed = urlparse(candidate)

    if parsed.scheme not in ('http', 'https'):
        msg = f'{parsed.scheme}:// URLs cannot be fetched, only http and https'
        raise ValueError(msg)

    if not parsed.netloc:
        msg = f'"{url}" is missing a host name'
        raise ValueError(msg)

    return candidate


def _looks_like_html(content_type: str, body: str) -> bool:
    if any(kind in content_type for kind in _HTML_CONTENT_TYPES):
        return True

    if content_type and not _is_readable(content_type):
        return False

    return not content_type and body[:2000].lstrip().lower().startswith(
        ('<!doctype html', '<html', '<head', '<body')
    )


def _is_readable(content_type: str) -> bool:
    return 'text/' in content_type or content_type.startswith(
        ('application/json', 'application/xml', 'application/javascript', 'application/xhtml')
    )


def fetch_url(url: str, timeout_seconds: float = 30) -> FetchedContent:
    """Fetch a URL and hand back its body with the type that decides how it reads.

    Redirects are followed and the final URL is the one reported. The body is
    capped at `WEB_FETCH_MAX_BYTES` so an enormous download is never parsed.
    Raises `requests.RequestException` (or `ValueError` for a non-web URL) and
    lets the tool turn that into a message the model can react to.
    """
    request_url = normalize_url(url)

    response = requests.get(
        request_url,
        timeout=timeout_seconds,
        headers={'User-Agent': USER_AGENT, 'Accept': 'text/plain, text/html;q=0.9, */*;q=0.5'},
        allow_redirects=True,
    )

    content_type = response.headers.get('content-type', '').lower().split(';')[0].strip()

    if content_type and not _is_readable(content_type):
        msg = f'{request_url} returned {content_type}, which cannot be read as text'
        raise requests.RequestException(msg)

    _apply_declared_or_detected_encoding(response)

    body = response.text[:WEB_FETCH_MAX_BYTES]

    return FetchedContent(
        url=str(response.url),
        status_code=response.status_code,
        content_type=content_type,
        body=body,
        is_html=_looks_like_html(content_type, body),
    )


def _apply_declared_or_detected_encoding(response: requests.Response) -> None:
    """Decode with the charset the endpoint declared, or the detected one.

    A `text/html` response with no `charset` makes requests fall back to
    ISO-8859-1 per the original HTML spec, which silently mangles every non-ASCII
    character on a UTF-8 page — so the detected encoding is used instead.
    """
    declared = response.headers.get('content-type', '')

    if response.encoding is None or 'charset=' not in declared.lower():
        response.encoding = response.apparent_encoding or 'utf-8'


def content_to_page(content: FetchedContent, select: str = '') -> PageContent:
    """Turn a fetched resource into extracted page content.

    HTML goes through the extractor (with the optional element filter); any
    other readable body (JSON, XML, plain text) arrives verbatim, because
    prettifying a JSON payload would only cost the model information.
    """
    if content.is_html:
        return extract_page_content(content.body, content.url, content.status_code, select=select)

    body = plain_text_from_raw_body(content.body)

    return PageContent(
        url=content.url,
        status_code=content.status_code,
        title='',
        markdown=body,
        text=body,
        links=[],
    )
