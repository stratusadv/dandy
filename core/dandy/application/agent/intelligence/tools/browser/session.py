import atexit
import contextlib
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from dandy.application.agent.intelligence.tools.browser.cdp import DevToolsClient, http_get_json
from dandy.application.agent.intelligence.tools.browser.exceptions import (
    BrowserConnectionError,
    BrowserError,
)
from dandy.application.agent.intelligence.tools.browser.discovery import (
    BrowserExecutable,
    find_browser_executable,
)
from dandy.application.agent.session import session
from dandy.shared.cancellation import check_cancelled, wait_for_cancellation
from dandy.shared.env import build_subprocess_env
from dandy.shared.constants import (
    BROWSER_CONNECT_TIMEOUT_SECONDS,
    BROWSER_DIRECTORY_NAME,
    BROWSER_IDLE_TIMEOUT_SECONDS,
    BROWSER_SCREENSHOTS_DIRECTORY_NAME,
)
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.shared.settings import settings

_BASE_FLAGS: tuple[str, ...] = (
    '--remote-debugging-port=0',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-background-networking',
    '--disable-sync',
    '--disable-translate',
    '--disable-extensions',
    '--metrics-recording-only',
    '--mute-audio',
)

_HEADLESS_FLAGS: tuple[str, ...] = ('--headless=new', '--disable-gpu')

_DEVTOOLS_ACTIVE_PORT_FILE = 'DevToolsActivePort'
_PORT_POLL_SECONDS = 0.1
_KILL_WAIT_SECONDS = 3.0

Launcher = Callable[[BrowserExecutable, Path, bool], subprocess.Popen]


def _validate_loopback_ws_url(ws_url: str) -> None:
    parsed_ws = urlparse(ws_url)
    if parsed_ws.scheme != 'ws' or parsed_ws.hostname not in ('127.0.0.1', 'localhost', '::1'):
        message = f'Refusing non-loopback DevTools WebSocket URL "{ws_url}"'
        raise BrowserConnectionError(message)


def _is_headed() -> bool:
    return bool(getattr(settings, 'BROWSER_HEADED', False))


def default_launcher(
    executable: BrowserExecutable, profile_directory: Path, headed: bool
) -> subprocess.Popen:
    """Start the browser detached so it outlives the tool call that spawned it."""
    command = [
        str(executable.path),
        f'--user-data-dir={profile_directory}',
        *_BASE_FLAGS,
        *([] if headed else _HEADLESS_FLAGS),
        'about:blank',
    ]

    child_env = build_subprocess_env()
    if hasattr(subprocess, 'DETACHED_PROCESS'):
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=child_env,
            creationflags=(subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP),
        )

    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=child_env,
        start_new_session=True,
    )


def _idle_timeout_seconds() -> float:
    return float(BROWSER_IDLE_TIMEOUT_SECONDS)


def _signal_process(process: subprocess.Popen, sig: int, fallback: Callable[[], None]) -> None:
    """Signal a process group only when `process` owns a distinct process group."""
    if isinstance(process, subprocess.Popen) and hasattr(os, 'killpg'):
        try:
            pgid = os.getpgid(process.pid)
            if pgid == process.pid and pgid != os.getpgrp():
                os.killpg(pgid, sig)
                return
        except OSError:
            pass

    with contextlib.suppress(OSError):
        fallback()


