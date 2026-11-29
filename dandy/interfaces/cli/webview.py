"""The in-browser .dandy/ folder browser (`dandy webview` / `/webview`).

The page itself is a self-contained HTML template shipped as package data
beside this module. It is written into ``<project>/.dandy/dandy.html`` with its
path placeholder filled in (a file:// page must sit inside the folder it reads
to reach it by relative URLs when the user grants access through the browser's
directory picker), so the command always refreshes the copy before opening it.
"""

import webbrowser
from pathlib import Path

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

_TEMPLATE_PATH = Path(Path(__file__).parent.resolve(), 'html_templates', WEBVIEW_HTML_FILE_NAME)

_PAGE_PATH_PLACEHOLDER = '__dandy_page_path__'


def webview_file_path(project_base_path: Path) -> Path:
    """Where the webview page lives inside a project."""
    return Path(project_base_path, DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME)


def _js_string_content(value: str) -> str:
    """Escape a path so it survives being pasted inside a single-quoted JS string."""
    escaped = value.replace('\\', '\\\\').replace("'", "\\'")
    escaped = escaped.replace('\n', '\\n').replace('\r', '\\r')

    return escaped.replace('<', '\\u003c')


def write_webview_file(project_base_path: Path) -> Path:
    """Refresh the project's dandy.html from the bundled template.

    The template's path placeholder is replaced with the absolute path of the
    page being written, so the browser can name the project it belongs to even
    though a folder handle alone carries no path.
    """
    destination_path = webview_file_path(project_base_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    template = _TEMPLATE_PATH.read_text(encoding='utf-8')
    page = template.replace(_PAGE_PATH_PLACEHOLDER, _js_string_content(str(destination_path)), 1)

    destination_path.write_text(page, encoding='utf-8')

    return destination_path


def open_webview(project_base_path: Path) -> Path:
    """Write dandy.html and open it in the default browser."""
    destination_path = write_webview_file(project_base_path)
    webbrowser.open(destination_path.as_uri())

    return destination_path
