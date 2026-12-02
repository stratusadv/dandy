import os
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path

from dandy.shared.settings import settings

# Well-known executable names searched on PATH, most preferred first. The
# Brave/Edge branded builds speak the same DevTools protocol as Chrome.
_PATH_COMMAND_NAMES: tuple[str, ...] = (
    'google-chrome',
    'google-chrome-stable',
    'chromium',
    'chromium-browser',
    'microsoft-edge',
    'microsoft-edge-stable',
    'brave-browser',
    'brave',
    'chrome',
)


@dataclass(frozen=True)
class BrowserExecutable:
    path: Path
    name: str


def _system_known_paths(system: str) -> tuple[str, ...]:
    if system == 'Darwin':
        return (
            '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
            '/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary',
            '/Applications/Chromium.app/Contents/MacOS/Chromium',
            '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
            '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
        )

    if system == 'Windows':
        drive_paths = [
            os.environ.get('PROGRAMFILES', r'C:\Program Files'),
            os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)'),
            os.environ.get('LOCALAPPDATA', ''),
        ]
        relative_paths = (
            'Google/Chrome/Application/chrome.exe',
            'Microsoft/Edge/Application/msedge.exe',
            'BraveSoftware/Brave-Browser/Application/brave.exe',
            'Chromium/Application/chrome.exe',
        )
        return tuple(
            str(Path(drive, relative))
            for drive in drive_paths
            if drive
            for relative in relative_paths
        )

    return (
        '/opt/google/chrome/chrome',
        '/usr/bin/google-chrome',
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
        '/opt/microsoft/msedge/msedge',
        '/usr/bin/microsoft-edge',
        '/usr/bin/brave-browser',
        '/opt/brave.com/brave/brave-browser',
        str(Path.home() / '.config' / 'brave' / 'brave'),
        str(Path.home() / '.snap' / 'bin' / 'brave'),
    )


def _candidate_executables() -> list[BrowserExecutable]:
    candidates = [
        BrowserExecutable(Path(configured).expanduser(), 'configured')
        for configured in (
            os.environ.get('DANDY_BROWSER_PATH', ''),
            getattr(settings, 'BROWSER_PATH', None),
        )
        if configured
    ]

    for command_name in _PATH_COMMAND_NAMES:
        found = shutil.which(command_name)

        if found:
            candidates.append(BrowserExecutable(Path(found), command_name))

    candidates.extend(
        BrowserExecutable(Path(known_path), Path(known_path).stem)
        for known_path in _system_known_paths(platform.system())
    )

    return candidates


def find_browser_executable() -> BrowserExecutable | None:
    """Locate a DevTools-speaking browser executable (Chrome/Chromium/Edge/Brave).

    Resolution order: the DANDY_BROWSER_PATH environment variable, the
    BROWSER_PATH setting, executables on PATH, then per-OS well-known install
    paths. Returns None when nothing installed is found; Firefox and Safari do
    not speak DevTools and are deliberately not searched for.
    """
    for candidate in _candidate_executables():
        if candidate.path.is_file() and os.access(candidate.path, os.X_OK):
            return candidate

    return None


def browser_install_hint() -> str:
    return (
        'No Chrome, Chromium, Edge, or Brave installation was found. Install one '
        'of them, or point DANDY_BROWSER_PATH (or the BROWSER_PATH setting) at the '
        'executable to enable interactive browsing.'
    )
