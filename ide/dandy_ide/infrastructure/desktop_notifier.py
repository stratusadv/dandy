"""Best-effort OS-level desktop notifications for Dandy IDE.

Linux uses ``notify-send`` (libnotify), macOS uses ``osascript``, and Windows
uses PowerShell WinRT toast notifications. Every other platform, headless
dummy-driver runs, or machines without the helper binary become silent no-ops.
Spawns are fire-and-forget with a daemon reaper thread so a slow or missing
notification daemon can never block the UI render loop.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

from dandy_ide.domain.events import Notification, NotificationUrgency

if TYPE_CHECKING:
    from collections.abc import Callable

_POPEN_CLASS = subprocess.Popen
_DEFAULT_ICON_PATH = Path(__file__).resolve().parents[1] / 'assets' / 'logos' / 'dandy_icon_256.png'
_MAX_TITLE_LENGTH = 100
_MAX_BODY_LENGTH = 200
_DEFAULT_COOLDOWN_SECONDS = 1.5
_REAP_TIMEOUT_SECONDS = 10.0


def _collapse_line(text: str, *, max_length: int) -> str:
    collapsed = ' '.join(text.split())
    if len(collapsed) <= max_length:
        return collapsed
    return f'{collapsed[: max(1, max_length - 1)].rstrip()}…'


def _escape_applescript(text: str) -> str:
    return text.replace('\\', '\\\\').replace('"', '\\"')


def _escape_powershell_xml(text: str) -> str:
    # Security boundary: PowerShell treats Unicode single quotes (U+2018..U+201B)
    # as string delimiters inside single-quoted literals; normalize them before
    # XML/PowerShell escaping so untrusted notification text cannot break out.
    normalized = (
        text.replace('\u2018', "'")
        .replace('\u2019', "'")
        .replace('\u201a', "'")
        .replace('\u201b', "'")
    )
    escaped = (
        normalized.replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('"', '&quot;')
        .replace("'", '&apos;')
    )
    return escaped.replace("'", "''")


def build_notification_command(
    notification: Notification, *, platform: str, icon_path: Path | None = None
) -> list[str] | None:
    """Build the OS command for ``notification``, or ``None`` if unsupported."""
    title = _collapse_line(notification.title or 'Dandy IDE', max_length=_MAX_TITLE_LENGTH)
    body = _collapse_line(notification.body, max_length=_MAX_BODY_LENGTH)
    if not body:
        body = title

    if platform.startswith('linux'):
        urgency = (
            notification.urgency.value
            if isinstance(notification.urgency, NotificationUrgency)
            else str(notification.urgency)
        )
        command = ['notify-send', '--app-name=Dandy IDE', f'--urgency={urgency}']
        if icon_path is not None and icon_path.is_file():
            command.append(f'--icon={icon_path}')
        command.extend(['--', title, body])
        return command

    if platform == 'darwin':
        script = (
            f'display notification "{_escape_applescript(body)}" '
            f'with title "{_escape_applescript(title)}"'
        )
        return ['osascript', '-e', script]

    if platform.startswith('win'):
        xml_title = _escape_powershell_xml(title)
        xml_body = _escape_powershell_xml(body)
        script = (
            '[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, '
            'ContentType = WindowsRuntime] > $null; '
            '$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('
            '[Windows.UI.Notifications.ToastTemplateType]::ToastText02); '
            f"$nodes = $template.GetElementsByTagName('text'); "
            f"$nodes.Item(0).AppendChild($template.CreateTextNode('{xml_title}')) > $null; "
            f"$nodes.Item(1).AppendChild($template.CreateTextNode('{xml_body}')) > $null; "
            '$toast = [Windows.UI.Notifications.ToastNotification]::new($template); '
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Dandy IDE')"
            '.Show($toast)'
        )
        return ['powershell', '-NoProfile', '-NonInteractive', '-Command', script]

    return None


class OsDesktopNotifier:
    """Fire-and-forget OS desktop notification adapter implementing ``DesktopNotifier``."""

    def __init__(
        self,
        *,
        icon_path: Path | None = _DEFAULT_ICON_PATH,
        cooldown_seconds: float = _DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._icon_path = icon_path
        self._cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._clock = clock
        self._binary_missing = False
        self._lock = threading.Lock()
        self._last_sent: dict[tuple[str, str, str], float] = {}
        self._pending_processes: list[subprocess.Popen[bytes]] = []

    def notify(self, notification: Notification) -> None:
        if os.getenv('SDL_VIDEODRIVER', '').strip().lower() == 'dummy':
            return
        with self._lock:
            if self._binary_missing:
                return
            signature = (notification.kind.value, notification.title, notification.body)
            now = self._clock()
            last_at = self._last_sent.get(signature)
            if (
                self._cooldown_seconds > 0.0
                and last_at is not None
                and (now - last_at) < self._cooldown_seconds
            ):
                return
            self._last_sent[signature] = now
            self._reap_finished_locked()

        command = build_notification_command(
            notification, platform=sys.platform, icon_path=self._icon_path
        )
        if command is None:
            with self._lock:
                self._binary_missing = True
            return

        popen_kwargs: dict[str, object] = {
            'stdout': subprocess.DEVNULL,
            'stderr': subprocess.DEVNULL,
        }
        if sys.platform.startswith('win'):
            creation_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            if creation_flags:
                popen_kwargs['creationflags'] = creation_flags
        else:
            popen_kwargs['start_new_session'] = True

        try:
            process = subprocess.Popen(command, **popen_kwargs)  # type: ignore[call-overload]
        except FileNotFoundError:
            with self._lock:
                self._binary_missing = True
        except OSError:
            pass
        else:
            if isinstance(process, _POPEN_CLASS):
                with self._lock:
                    self._pending_processes.append(process)
                threading.Thread(target=self._reap_process, args=(process,), daemon=True).start()

    def _reap_finished_locked(self) -> None:
        self._pending_processes[:] = [
            proc for proc in self._pending_processes if proc.poll() is None
        ]

    def _reap_process(self, process: subprocess.Popen[bytes]) -> None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            process.wait(timeout=_REAP_TIMEOUT_SECONDS)
        if process.poll() is not None:
            with self._lock, contextlib.suppress(ValueError):
                self._pending_processes.remove(process)
