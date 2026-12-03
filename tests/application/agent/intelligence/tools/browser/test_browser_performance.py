import base64
import hashlib
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.cdp import (
    BrowserConnectionError,
    BrowserError,
    DevToolsClient,
)
from dandy.application.agent.intelligence.tools.browser.discovery import (
    BrowserExecutable,
    find_browser_executable,
)
from dandy.application.agent.intelligence.tools.browser.page import PageActions
from dandy.application.agent.intelligence.tools.browser.session import BrowserSession
from dandy.application.agent.intelligence.tools.browser.websocket import (
    _MAX_MESSAGE_BYTES,
    _WEBSOCKET_GUID,
    WebSocketConnection,
    WebSocketError,
    WebSocketTimeoutError,
    _mask_payload,
)
from dandy.application.agent.session import session


class _FakeSocket:
    def __init__(self, chunks: list[bytes | BaseException]) -> None:
        self._chunks = list(chunks)
        self.closed = False
        self.timeouts: list[float | None] = []

    def recv(self, size: int) -> bytes:
        if not self._chunks:
            return b''
        item = self._chunks.pop(0)
        if isinstance(item, BaseException):
            raise item
        if len(item) > size:
            self._chunks.insert(0, item[size:])
            return item[:size]
        return item

    def sendall(self, _data: bytes) -> None:
        pass

    def settimeout(self, timeout: float | None) -> None:
        self.timeouts.append(timeout)

    def close(self) -> None:
        self.closed = True


