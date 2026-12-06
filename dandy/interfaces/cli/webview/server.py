"""The loopback HTTP server: transport, authentication, and routing."""

from __future__ import annotations

import json
import os
import secrets
import threading
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Self
from urllib.parse import parse_qs, urlparse

from dandy.interfaces.cli.webview.files import (
    guess_content_type,
    is_executable_media_type,
    is_sensitive_filename,
    resolve_dandy_file,
)
from dandy.interfaces.cli.webview.page import open_webview_url, render_webview_html
from dandy.interfaces.cli.webview.summary import is_session_path, read_session_summary
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

WEBVIEW_HOST = '127.0.0.1'
WEBVIEW_PORT_MIN = 47200
WEBVIEW_PORT_MAX = 48999
_PORT_BIND_ATTEMPTS = 12
_FILE_STREAM_CHUNK_BYTES = 65_536
_TOKEN_COOKIE_NAME = 'dandy_webview_token'  # noqa: S105
_TOKEN_HEADER_NAME = 'X-Dandy-Token'  # noqa: S105


class _SilentThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Dynamic seam: socketserver hands the raw connection object and address
        # tuple here; we only silence the traceback, never read either one.
        """Silence client-disconnect tracebacks so the REPL terminal stays clean."""


class WebviewServer:
    """Localhost read-only HTTP server for browsing a project's ``.dandy`` folder."""

    def __init__(self, project_base_path: Path, port: int | None = None) -> None:
        self.project_base_path: Path = Path(project_base_path).resolve()
        self.dandy_root: Path = Path(self.project_base_path, DANDY_LOCAL_DIRECTORY_NAME)
        self._requested_port: int = port
        self._token: str = secrets.token_urlsafe(24)
        self._bound_port: int | None = None
        self._httpd: _SilentThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._url: str | None = None
        self._summary_lock: threading.Lock = threading.Lock()
        # Dynamic seam: the cached summaries are parsed session JSON, any shape.
        self._summary_cache: dict[str, tuple[int, int, dict[str, Any] | None]] = {}
        self._html_bytes: bytes | None = None

    @property
    def token(self) -> str:
        """The per-session random authentication token required on all HTTP requests."""
        return self._token

    @property
    def url(self) -> str | None:
        """The running ``http://127.0.0.1:<port>/?token=<token>`` URL, or ``None`` when stopped."""
        return self._url

    def _get_html_bytes(self) -> bytes:
        html_bytes = self._html_bytes
        if html_bytes is None:
            html_bytes = render_webview_html(self.project_base_path).encode('utf-8')
            self._html_bytes = html_bytes
        return html_bytes

    def start(self) -> str:
        """Bind a loopback port, launch the background server thread, and return its URL."""
        if self._url is not None:
            return self._url

        httpd = self._bind_server(self._make_handler_class())
        bound_port = httpd.server_address[1]
        self._httpd = httpd
        self._bound_port = bound_port
        self._url = f'http://{WEBVIEW_HOST}:{bound_port}/?token={self._token}'

        thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={'poll_interval': 0.05},
            name='dandy-webview',
            daemon=True,
        )
        thread.start()
        self._thread = thread

        return self._url

    def stop(self) -> None:
        """Stop the background server and close its listening socket."""
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        self._bound_port = None
        self._url = None

        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()

        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

        self._html_bytes = None
        with self._summary_lock:
            self._summary_cache.clear()

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.stop()

    def build_index_payload(self) -> dict[str, Any]:
        """Build the JSON index of files currently inside ``.dandy``.

        Dynamic seam: the payload is free-form JSON consumed by the browser page.
        """
        files: list[dict[str, Any]] = []
        seen_session_paths: set[str] = set()

        if self.dandy_root.is_dir():
            root = self.dandy_root.resolve()

            for entry in sorted(root.rglob('*')):
                if not entry.is_file():
                    continue

                if is_sensitive_filename(entry.name):
                    continue

                resolved = entry.resolve()

                if not resolved.is_relative_to(root) or is_sensitive_filename(resolved.name):
                    continue

                relative_path = entry.relative_to(root).as_posix()

                try:
                    stat_result = entry.stat()
                except OSError:
                    continue

                item: dict[str, Any] = {
                    'name': entry.name,
                    'path': relative_path,
                    'size': stat_result.st_size,
                }

                if is_session_path(relative_path):
                    seen_session_paths.add(relative_path)
                    item['summary'] = self._cached_session_summary(
                        relative_path, entry, stat_result.st_mtime_ns, stat_result.st_size
                    )

                files.append(item)

        with self._summary_lock:
            stale_keys = [key for key in self._summary_cache if key not in seen_session_paths]
            for key in stale_keys:
                del self._summary_cache[key]

        return {
            'project_path': str(self.project_base_path),
            'dandy_path': str(self.dandy_root),
            'root_name': DANDY_LOCAL_DIRECTORY_NAME,
            'files': files,
        }

    def _cached_session_summary(
        self, relative_path: str, file_path: Path, mtime_ns: int, size: int
    ) -> dict[str, Any] | None:
        with self._summary_lock:
            cached = self._summary_cache.get(relative_path)

            if cached is not None and cached[0] == mtime_ns and cached[1] == size:
                return cached[2]

        summary = read_session_summary(file_path)

        with self._summary_lock:
            self._summary_cache[relative_path] = (mtime_ns, size, summary)

        return summary

    def _bind_server(
        self, handler_class: type[BaseHTTPRequestHandler]
    ) -> _SilentThreadingHTTPServer:
        if self._requested_port is not None:
            return _SilentThreadingHTTPServer((WEBVIEW_HOST, self._requested_port), handler_class)

        port_span = WEBVIEW_PORT_MAX - WEBVIEW_PORT_MIN + 1

        for _ in range(_PORT_BIND_ATTEMPTS):
            candidate = WEBVIEW_PORT_MIN + secrets.randbelow(port_span)
            try:
                return _SilentThreadingHTTPServer((WEBVIEW_HOST, candidate), handler_class)
            except OSError:
                continue

        return _SilentThreadingHTTPServer((WEBVIEW_HOST, 0), handler_class)

    def _make_handler_class(self) -> type[BaseHTTPRequestHandler]:
        webview_server = self

        class _WebviewRequestHandler(BaseHTTPRequestHandler):
            def _is_valid_host(self) -> bool:
                bound_port = webview_server._bound_port
                if bound_port is None:
                    return False

                host = (self.headers.get('Host') or '').strip().lower()
                return host in {f'{WEBVIEW_HOST}:{bound_port}', f'localhost:{bound_port}'}

            def _is_valid_origin(self) -> bool:
                origin = self.headers.get('Origin')
                if origin is None:
                    return True

                bound_port = webview_server._bound_port
                if bound_port is None:
                    return False

                return origin.strip().lower() in {
                    f'http://{WEBVIEW_HOST}:{bound_port}',
                    f'http://localhost:{bound_port}',
                }

            def _is_valid_fetch_site(self) -> bool:
                fetch_site = self.headers.get('Sec-Fetch-Site')
                if fetch_site is None:
                    return True

                return fetch_site.strip().lower() in {'same-origin', 'none'}

            def _extract_cookie_token(self) -> str:
                cookie_header = self.headers.get('Cookie')
                if not cookie_header:
                    return ''

                jar: SimpleCookie = SimpleCookie()
                try:
                    jar.load(cookie_header)
                except CookieError:
                    return ''

                morsel = jar.get(_TOKEN_COOKIE_NAME)
                return morsel.value if morsel is not None else ''

            def _is_authorized(self, query: dict[str, list[str]]) -> bool:
                expected = webview_server.token
                candidates = (
                    query.get('token', [''])[0],
                    (self.headers.get(_TOKEN_HEADER_NAME) or '').strip(),
                    self._extract_cookie_token(),
                )
                return any(
                    bool(candidate) and secrets.compare_digest(candidate, expected)
                    for candidate in candidates
                )

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)

                if (
                    not self._is_valid_host()
                    or not self._is_valid_origin()
                    or not self._is_valid_fetch_site()
                    or not self._is_authorized(query)
                ):
                    self._send_bytes(
                        HTTPStatus.FORBIDDEN, 'text/plain; charset=utf-8', b'Forbidden'
                    )
                    return

                if parsed.path in {'/', '/index.html', f'/{WEBVIEW_HTML_FILE_NAME}'}:
                    body = webview_server._get_html_bytes()
                    cookie = f'{_TOKEN_COOKIE_NAME}={webview_server.token}'
                    cookie += '; HttpOnly; SameSite=Strict; Path=/'
                    extra_headers = [('Set-Cookie', cookie)]
                    self._send_bytes(
                        HTTPStatus.OK, 'text/html; charset=utf-8', body, extra_headers=extra_headers
                    )
                    return

                if parsed.path == '/api/index':
                    payload = json.dumps(webview_server.build_index_payload()).encode('utf-8')
                    self._send_bytes(HTTPStatus.OK, 'application/json; charset=utf-8', payload)
                    return

                if parsed.path == '/api/file':
                    requested = query.get('path', [''])[0]
                    target = resolve_dandy_file(webview_server.dandy_root, requested)

                    if target is None:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found'
                        )
                        return

                    self._stream_file(target)
                    return

                self._send_bytes(HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found')

            def _stream_file(self, target: Path) -> None:
                try:
                    handle = target.open('rb')
                except OSError:
                    self._send_bytes(
                        HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found'
                    )
                    return

                with handle:
                    try:
                        file_size = os.fstat(handle.fileno()).st_size
                    except OSError:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found'
                        )
                        return

                    content_type = guess_content_type(target)

                    try:
                        self.send_response(HTTPStatus.OK)
                        self.send_header('Content-Type', content_type)
                        self.send_header('Content-Length', str(file_size))
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('X-Content-Type-Options', 'nosniff')
                        self.send_header('Content-Security-Policy', "sandbox; default-src 'none'")
                        if is_executable_media_type(content_type):
                            self.send_header('Content-Disposition', 'attachment')
                        self.end_headers()

                        remaining = file_size
                        while remaining > 0:
                            chunk = handle.read(min(_FILE_STREAM_CHUNK_BYTES, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        pass

            def _send_bytes(
                self,
                status: HTTPStatus,
                content_type: str,
                data: bytes,
                *,
                extra_headers: Sequence[tuple[str, str]] | None = None,
            ) -> None:
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', content_type)
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    for header_name, header_value in extra_headers or ():
                        self.send_header(header_name, header_value)
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                """Suppress default stderr HTTP access logs."""

        return _WebviewRequestHandler


def serve_webview(
    project_base_path: Path,
    *,
    open_browser: bool = True,
    port: int | None = None,
    on_ready: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
) -> str:
    """Run :class:`WebviewServer` until interrupted (for standalone ``dandy --webview``)."""
    waiter = stop_event if stop_event is not None else threading.Event()

    with WebviewServer(project_base_path, port=port) as server:
        url = server.url or ''

        if on_ready is not None:
            on_ready(url)

        if open_browser:
            open_webview_url(url)

        try:
            while not waiter.is_set():
                waiter.wait(timeout=0.2)
        except KeyboardInterrupt:
            pass

    return url
