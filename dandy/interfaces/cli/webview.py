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
import secrets
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Callable, Self
from urllib.parse import parse_qs, urlparse

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

if TYPE_CHECKING:
    from types import TracebackType

_TEMPLATE_PATH = Path(Path(__file__).parent.resolve(), 'html_templates', WEBVIEW_HTML_FILE_NAME)

_PAGE_PATH_PLACEHOLDER = '__dandy_page_path__'

WEBVIEW_HOST = '127.0.0.1'
WEBVIEW_PORT_MIN = 47200
WEBVIEW_PORT_MAX = 48999
_PORT_BIND_ATTEMPTS = 12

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


def open_webview_url(url: str) -> None:
    """Open a running webview server URL in the default browser."""
    webbrowser.open(url)


def resolve_dandy_file(dandy_root: Path, relative_path: str) -> Path | None:
    """Resolve a POSIX relative path strictly inside ``dandy_root``."""
    if not relative_path or '\x00' in relative_path or '\\' in relative_path:
        return None

    posix_path = PurePosixPath(relative_path)

    if posix_path.is_absolute() or any(part in {'', '.', '..'} for part in posix_path.parts):
        return None

    root = dandy_root.resolve()
    candidate = (root / Path(*posix_path.parts)).resolve()

    if not candidate.is_relative_to(root) or not candidate.is_file():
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
        self._httpd: _SilentThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._url: str | None = None
        self._summary_lock = threading.Lock()
        self._summary_cache: dict[str, tuple[int, int, dict[str, Any] | None]] = {}

    @property
    def url(self) -> str | None:
        """The running ``http://127.0.0.1:<port>`` URL, or ``None`` when stopped."""
        return self._url

    def start(self) -> str:
        """Bind a loopback port, launch the background server thread, and return its URL."""
        if self._url is not None:
            return self._url

        httpd = self._bind_server(self._make_handler_class())
        bound_port = httpd.server_address[1]
        self._httpd = httpd
        self._url = f'http://{WEBVIEW_HOST}:{bound_port}'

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
        self._url = None

        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()

        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)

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

        if self.dandy_root.is_dir():
            root = self.dandy_root.resolve()

            for entry in sorted(root.rglob('*')):
                if not entry.is_file():
                    continue

                resolved = entry.resolve()

                if not resolved.is_relative_to(root):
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
                    item['summary'] = self._cached_session_summary(
                        relative_path, entry, stat_result.st_mtime_ns, stat_result.st_size
                    )

                files.append(item)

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
            def do_GET(self) -> None:
                parsed = urlparse(self.path)

                if parsed.path in {'/', '/index.html', f'/{WEBVIEW_HTML_FILE_NAME}'}:
                    body = render_webview_html(webview_server.project_base_path).encode('utf-8')
                    self._send_bytes(HTTPStatus.OK, 'text/html; charset=utf-8', body)
                    return

                if parsed.path == '/api/index':
                    payload = json.dumps(webview_server.build_index_payload()).encode('utf-8')
                    self._send_bytes(HTTPStatus.OK, 'application/json; charset=utf-8', payload)
                    return

                if parsed.path == '/api/file':
                    query = parse_qs(parsed.query)
                    requested = query.get('path', [''])[0]
                    target = resolve_dandy_file(webview_server.dandy_root, requested)

                    if target is None:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found'
                        )
                        return

                    try:
                        data = target.read_bytes()
                    except OSError:
                        self._send_bytes(
                            HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found'
                        )
                        return

                    self._send_bytes(HTTPStatus.OK, _guess_content_type(target), data)
                    return

                self._send_bytes(HTTPStatus.NOT_FOUND, 'text/plain; charset=utf-8', b'Not found')

            def _send_bytes(self, status: HTTPStatus, content_type: str, data: bytes) -> None:
                try:
                    self.send_response(status)
                    self.send_header('Content-Type', content_type)
                    self.send_header('Content-Length', str(len(data)))
                    self.send_header('Cache-Control', 'no-store')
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
