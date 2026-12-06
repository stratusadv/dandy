"""The bundled page template and how it reaches a browser."""

import webbrowser
from pathlib import Path

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

_TEMPLATE_PATH = Path(
    Path(__file__).parent.parent.resolve(), 'html_templates', WEBVIEW_HTML_FILE_NAME
)

_PAGE_PATH_PLACEHOLDER = '__dandy_page_path__'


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
