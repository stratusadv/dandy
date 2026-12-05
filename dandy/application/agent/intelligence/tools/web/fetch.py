import ipaddress
import re
import socket
import time
import zlib
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests

from dandy.application.agent.intelligence.tools.web.extract import (
    USER_AGENT,
    PageContent,
    extract_page_content,
    plain_text_from_raw_body,
)
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import WEB_FETCH_MAX_BYTES
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

_HTML_CONTENT_TYPES = ('text/html', 'application/xhtml')
_STREAM_CHUNK_BYTES = 65536
_CHARSET_PATTERN = re.compile(r'charset\s*=\s*([^\s;]+)', re.IGNORECASE)
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 10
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
        error_message = 'no URL was given'
        raise ValueError(error_message)

    if '://' not in candidate:
        declared = _DECLARED_SCHEME.match(candidate)

        if declared and declared.group(1).lower() not in ('http', 'https'):
            error_message = f'{declared.group(1)}: URLs cannot be fetched, only http and https'
            raise ValueError(error_message)

        candidate = f'https://{candidate}'

    parsed = urlparse(candidate)

    if parsed.scheme not in ('http', 'https'):
        error_message = f'{parsed.scheme}:// URLs cannot be fetched, only http and https'
        raise ValueError(error_message)

    if not parsed.netloc:
        error_message = f'"{url}" is missing a host name'
        raise ValueError(error_message)

    return candidate


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _validate_url_host(url: str, *, allow_private_hosts: bool = False) -> None:
    """Reject URLs targeting loopback, private, link-local, or non-public IPs."""
    if allow_private_hosts:
        return

    parsed = urlparse(url)
    hostname = (parsed.hostname or '').strip()

    if not hostname:
        error_message = f'"{url}" is missing a host name'
        raise ValueError(error_message)

    lowered = hostname.lower().rstrip('.')
    if lowered == 'localhost' or lowered.endswith('.localhost'):
        error_message = f'Refusing to fetch private or local host "{hostname}"'
        raise ValueError(error_message)

    try:
        literal_ip = ipaddress.ip_address(hostname.split('%')[0])
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_blocked_ip(literal_ip):
            error_message = f'Refusing to fetch private or non-public IP address "{hostname}"'
            raise ValueError(error_message)
        return

    port = parsed.port or (443 if parsed.scheme == 'https' else 80)

    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        # DNS resolution failure will be surfaced by the HTTP client as a
        # RequestException; there is no resolved IP to connect to here.
        return

    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        raw_ip = str(sockaddr[0]).split('%')[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue

        if _is_blocked_ip(resolved_ip):
            error_message = (
                f'Refusing to fetch "{hostname}" resolving to private or non-public IP "{raw_ip}"'
            )
            raise ValueError(error_message)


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
    if stop_signal.is_set():
        raise RunStoppedError(RUN_STOPPED_MESSAGE)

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
    tried_raw_deflate = False

    for compressed_chunk in raw.stream(_STREAM_CHUNK_BYTES, decode_content=False):
        _check_stream_limits(str(response.url), deadline)

        if not compressed_chunk:
            continue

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
        if stop_signal.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

        _validate_url_host(current_url, allow_private_hosts=allow_private_hosts)

        remaining_timeout = deadline - time.monotonic()
        if remaining_timeout <= 0:
            error_message = f'Timed out fetching {current_url}'
            raise requests.Timeout(error_message)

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
