"""The in-browser .dandy/ folder browser (`dandy --webview` / `/webview` and REPL).

The page itself is a self-contained HTML template shipped as package data
beside this package. In the REPL (and in standalone ``dandy --webview`` mode),
:class:`WebviewServer` serves the template and read-only ``/api/index`` +
``/api/file`` endpoints over ``127.0.0.1`` on an obscure high port so any
browser (Chrome, Edge, Firefox, Safari) autoloads the current project's
``.dandy`` folder immediately with zero permission prompts and live refresh.
The static file helpers (:func:`write_webview_file`, :func:`open_webview`)
remain available for generating a standalone ``.dandy/dandy.html``.

One reason to change per module:

- `page` — the bundled template and its rendering / opening.
- `files` — the read-only file-access policy (what may be indexed or served).
- `summary` — reading the session summaries the index shows.
- `server` — the loopback HTTP plumbing around them.

The package path `dandy.interfaces.cli.webview` stays the import surface the
CLI and the tests use.
"""

from dandy.interfaces.cli.webview.files import resolve_dandy_file
from dandy.interfaces.cli.webview.page import (
    open_webview,
    open_webview_url,
    render_webview_html,
    webview_file_path,
    write_webview_file,
)
from dandy.interfaces.cli.webview.server import (
    WEBVIEW_HOST,
    WEBVIEW_PORT_MAX,
    WEBVIEW_PORT_MIN,
    WebviewServer,
    serve_webview,
)

__all__ = [
    'WEBVIEW_HOST',
    'WEBVIEW_PORT_MAX',
    'WEBVIEW_PORT_MIN',
    'WebviewServer',
    'open_webview',
    'open_webview_url',
    'render_webview_html',
    'resolve_dandy_file',
    'serve_webview',
    'webview_file_path',
    'write_webview_file',
]
