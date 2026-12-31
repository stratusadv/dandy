from __future__ import annotations

import atexit
import contextlib
import socket
import threading
import time
import weakref
from http.cookiejar import DefaultCookiePolicy
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary, WeakSet

if TYPE_CHECKING:
    from collections.abc import Iterator

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

TCP_KEEPALIVE_IDLE_SECONDS = 30
TCP_KEEPALIVE_INTERVAL_SECONDS = 10
TCP_KEEPALIVE_COUNT = 3


def build_keepalive_socket_options() -> list[tuple[int, int, int]]:
    """Build cross-platform socket options enabling TCP keepalive alongside urllib3 defaults."""
    options: list[tuple[int, int, int]] = list(HTTPConnection.default_socket_options)
    keepalive_opt = (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    if keepalive_opt not in options:
        options.append(keepalive_opt)

    tcp_keepidle = getattr(socket, 'TCP_KEEPIDLE', None)
    if isinstance(tcp_keepidle, int):
        options.append((socket.IPPROTO_TCP, tcp_keepidle, TCP_KEEPALIVE_IDLE_SECONDS))
    else:
        tcp_keepalive = getattr(socket, 'TCP_KEEPALIVE', None)
        if isinstance(tcp_keepalive, int):
            options.append((socket.IPPROTO_TCP, tcp_keepalive, TCP_KEEPALIVE_IDLE_SECONDS))

    tcp_keepintvl = getattr(socket, 'TCP_KEEPINTVL', None)
    if isinstance(tcp_keepintvl, int):
        options.append((socket.IPPROTO_TCP, tcp_keepintvl, TCP_KEEPALIVE_INTERVAL_SECONDS))

    tcp_keepcnt = getattr(socket, 'TCP_KEEPCNT', None)
    if isinstance(tcp_keepcnt, int):
        options.append((socket.IPPROTO_TCP, tcp_keepcnt, TCP_KEEPALIVE_COUNT))

    return options


class _ThreadSessionHolder:
    __slots__ = ('__weakref__', 'generation', 'session')

    def __init__(self, session: requests.Session, generation: int) -> None:
        self.session: requests.Session = session
        self.generation: int = generation


_thread_local = threading.local()
_sessions_lock = threading.Lock()
_active_sessions: WeakSet[requests.Session] = WeakSet()
_active_connections: WeakKeyDictionary[object, float] = WeakKeyDictionary()
_active_responses: WeakKeyDictionary[object, float] = WeakKeyDictionary()
_session_state = {'generation': 0, 'wake_generation': 0}


@contextlib.contextmanager
def track_active_response(response: requests.Response) -> Iterator[requests.Response]:
    """Register an open ``requests.Response`` so OS wake can unblock mid-stream reads."""
    with _sessions_lock:
        _active_responses[response] = time.time()
    try:
        yield response
    finally:
        with _sessions_lock:
            _active_responses.pop(response, None)


def _register_connection(connection: object) -> None:
    with _sessions_lock:
        _active_connections[connection] = time.time()


def _unregister_connection(connection: object) -> None:
    with _sessions_lock:
        _active_connections.pop(connection, None)


class _TrackedHTTPConnection(HTTPConnection):
    def connect(self) -> None:
        super().connect()
        _register_connection(self)

    def close(self) -> None:
        _unregister_connection(self)
        super().close()


class _TrackedHTTPSConnection(HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        _register_connection(self)

    def close(self) -> None:
        _unregister_connection(self)
        super().close()


class _TrackedHTTPConnectionPool(HTTPConnectionPool):
    ConnectionCls = _TrackedHTTPConnection


class _TrackedHTTPSConnectionPool(HTTPSConnectionPool):
    ConnectionCls = _TrackedHTTPSConnection


class _KeepAliveHTTPAdapter(HTTPAdapter):
    """HTTPAdapter with OS TCP keepalive and tracked live connections for wake recovery."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._socket_options = build_keepalive_socket_options()
        super().__init__(*args, **kwargs)

    def init_poolmanager(
        self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any
    ) -> None:
        pool_kwargs.setdefault('socket_options', self._socket_options)
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            **self.poolmanager.pool_classes_by_scheme,
            'http': _TrackedHTTPConnectionPool,
            'https': _TrackedHTTPSConnectionPool,
        }


def current_wake_generation() -> int:
    with _sessions_lock:
        return _session_state['wake_generation']


def _interrupt_connection(connection: object) -> bool:
    sock = getattr(connection, 'sock', None)
    interrupted = False
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
            interrupted = True
    close_fn = getattr(connection, 'close', None)
    if callable(close_fn):
        with contextlib.suppress(OSError):
            close_fn()
            interrupted = True
    return interrupted


def _extract_response_socket(response: object) -> socket.socket | None:
    raw = getattr(response, 'raw', None)
    if raw is None:
        return None
    fp = getattr(raw, '_fp', None)
    inner_fp = getattr(fp, 'fp', None)
    raw_io = getattr(inner_fp, 'raw', None)
    sock = getattr(raw_io, '_sock', None)
    if isinstance(sock, socket.socket):
        return sock
    conn = getattr(raw, '_connection', None)
    conn_sock = getattr(conn, 'sock', None)
    if isinstance(conn_sock, socket.socket):
        return conn_sock
    return None


def _interrupt_response(response: object) -> bool:
    interrupted = False
    sock = _extract_response_socket(response)
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)
            interrupted = True
    close_fn = getattr(response, 'close', None)
    if callable(close_fn):
        with contextlib.suppress(OSError):
            close_fn()
            interrupted = True
    return interrupted


def notify_system_wake(*, sleep_started_before: float | None = None) -> int:
    """Reset pooled HTTP sessions and unblock any stale in-flight sockets after OS sleep/wake.

    Returns the number of active pre-wake connections/responses that were interrupted
    so their blocked worker threads wake immediately and retry cleanly.
    """
    cutoff = time.time() if sleep_started_before is None else sleep_started_before
    with _sessions_lock:
        _session_state['wake_generation'] += 1
        _session_state['generation'] += 1
        sessions = list(_active_sessions)
        _active_sessions.clear()
        stale_connections = [
            conn for conn, started_at in list(_active_connections.items()) if started_at <= cutoff
        ]
        for conn in stale_connections:
            _active_connections.pop(conn, None)
        stale_responses = [
            resp for resp, started_at in list(_active_responses.items()) if started_at <= cutoff
        ]
        for resp in stale_responses:
            _active_responses.pop(resp, None)

    interrupted = 0
    for resp in stale_responses:
        if _interrupt_response(resp):
            interrupted += 1
    for conn in stale_connections:
        if _interrupt_connection(conn):
            interrupted += 1

    for session in sessions:
        with contextlib.suppress(OSError):
            session.close()

    return interrupted


def _get_http_session() -> requests.Session:
    holder: _ThreadSessionHolder | None = getattr(_thread_local, 'holder', None)
    if holder is not None and holder.generation == _session_state['generation']:
        return holder.session

    session = requests.Session()
    # Security boundary: prevent requests from silently inheriting untrusted
    # HTTP_PROXY/REQUESTS_CA_BUNDLE env vars or attaching ~/.netrc credentials.
    session.trust_env = False
    # upstream-documented: a requests.Session persists Set-Cookie across every
    # request it makes, which would leak one request's session identity into
    # unrelated later requests over the shared pool; the empty policy keeps the
    # TCP/TLS pool without the cookie jar.
    session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    adapter = _KeepAliveHTTPAdapter()
    session.mount('http://', adapter)
    session.mount('https://', adapter)
    with _sessions_lock:
        generation = _session_state['generation']
        _active_sessions.add(session)

    new_holder = _ThreadSessionHolder(session, generation)
    finalizer = weakref.finalize(new_holder, session.close)
    finalizer.atexit = False
    _thread_local.holder = new_holder
    return session


def _close_all_http_sessions() -> None:
    with _sessions_lock:
        _session_state['generation'] += 1
        sessions = list(_active_sessions)
        _active_sessions.clear()

    for session in sessions:
        session.close()


atexit.register(_close_all_http_sessions)
