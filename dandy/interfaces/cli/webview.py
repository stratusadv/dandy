"""The in-browser .dandy/ folder browser (`dandy webview` / `/webview`).

The page itself is a self-contained HTML template shipped as package data
beside this module. It is copied verbatim into ``<project>/.dandy/dandy.html``
(a file:// page must sit inside the folder it reads to reach it by relative
URLs when the user grants access through the browser's directory picker), so
the command always refreshes the copy before opening it.
"""

import shutil
import webbrowser
from pathlib import Path

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME

_TEMPLATE_PATH = Path(Path(__file__).parent.resolve(), 'html_templates', WEBVIEW_HTML_FILE_NAME)


def webview_file_path(project_base_path: Path) -> Path:
    """Where the webview page lives inside a project."""
    return Path(project_base_path, DANDY_LOCAL_DIRECTORY_NAME, WEBVIEW_HTML_FILE_NAME)


def write_webview_file(project_base_path: Path) -> Path:
    """Refresh the project's dandy.html from the bundled template."""
    destination_path = webview_file_path(project_base_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_TEMPLATE_PATH, destination_path)

    return destination_path


def open_webview(project_base_path: Path) -> Path:
    """Write dandy.html and open it in the default browser."""
    destination_path = write_webview_file(project_base_path)
    webbrowser.open(destination_path.as_uri())

    return destination_path
