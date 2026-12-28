import re
import time
import zlib
from dataclasses import dataclass
from urllib.parse import urljoin

import requests

from dandy.application.agent.intelligence.tools.web.extract import (
    USER_AGENT,
    PageContent,
    extract_page_content,
    plain_text_from_raw_body,
)
from dandy.application.agent.intelligence.tools.web.url_policy import normalize_url, validate_host
from dandy.shared.cancellation import check_cancelled
from dandy.shared.constants import WEB_FETCH_MAX_BYTES

__all__ = ['FetchedContent', 'content_to_page', 'fetch_url', 'normalize_url']

_HTML_CONTENT_TYPES = ('text/html', 'application/xhtml')
_STREAM_CHUNK_BYTES = 65536
_MAX_COMPRESSED_BYTES = WEB_FETCH_MAX_BYTES * 4
_CHARSET_PATTERN = re.compile(r'charset\s*=\s*([^\s;]+)', re.IGNORECASE)
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 10
_DEFAULT_REQUESTS_GET = requests.get
_READABLE_APPLICATION_TYPES = frozenset(
    {
        'application/json',
        'application/xml',
        'application/javascript',
        'application/ecmascript',
        'application/xhtml',
        'application/xhtml+xml',
    }
)


@dataclass(frozen=True)
class FetchedContent:
    """One fetched resource: the raw body, its type, and how it should read."""

    url: str
    status_code: int
    content_type: str
    body: str
    is_html: bool


def _looks_like_html(content_type: str, body: str) -> bool:
    if any(kind in content_type for kind in _HTML_CONTENT_TYPES):
        return True

    if content_type and not _is_readable(content_type):
        return False

    return not content_type and body[:2000].lstrip().lower().startswith(
        ('<!doctype html', '<html', '<head', '<body')
    )


def _is_readable(content_type: str) -> bool:
    if content_type.startswith('text/'):
        return True

    if content_type in _READABLE_APPLICATION_TYPES:
        return True

    return content_type.endswith(('+json', '+xml'))


def _decode_raw_bytes(raw_bytes: bytes, content_type_header: str) -> str:
    charset_match = _CHARSET_PATTERN.search(content_type_header)
    if charset_match:
        declared_encoding = charset_match.group(1).strip('"\'')
        try:
            return raw_bytes.decode(declared_encoding, errors='replace')
        except LookupError:
            pass

    try:
        return raw_bytes.decode('utf-8')
    except UnicodeDecodeError:
        pass

    try:
        from charset_normalizer import from_bytes  # noqa: PLC0415

        best_match = from_bytes(raw_bytes).best()
        if best_match is not None and best_match.encoding:
            return raw_bytes.decode(best_match.encoding, errors='replace')
    except (ImportError, LookupError):
        pass

    return raw_bytes.decode('utf-8', errors='replace')


def _check_stream_limits(url: str, deadline: float | None) -> None:
    check_cancelled()

    if deadline is not None and time.monotonic() > deadline:
        error_message = f'Timed out reading response from {url}'
        raise requests.Timeout(error_message)


def _read_bounded_compressed_body(
    response: requests.Response, encoding: str, deadline: float | None
) -> bytes:
    """Decompress gzip/deflate incrementally with a hard output byte cap."""
    raw = response.raw
    if raw is None or not hasattr(raw, 'stream'):
        return b''

    is_gzip = encoding in ('gzip', 'x-gzip')
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS if is_gzip else zlib.MAX_WBITS)
    chunks: list[bytes] = []
    remaining = WEB_FETCH_MAX_BYTES
    compressed_read = 0
    tried_raw_deflate = False

    for compressed_chunk in raw.stream(_STREAM_CHUNK_BYTES, decode_content=False):
        _check_stream_limits(str(response.url), deadline)

        if not compressed_chunk:
            continue

        compressed_read += len(compressed_chunk)
        if compressed_read > _MAX_COMPRESSED_BYTES:
            break

        try:
            piece = decompressor.decompress(compressed_chunk, remaining)
        except zlib.error:
            if not is_gzip and not tried_raw_deflate and not chunks:
                tried_raw_deflate = True
                decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
                piece = decompressor.decompress(compressed_chunk, remaining)
            else:
                raise

        if piece:
            chunks.append(piece)
            remaining -= len(piece)

        if remaining <= 0 or decompressor.unconsumed_tail:
            break

    if remaining > 0:
        tail = decompressor.flush(remaining)
        if tail:
            chunks.append(tail[:remaining])

    return b''.join(chunks)


