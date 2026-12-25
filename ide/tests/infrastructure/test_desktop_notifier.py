import subprocess
from pathlib import Path
from unittest import mock

import pytest

from dandy_ide.domain.events import Notification, NotificationKind, NotificationUrgency
from dandy_ide.infrastructure.desktop_notifier import OsDesktopNotifier, build_notification_command


def test_build_command_linux_includes_app_name_urgency_icon_and_separator(tmp_path: Path) -> None:
    icon = tmp_path / 'icon.png'
    icon.write_bytes(b'png')
    notification = Notification(
        kind=NotificationKind.ERROR,
        title='--leading-dash\nTitle',
        body='Line 1\n\tLine 2',
        urgency=NotificationUrgency.CRITICAL,
    )

    command = build_notification_command(notification, platform='linux', icon_path=icon)

    assert command == [
        'notify-send',
        '--app-name=Dandy IDE',
        '--urgency=critical',
        f'--icon={icon}',
        '--',
        '--leading-dash Title',
        'Line 1 Line 2',
    ]


def test_build_command_linux_omits_missing_icon(tmp_path: Path) -> None:
    notification = Notification(
        kind=NotificationKind.PLAN_COMPLETE,
        title='Plan Complete',
        body='All tasks finished',
    )

    command = build_notification_command(
        notification, platform='linux', icon_path=tmp_path / 'missing.png'
    )

    assert command == [
        'notify-send',
        '--app-name=Dandy IDE',
        '--urgency=normal',
        '--',
        'Plan Complete',
        'All tasks finished',
    ]


def test_build_command_macos_escapes_quotes_and_backslashes() -> None:
    notification = Notification(
        kind=NotificationKind.QUESTIONS_READY,
        title='Project "A" \\ Demo',
        body='Answer "which database?"',
    )

    command = build_notification_command(notification, platform='darwin')

    assert command == [
        'osascript',
        '-e',
        'display notification "Answer \\"which database?\\"" with title "Project \\"A\\" \\\\ Demo"',
    ]


def test_build_command_windows_escapes_xml_and_quotes() -> None:
    notification = Notification(
        kind=NotificationKind.DEVIATION,
        title="Plan <A> & 'B'",
        body='Check "output"',
    )

    command = build_notification_command(notification, platform='win32')

    assert command is not None
    assert command[:4] == ['powershell', '-NoProfile', '-NonInteractive', '-Command']
    assert '&lt;A&gt;' in command[4]
    assert '&amp;' in command[4]
    assert '&quot;output&quot;' in command[4]


def test_build_command_returns_none_for_unsupported_platform() -> None:
    notification = Notification(
        kind=NotificationKind.SPEC_COMPLETE, title='Spec Complete', body='Done'
    )
    assert build_notification_command(notification, platform='freebsd14') is None


def test_os_notifier_is_noop_under_dummy_sdl_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    notifier = OsDesktopNotifier(icon_path=None)
    notification = Notification(
        kind=NotificationKind.PLAN_COMPLETE, title='Plan Complete', body='Done'
    )

    with mock.patch('dandy_ide.infrastructure.desktop_notifier.subprocess.Popen') as mock_popen:
        notifier.notify(notification)

    mock_popen.assert_not_called()


def test_os_notifier_spawns_detached_and_coalesces_duplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('SDL_VIDEODRIVER', 'x11')
    now = [10.0]
    notifier = OsDesktopNotifier(icon_path=None, cooldown_seconds=2.0, clock=lambda: now[0])
    notification = Notification(
        kind=NotificationKind.SPEC_COMPLETE, title='Spec Complete', body='All passed'
    )

    with (
        mock.patch('dandy_ide.infrastructure.desktop_notifier.sys.platform', 'linux'),
        mock.patch('dandy_ide.infrastructure.desktop_notifier.subprocess.Popen') as mock_popen,
    ):
        notifier.notify(notification)
        now[0] = 10.5
        notifier.notify(notification)
        now[0] = 12.5
        notifier.notify(notification)

    assert mock_popen.call_count == 2
    _, kwargs = mock_popen.call_args
    assert kwargs['stdout'] == subprocess.DEVNULL
    assert kwargs['stderr'] == subprocess.DEVNULL
    assert kwargs['start_new_session'] is True


def test_os_notifier_caches_missing_binary_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('SDL_VIDEODRIVER', 'x11')
    notifier = OsDesktopNotifier(icon_path=None, cooldown_seconds=0.0)
    notification = Notification(
        kind=NotificationKind.ERROR,
        title='Task Errored',
        body='Something failed',
        urgency=NotificationUrgency.CRITICAL,
    )

    with (
        mock.patch('dandy_ide.infrastructure.desktop_notifier.sys.platform', 'linux'),
        mock.patch(
            'dandy_ide.infrastructure.desktop_notifier.subprocess.Popen',
            side_effect=FileNotFoundError('notify-send'),
        ) as mock_popen,
    ):
        notifier.notify(notification)
        notifier.notify(notification)

    assert mock_popen.call_count == 1