class BrowserSession:
    """One persistent browser session, started lazily and reaped when idle.

    The process is launched detached with a dedicated profile under the
    project's `.dandy/browser/` directory; the DevTools port is read from the
    `DevToolsActivePort` file the browser writes into that profile. The client
    attaches to the browser endpoint and every page command is routed through
    the session of the current page target, which `ensure()` re-resolves so a
    tab the model closed or replaced never wedges the conversation. Every
    access refreshes the activity stamp, and any access found older than
    `BROWSER_IDLE_TIMEOUT_SECONDS` reaps the browser (process killed, profile
    deleted) before starting fresh, so an abandoned browser never lingers. A
    browser that died on its own is detected by process liveness and restarted.
    """

    def __init__(self, launcher: Launcher | None = None) -> None:
        self._launcher: Launcher = launcher or default_launcher
        self._process: subprocess.Popen | None = None
        self._client: DevToolsClient | None = None
        self._profile_directory: Path | None = None
        self._target_id: str | None = None
        self._session_id: str | None = None
        self._last_used: float = 0.0
        self._lock: threading.RLock = threading.RLock()

    @property
    def browser_directory(self) -> Path:
        return Path(session.project_dandy_path, BROWSER_DIRECTORY_NAME)

    @property
    def screenshots_directory(self) -> Path:
        return Path(self.browser_directory, BROWSER_SCREENSHOTS_DIRECTORY_NAME)

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None

    def ensure(self) -> DevToolsClient:
        """Return a live client attached to the current page, starting the browser when needed."""
        with self._lock:
            self._reap_if_idle()

            if self._client is not None and self.is_running and not self._client.is_closed:
                if self._page_session_is_live():
                    self._last_used = time.monotonic()
                    return self._client

                if not self._client.is_closed:
                    try:
                        self.attach_page()
                    except BrowserConnectionError:
                        pass
                    else:
                        self._last_used = time.monotonic()
                        return self._client

            self._shutdown()
            self._start()
            self._last_used = time.monotonic()

            assert self._client is not None
            return self._client

    def _page_session_is_live(self) -> bool:
        assert self._client is not None

        try:
            targets = self._client.send_command(
                'Target.getTargets', session_id=None, timeout_seconds=5
            ).get('targetInfos', [])

        except BrowserError:
            return False

        page_ids = {target.get('targetId') for target in targets if target.get('type') == 'page'}

        return self._target_id in page_ids

    def touch(self) -> None:
        """Stamp the session as used without starting anything."""
        with self._lock:
            if self.is_running:
                self._last_used = time.monotonic()

    def close(self) -> None:
        with self._lock:
            self._shutdown()

    def attach_page(self) -> str:
        """(Re)attach to the newest page target and route commands through its session.

        Called at startup so page-level commands (Runtime.evaluate,
        Page.captureScreenshot, Input.*) reach a live page; the browser
        endpoint itself does not answer those.
        """
        with self._lock:
            if self._client is None:
                message = 'no browser is running'
                raise BrowserConnectionError(message)

            targets = self._client.send_command('Target.getTargets', session_id=None).get(
                'targetInfos', []
            )
            pages = [target for target in targets if target.get('type') == 'page']

            if not pages:
                created = self._client.send_command(
                    'Target.createTarget', {'url': 'about:blank'}, session_id=None
                )
                pages = [{'targetId': created.get('targetId')}]

            target_id = pages[0].get('targetId')

            attached = self._client.send_command(
                'Target.attachToTarget', {'targetId': target_id, 'flatten': True}, session_id=None
            )

            self._target_id = target_id
            session_id = attached.get('sessionId')
            self._session_id = session_id if isinstance(session_id, str) else ''
            self._client.set_session_id(self._session_id)

            return self._session_id

    @property
    def session_id(self) -> str | None:
        return self._session_id

    def _reap_if_idle(self) -> None:
        if not self.is_running:
            return

        if time.monotonic() - self._last_used > _idle_timeout_seconds():
            self._shutdown()

    def _start(self) -> None:
        executable = find_browser_executable()

        if executable is None:
            message = 'no Chrome/Chromium/Edge/Brave executable was found'
            raise BrowserConnectionError(message)

        try:
            self._profile_directory = Path(
                tempfile.mkdtemp(prefix='profile-', dir=self._ensure_directories())
            )

            self._process = self._launcher(executable, self._profile_directory, _is_headed())

            port, ws_path = self._read_devtools_port()

            version = http_get_json(f'http://127.0.0.1:{port}/json/version')
            ws_url = version.get('webSocketDebuggerUrl') or f'ws://127.0.0.1:{port}{ws_path}'
            _validate_loopback_ws_url(ws_url)

            self._client = DevToolsClient.for_target(
                ws_url, timeout_seconds=BROWSER_CONNECT_TIMEOUT_SECONDS
            )

            self.attach_page()
        except BaseException:
            # measured: without the blanket cleanup a launch interrupted at any
            # point (including a user stop landing mid-launch) left a launched
            # browser process and its throwaway profile behind.
            self._shutdown()
            raise

    def _ensure_directories(self) -> Path:
        self.browser_directory.mkdir(parents=True, exist_ok=True)
        self.screenshots_directory.mkdir(parents=True, exist_ok=True)
        return self.browser_directory

    def _read_devtools_port(self) -> tuple[int, str]:
        deadline = time.monotonic() + BROWSER_CONNECT_TIMEOUT_SECONDS

        while time.monotonic() < deadline:
            check_cancelled()

            if self._process is not None and self._process.poll() is not None:
                message = 'the browser process exited before DevTools became available'
                raise BrowserConnectionError(message)

            assert self._profile_directory is not None
            port_file = self._profile_directory / _DEVTOOLS_ACTIVE_PORT_FILE

            if port_file.is_file():
                lines = port_file.read_text(encoding='utf-8').splitlines()

                if lines and lines[0].strip().isdigit():
                    ws_path = lines[1].strip() if len(lines) > 1 else '/devtools/browser'
                    return int(lines[0].strip()), ws_path

            if wait_for_cancellation(_PORT_POLL_SECONDS):
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

        message = f'the browser did not open DevTools within {BROWSER_CONNECT_TIMEOUT_SECONDS}s'
        raise BrowserConnectionError(message)

    def _terminate_process(self, process: subprocess.Popen) -> None:
        _signal_process(process, signal.SIGTERM, process.terminate)

        try:
            process.wait(timeout=_KILL_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        else:
            return

        _signal_process(process, signal.SIGKILL, process.kill)

        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            process.wait(timeout=_KILL_WAIT_SECONDS)

    def _shutdown(self) -> None:
        client = self._client
        process = self._process
        profile_directory = self._profile_directory

        self._client = None
        self._process = None
        self._target_id = None
        self._session_id = None
        self._profile_directory = None

        if client is not None:
            with contextlib.suppress(Exception):
                client.close()

        if process is not None and process.poll() is None:
            self._terminate_process(process)

        if profile_directory is not None:
            shutil.rmtree(profile_directory, ignore_errors=True)


browser_session = BrowserSession()
atexit.register(browser_session.close)