def _read_bounded_body(response: requests.Response, deadline: float | None = None) -> str:
    if not isinstance(response, requests.Response):
        _check_stream_limits(str(getattr(response, 'url', '')), deadline)
        _apply_declared_or_detected_encoding(response)
        return response.text[:WEB_FETCH_MAX_BYTES]

    content_encoding = response.headers.get('content-encoding', '').lower().strip()
    if content_encoding in ('gzip', 'x-gzip', 'deflate') and response.raw is not None:
        raw_bytes = _read_bounded_compressed_body(response, content_encoding, deadline)
        return _decode_raw_bytes(raw_bytes, response.headers.get('content-type', ''))

    if content_encoding and content_encoding != 'identity':
        error_message = f'Unsupported content-encoding "{content_encoding}" from {response.url}'
        raise requests.RequestException(error_message)

    chunks: list[bytes] = []
    remaining = WEB_FETCH_MAX_BYTES

    for chunk in response.iter_content(chunk_size=_STREAM_CHUNK_BYTES):
        _check_stream_limits(str(response.url), deadline)

        if not chunk:
            continue

        if len(chunk) >= remaining:
            chunks.append(chunk[:remaining])
            break

        chunks.append(chunk)
        remaining -= len(chunk)

    return _decode_raw_bytes(b''.join(chunks), response.headers.get('content-type', ''))


def fetch_url(
    url: str, timeout_seconds: float = 30, *, allow_private_hosts: bool = False
) -> FetchedContent:
    """Fetch a URL and hand back its body with the type that decides how it reads.

    Redirects are followed manually (up to `_MAX_REDIRECTS`) with scheme and
    SSRF validation on every hop, and the final URL is the one reported. The
    body is capped at `WEB_FETCH_MAX_BYTES` so an enormous download or
    decompression bomb is never expanded into memory. Raises
    `requests.RequestException` (or `ValueError` for a non-web or private URL)
    and lets the tool turn that into a message the model can react to.
    """
    current_url = normalize_url(url)
    deadline = time.monotonic() + timeout_seconds
    headers = {
        'User-Agent': USER_AGENT,
        'Accept': 'text/plain, text/html;q=0.9, */*;q=0.5',
        'Accept-Encoding': 'gzip, deflate',
    }

    redirects = 0

    while True:
        check_cancelled()

        validate_host(current_url, allow_private_hosts=allow_private_hosts)

        remaining_timeout = deadline - time.monotonic()
        if remaining_timeout <= 0:
            error_message = f'Timed out fetching {current_url}'
            raise requests.Timeout(error_message)

        if requests.get is _DEFAULT_REQUESTS_GET:
            with requests.Session() as web_session:
                # Security boundary: ignore proxy env vars and ~/.netrc so
                # validate_host() cannot be bypassed via HTTP_PROXY or leak creds.
                web_session.trust_env = False
                response = web_session.get(
                    current_url,
                    timeout=remaining_timeout,
                    headers=headers,
                    allow_redirects=False,
                    stream=True,
                )
        else:
            response = requests.get(
                current_url,
                timeout=remaining_timeout,
                headers=headers,
                allow_redirects=False,
                stream=True,
            )

        location = response.headers.get('location')
        if response.status_code in _REDIRECT_STATUS_CODES and location:
            response.close()
            if redirects >= _MAX_REDIRECTS:
                error_message = f'Exceeded {_MAX_REDIRECTS} redirects fetching {url}'
                raise requests.TooManyRedirects(error_message)

            current_url = normalize_url(urljoin(current_url, location))
            redirects += 1
            continue

        try:
            content_type = response.headers.get('content-type', '').lower().split(';')[0].strip()

            if content_type and not _is_readable(content_type):
                error_message = (
                    f'{current_url} returned {content_type}, which cannot be read as text'
                )
                raise requests.RequestException(error_message)

            body = _read_bounded_body(response, deadline=deadline)

            return FetchedContent(
                url=str(response.url),
                status_code=response.status_code,
                content_type=content_type,
                body=body,
                is_html=_looks_like_html(content_type, body),
            )
        finally:
            response.close()


def _apply_declared_or_detected_encoding(response: requests.Response) -> None:
    """Decode with the charset the endpoint declared, or the detected one.

    A `text/html` response with no `charset` makes requests fall back to
    ISO-8859-1 per the original HTML spec, which silently mangles every non-ASCII
    character on a UTF-8 page — so the detected encoding is used instead.
    """
    declared = response.headers.get('content-type', '')

    if response.encoding is None or _CHARSET_PATTERN.search(declared) is None:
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
