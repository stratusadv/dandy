"""The in-browser .dandy/ folder browser (`dandy --webview` / `/webview` and REPL).

The page itself is a self-contained HTML template shipped as package data
beside this module. In the REPL (and in standalone ``dandy --webview`` mode),
:class:`WebviewServer` serves the template and read-only ``/api/index`` +
``/api/file`` endpoints over ``127.0.0.1`` on an obscure high port so any
browser (Chrome, Edge, Firefox, Safari) autoloads the current project's
``.dandy`` folder immediately with zero permission prompts and live refresh.
The static file helpers (:func:`write_webview_file`, :func:`open_webview`)
remain available for generating a standalone ``.dandy/dandy.html``.
"""

from __future__ import annotations

import json
import mimetypes
import os
import secrets
import threading
import webbrowser
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Callable, Self
from urllib.parse import parse_qs, urlparse

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

_TEMPLATE_PATH = Path(Path(__file__).parent.resolve(), 'html_templates', WEBVIEW_HTML_FILE_NAME)

_PAGE_PATH_PLACEHOLDER = '__dandy_page_path__'

WEBVIEW_HOST = '127.0.0.1'
WEBVIEW_PORT_MIN = 47200
WEBVIEW_PORT_MAX = 48999
_PORT_BIND_ATTEMPTS = 12
_FILE_STREAM_CHUNK_BYTES = 65_536
_TOKEN_COOKIE_NAME = 'dandy_webview_token'  # noqa: S105
_TOKEN_HEADER_NAME = 'X-Dandy-Token'  # noqa: S105

_EXECUTABLE_MEDIA_TYPES = frozenset(
    {
        'application/javascript',
        'application/xhtml+xml',
        'application/xml',
        'image/svg+xml',
        'text/html',
        'text/javascript',
        'text/xml',
    }
)

_TEXT_MEDIA_TYPES: dict[str, str] = {
    '.cfg': 'text/plain; charset=utf-8',
    '.ini': 'text/plain; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.log': 'text/plain; charset=utf-8',
    '.md': 'text/plain; charset=utf-8',
    '.toml': 'text/plain; charset=utf-8',
    '.yaml': 'text/plain; charset=utf-8',
    '.yml': 'text/plain; charset=utf-8',
}


def _is_sensitive_filename(name: str) -> bool:
    """Return True for config/secret files that must never be indexed or served."""
    lower = name.lower()
    return lower == 'dandy.json' or lower.endswith('.env') or lower.startswith('.env.')


def webview_file_path(project_base_path: Path) -> Path:
    """Where the webview page lives inside a project."""
    return Path(project_base_path, DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME)


def _js_string_content(value: str) -> str:
    """Escape a path so it survives being pasted inside a single-quoted JS string."""
    escaped = value.replace('\\', '\\\\').replace("'", "\\'")
    escaped = escaped.replace('\n', '\\n').replace('\r', '\\r')

    return escaped.replace('<', '\\u003c')


def render_webview_html(project_base_path: Path) -> str:
    """Render the bundled template with this project's baked path."""
    destination_path = webview_file_path(project_base_path)
    template = _TEMPLATE_PATH.read_text(encoding='utf-8')
    return template.replace(_PAGE_PATH_PLACEHOLDER, _js_string_content(str(destination_path)), 1)


def write_webview_file(project_base_path: Path) -> Path:
    """Refresh the project's dandy.html from the bundled template.

    The template's path placeholder is replaced with the absolute path of the
    page being written, so the browser can name the project it belongs to even
    though a folder handle alone carries no path.
    """
    destination_path = webview_file_path(project_base_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    destination_path.write_text(render_webview_html(project_base_path), encoding='utf-8')

    return destination_path


def open_webview(project_base_path: Path) -> Path:
    """Write dandy.html and open it in the default browser."""
    destination_path = write_webview_file(project_base_path)
    webbrowser.open(destination_path.as_uri())

    return destination_path


def open_webview_url(url: str) -> bool:
    """Open a running webview server URL in the default browser."""
    return bool(webbrowser.open(url))


def resolve_dandy_file(dandy_root: Path, relative_path: str) -> Path | None:
    """Resolve a POSIX relative path strictly inside ``dandy_root``."""
    if not relative_path or '\x00' in relative_path or '\\' in relative_path:
        return None

    posix_path = PurePosixPath(relative_path)

    if posix_path.is_absolute() or any(part in {'', '.', '..'} for part in posix_path.parts):
        return None

    if _is_sensitive_filename(posix_path.name):
        return None

    root = dandy_root.resolve()
    candidate = (root / Path(*posix_path.parts)).resolve()

    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None

    if _is_sensitive_filename(candidate.name):
        return None

    return candidate


def _guess_content_type(file_path: Path) -> str:
    suffix = file_path.suffix.lower()

    if suffix in _TEXT_MEDIA_TYPES:
        return _TEXT_MEDIA_TYPES[suffix]

    media_type, _encoding = mimetypes.guess_type(file_path.name)

    if not media_type:
        return 'application/octet-stream'

    if media_type.startswith('text/') or media_type in {
        'application/javascript',
        'application/xml',
    }:
        return f'{media_type}; charset=utf-8'

    return media_type


def _is_session_path(relative_path: str) -> bool:
    parts = relative_path.split('/')
    return len(parts) >= 3 and parts[0] == 'agent' and parts[1] == 'sessions'


def _read_session_summary(file_path: Path) -> dict[str, Any] | None:
    try:
        record = json.loads(file_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None

    if not isinstance(record, dict):
        return None

    session_data = record.get('session')
    session_dict = session_data if isinstance(session_data, dict) else {}
    messages = session_dict.get('messages')

    return {
        'name': record.get('name'),
        'created_at': record.get('created_at'),
        'updated_at': record.get('updated_at'),
        'message_count': len(messages) if isinstance(messages, list) else 0,
        'token_count': session_dict.get('token_count'),
        'model': session_dict.get('model'),
    }


class _SilentThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Silence client-disconnect tracebacks so the REPL terminal stays clean."""


class WebviewServer:
    """Localhost read-only HTTP server for browsing a project's ``.dandy`` folder."""

    def __init__(self, project_base_path: Path, port: int | None = None) -> None:
        self.project_base_path = Path(project_base_path).resolve()
        self.dandy_root = Path(self.project_base_path, DANDY_LOCAL_DIRECTORY_NAME)
        self._requested_port = port
        self._token = secrets.token_urlsafe(24)
        self._bound_port: int | None = None
        self._httpd: _SilentThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._url: str | None = None
        self._summary_lock = threading.Lock()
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
        """Build the JSON index of files currently inside ``.dandy``."""
        files: list[dict[str, Any]] = []
        seen_session_paths: set[str] = set()

        if self.dandy_root.is_dir():
            root = self.dandy_root.resolve()

            for entry in sorted(root.rglob('*')):
                if not entry.is_file():
                    continue

                if _is_sensitive_filename(entry.name):
                    continue

                resolved = entry.resolve()

                if not resolved.is_relative_to(root) or _is_sensitive_filename(resolved.name):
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

                if _is_session_path(relative_path):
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

        summary = _read_session_summary(file_path)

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

                    content_type = _guess_content_type(target)
                    media_type = content_type.split(';', 1)[0].strip().lower()

                    try:
                        self.send_response(HTTPStatus.OK)
                        self.send_header('Content-Type', content_type)
                        self.send_header('Content-Length', str(file_size))
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('X-Content-Type-Options', 'nosniff')
                        self.send_header('Content-Security-Policy', "sandbox; default-src 'none'")
                        if media_type in _EXECUTABLE_MEDIA_TYPES:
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
