"""The URL-safety policy the web transport refuses to fetch against.

Kept apart from the transport so the SSRF surface (scheme acceptance, private
and non-public host blocking, DNS-pin checks on every redirect hop) can be
reviewed as one policy. `normalize_url` is the entry point: it returns a
fetchable http(s) URL or raises `ValueError`, and `_validate_host` is the
refusal applied to every hop.
"""

import ipaddress
import re
import socket
from urllib.parse import urlparse

# A scheme cannot contain a colon, so a dotted prefix before the colon is a
# host with a port (`example.com:8080`), not a scheme.
_DECLARED_SCHEME = re.compile(r'^([A-Za-z][A-Za-z0-9+-]*):')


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
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_blocked_ip(ip.ipv4_mapped)
        if ip.sixtofour is not None and _is_blocked_ip(ip.sixtofour):
            return True
        if ip.teredo is not None:
            server_ip, client_ip = ip.teredo
            if _is_blocked_ip(server_ip) or _is_blocked_ip(client_ip):
                return True

    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_cloud_metadata_or_non_loopback_private(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_cloud_metadata_or_non_loopback_private(ip.ipv4_mapped)
        if ip.sixtofour is not None and _is_cloud_metadata_or_non_loopback_private(ip.sixtofour):
            return True
        if ip.teredo is not None:
            server_ip, client_ip = ip.teredo
            if _is_cloud_metadata_or_non_loopback_private(
                server_ip
            ) or _is_cloud_metadata_or_non_loopback_private(client_ip):
                return True

    if ip.is_loopback:
        return False

    return _is_blocked_ip(ip)


def validate_browser_host(url: str, *, allow_loopback: bool = True) -> None:
    """Reject cloud metadata, link-local, and private LAN hosts for live browser navigation."""
    if not allow_loopback:
        validate_host(url, allow_private_hosts=False)
        return

    parsed = urlparse(url)
    hostname = (parsed.hostname or '').strip()
    if not hostname:
        error_message = f'"{url}" is missing a host name'
        raise ValueError(error_message)

    lowered = hostname.lower().rstrip('.')
    if lowered == 'localhost' or lowered.endswith('.localhost'):
        return

    try:
        literal_ip = ipaddress.ip_address(hostname.split('%')[0])
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_cloud_metadata_or_non_loopback_private(literal_ip):
            error_message = (
                f'Refusing to navigate browser to private or metadata IP address "{hostname}"'
            )
            raise ValueError(error_message)
        return

    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        return

    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        raw_ip = str(sockaddr[0]).split('%')[0]
        try:
            resolved_ip = ipaddress.ip_address(raw_ip)
        except ValueError:
            continue

        if _is_cloud_metadata_or_non_loopback_private(resolved_ip):
            error_message = (
                f'Refusing to navigate browser to "{hostname}" resolving to '
                f'private or metadata IP "{raw_ip}"'
            )
            raise ValueError(error_message)


def validate_host(url: str, *, allow_private_hosts: bool = False) -> None:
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