class TestBrowserPerformanceAndReliability(TestCase):
    def test_mask_payload_matches_reference_across_sizes(self) -> None:
        mask_key = b'\x12\x34\x56\x78'
        for size in (0, 1, 3, 4, 17, 65535, 65536, 65539, 140_000):
            payload = bytes((i * 31) % 256 for i in range(size))
            expected = bytes(byte ^ mask_key[i % 4] for i, byte in enumerate(payload))
            self.assertEqual(_mask_payload(payload, mask_key), expected)

    def test_websocket_preserves_frame_bytes_coalesced_with_handshake(self) -> None:
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(('127.0.0.1', 0))
        port = server_sock.getsockname()[1]
        server_sock.listen(1)

        def serve() -> None:
            conn, _ = server_sock.accept()
            try:
                request = conn.recv(4096).decode('latin-1')
                ws_key = ''
                for line in request.split('\r\n'):
                    if line.lower().startswith('sec-websocket-key:'):
                        ws_key = line.split(':', 1)[1].strip()
                accept = base64.b64encode(
                    hashlib.sha1(
                        f'{ws_key}{_WEBSOCKET_GUID}'.encode('ascii'), usedforsecurity=False
                    ).digest()
                ).decode('ascii')
                payload = b'coalesced-hello'
                frame = bytes([0x81, len(payload)]) + payload
                handshake = (
                    'HTTP/1.1 101 Switching Protocols\r\n'
                    'Upgrade: websocket\r\n'
                    'Connection: Upgrade\r\n'
                    f'Sec-WebSocket-Accept: {accept}\r\n\r\n'
                ).encode('ascii')
                # Send HTTP 101 + first WebSocket frame in one TCP write.
                conn.sendall(handshake + frame)
            finally:
                conn.close()
                server_sock.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()

        ws = WebSocketConnection.connect(f'ws://127.0.0.1:{port}/devtools', timeout_seconds=5)
        try:
            self.assertEqual(ws.receive_text(deadline=time.monotonic() + 5), 'coalesced-hello')
        finally:
            ws.close()
            thread.join(timeout=2)

    def test_websocket_expired_deadline_raises_timeout_without_nonblocking_zero(self) -> None:
        fake_sock = _FakeSocket([b'never-read'])
        ws = WebSocketConnection(fake_sock)

        with self.assertRaises(WebSocketTimeoutError):
            ws._ensure_buffered(2, deadline=time.monotonic() - 1.0)

        self.assertFalse(fake_sock.closed)
        self.assertNotIn(0.0, fake_sock.timeouts)

    def test_websocket_preserves_partial_frame_across_timeout_without_desync(self) -> None:
        payload = b'hello-world'
        frame = bytes([0x81, len(payload)]) + payload
        # Split the frame across a socket timeout between header and body.
        fake_sock = _FakeSocket([frame[:4], TimeoutError('timed out'), frame[4:]])
        ws = WebSocketConnection(fake_sock)

        with self.assertRaises(WebSocketTimeoutError):
            ws.receive_text(deadline=time.monotonic() + 5.0)

        self.assertFalse(ws.is_closed)
        self.assertEqual(ws.receive_text(deadline=time.monotonic() + 5.0), 'hello-world')

    def test_websocket_rejects_oversized_frame_header(self) -> None:
        oversized_header = bytes([0x81, 127]) + struct.pack('>Q', _MAX_MESSAGE_BYTES + 1)
        fake_sock = _FakeSocket([oversized_header])
        ws = WebSocketConnection(fake_sock)

        with self.assertRaises(WebSocketError):
            ws._read_frame()

        self.assertTrue(fake_sock.closed)

    def test_cdp_discards_late_replies_for_untracked_command_ids(self) -> None:
        messages = iter(
            [
                json.dumps({'id': 999, 'result': {'stale': True}}),
                json.dumps({'id': 0, 'result': {'ok': True}}),
            ]
        )

        class _FakeWs:
            is_closed = False

            def send_text(self, _text: str) -> None:
                pass

            def receive_text(self, deadline=None) -> str:
                return next(messages)

            def close(self) -> None:
                self.is_closed = True

        client = DevToolsClient(_FakeWs())
        result = client.send_command('Page.getNavigationHistory')

        self.assertEqual(result, {'ok': True})
        self.assertEqual(client._responses, {})
        self.assertEqual(client._failures, {})
        self.assertEqual(client._pending_ids, set())

        client.close()
        self.assertTrue(client.is_closed)

    def test_page_actions_navigate_sleeps_between_ready_state_polls_and_skips_library(self) -> None:
        states = iter(['loading', 'complete'])

        class _FakeClient:
            def __init__(self) -> None:
                self.commands: list[tuple[str, dict]] = []

            def send_command(self, method: str, params=None, timeout_seconds=None) -> dict:
                self.commands.append((method, params or {}))
                if method == 'Runtime.evaluate':
                    expr = (params or {}).get('expression', '')
                    if 'document.readyState' in expr:
                        return {'result': {'value': next(states)}}
                    return {'result': {'value': {'url': 'https://x', 'title': 't', 'elements': []}}}
                return {}

        client = _FakeClient()
        page = PageActions(client)

        with mock.patch(
            'dandy.application.agent.intelligence.tools.browser.page.time.sleep'
        ) as mock_sleep:
            page.navigate('https://example.com')

        # Must have slept at least once between 'loading' and 'complete', plus settle sleep.
        self.assertGreaterEqual(mock_sleep.call_count, 2)

        ready_state_expressions = [
            params['expression']
            for method, params in client.commands
            if method == 'Runtime.evaluate'
            and 'document.readyState' in params.get('expression', '')
        ]
        self.assertEqual(len(ready_state_expressions), 2)
        for expr in ready_state_expressions:
            self.assertNotIn('window.__dandy', expr)

    def test_browser_session_cleans_up_process_and_profile_when_start_fails(self) -> None:
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        original_base = session.project_base_path
        session.project_base_path = Path(temp_dir.name)
        self.addCleanup(setattr, session, 'project_base_path', original_base)

        created_profiles: list[Path] = []

        class _FakeProc:
            def __init__(self) -> None:
                self.alive = True
                self.terminated = False

            def poll(self):
                return None if self.alive else 0

            def terminate(self) -> None:
                self.terminated = True
                self.alive = False

            def wait(self, timeout=None) -> int:
                return 0

        fake_proc = _FakeProc()

        def launcher(_exe, profile_dir: Path, _headed: bool):
            created_profiles.append(profile_dir)
            return fake_proc

        browser_sess = BrowserSession(launcher=launcher)
        with (
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.session.find_browser_executable',
                return_value=BrowserExecutable(Path('/bin/true'), 'fake'),
            ),
            mock.patch.object(
                BrowserSession, '_read_devtools_port', return_value=(1234, '/devtools/browser')
            ),
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.session.http_get_json',
                side_effect=BrowserConnectionError('endpoint failed'),
            ),
        ):
            with self.assertRaises(BrowserError):
                browser_sess.ensure()

        self.assertTrue(fake_proc.terminated)
        self.assertFalse(browser_sess.is_running)
        self.assertEqual(len(created_profiles), 1)
        self.assertFalse(created_profiles[0].exists())

    def test_browser_session_never_killpgs_host_process_group(self) -> None:
        if os.name != 'posix':
            self.skipTest('POSIX process group guard')

        class _SamePgrpProc:
            def __init__(self) -> None:
                self.pid = 999999
                self.terminated = False

            def poll(self):
                return None

            def terminate(self) -> None:
                self.terminated = True

            def kill(self) -> None:
                pass

            def wait(self, timeout=None) -> int:
                return 0

        proc = _SamePgrpProc()
        with (
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.session.os.getpgid',
                return_value=os.getpgrp(),
            ),
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.session.os.killpg'
            ) as mock_killpg,
        ):
            BrowserSession()._terminate_process(proc)

        mock_killpg.assert_not_called()
        self.assertTrue(proc.terminated)

    def test_find_browser_executable_short_circuits_path_scan(self) -> None:
        temp_dir = TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        fake_chrome = Path(temp_dir.name) / 'google-chrome'
        fake_chrome.write_text('#!/bin/sh\n')
        fake_chrome.chmod(0o755)

        which_calls: list[str] = []

        def fake_which(name: str) -> str | None:
            which_calls.append(name)
            return str(fake_chrome) if name == 'google-chrome' else None

        with (
            mock.patch.dict(os.environ, {'DANDY_BROWSER_PATH': ''}),
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.discovery.shutil.which',
                side_effect=fake_which,
            ),
        ):
            found = find_browser_executable()

        self.assertIsNotNone(found)
        self.assertEqual(which_calls, ['google-chrome'])
