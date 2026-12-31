import gc
import json
import threading
from http.cookiejar import Cookie
from unittest import TestCase, mock
from urllib.request import Request

import requests

from dandy.infrastructure.http.intel import HttpRequestIntel, HttpResponseIntel
from dandy.infrastructure.http.session import _close_all_http_sessions, _get_http_session
from dandy.infrastructure.http.url import Url
from dandy.shared.settings import settings


def requests_response(
    status_code: int = 200, reason: str = 'OK', text: str = '{}'
) -> mock.MagicMock:
    fake_response = mock.MagicMock()
    fake_response.status_code = status_code
    fake_response.reason = reason
    fake_response.text = text
    fake_response.json.return_value = {}
    return fake_response


class TestHttpRequestIntel(TestCase):
    def test_json_str_serializes_json_data(self) -> None:
        request_intel = HttpRequestIntel(
            method='POST', url='https://example.com', json_data={'a': 1}
        )

        self.assertEqual(request_intel.json_str, '{"a": 1}')

    def test_generate_headers_adds_bearer_token(self) -> None:
        request_intel = HttpRequestIntel(
            method='POST',
            url='https://example.com',
            bearer_token='secret',  # noqa: S106 - a fake bearer token, not a credential
        )

        self.assertEqual(request_intel.headers, {'Authorization': 'Bearer secret'})

    def test_generate_headers_merges_with_existing_headers(self) -> None:
        request_intel = HttpRequestIntel(
            method='POST',
            url='https://example.com',
            headers={'X-Custom': 'value'},
            bearer_token='secret',  # noqa: S106 - a fake bearer token, not a credential
        )

        self.assertEqual(
            request_intel.headers, {'X-Custom': 'value', 'Authorization': 'Bearer secret'}
        )

    def test_no_bearer_token_leaves_headers_none(self) -> None:
        request_intel = HttpRequestIntel(method='POST', url='https://example.com')

        self.assertIsNone(request_intel.headers)

    def test_as_requests_request_with_string_url(self) -> None:
        request_intel = HttpRequestIntel(
            method='POST',
            url='https://example.com/v1/test',
            params={'page': '1'},
            json_data={'a': 1},
        )

        request = request_intel.as_requests_request()

        self.assertEqual(request.method, 'POST')
        self.assertEqual(request.url, 'https://example.com/v1/test')
        self.assertEqual(request.params, {'page': '1'})
        self.assertEqual(request.json, {'a': 1})

    def test_as_requests_request_converts_url_object_to_str_without_mutating(self) -> None:
        url = Url(host='https://example.com', path_parameters=['v1', 'test'])
        request_intel = HttpRequestIntel(method='GET', url=url)

        request = request_intel.as_requests_request()

        self.assertEqual(request.url, url.to_str())
        self.assertIs(request_intel.url, url)

    @mock.patch.object(requests.Session, 'request')
    def test_to_http_response_intel_uses_the_paired_connection_timeout(
        self, mock_request: mock.MagicMock
    ) -> None:
        fake_response = requests_response()
        mock_request.return_value = fake_response
        request_intel = HttpRequestIntel(method='POST', url='https://example.com/v1/test')

        with (
            mock.patch.object(settings, 'HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS', new=10),
            mock.patch.object(settings, 'HTTP_CONNECTION_TIMEOUT_SECONDS', new=300),
        ):
            response_intel = request_intel.to_http_response_intel()

        self.assertEqual(mock_request.call_args.kwargs['timeout'], (10, 300))
        self.assertEqual(response_intel.status_code, 200)
        fake_response.close.assert_called_once()

    def test_http_session_is_reused_on_same_thread_and_rejects_cookies(self) -> None:
        http_session = _get_http_session()
        self.assertIs(http_session, _get_http_session())

        cookie = Cookie(
            version=0,
            name='sid',
            value='secret',
            port=None,
            port_specified=False,
            domain='example.com',
            domain_specified=False,
            domain_initial_dot=False,
            path='/',
            path_specified=True,
            secure=False,
            expires=None,
            discard=True,
            comment=None,
            comment_url=None,
            rest={},
            rfc2109=False,
        )
        policy = http_session.cookies.get_policy()
        self.assertFalse(policy.set_ok(cookie, Request('https://example.com')))

    def test_short_lived_thread_closes_its_session_on_exit(self) -> None:
        closed_sessions: list[requests.Session] = []
        original_close = requests.Session.close

        def spy_close(self_session: requests.Session) -> None:
            closed_sessions.append(self_session)
            original_close(self_session)

        worker_session_ids: list[int] = []

        def worker() -> None:
            session = _get_http_session()
            worker_session_ids.append(id(session))

        with mock.patch.object(requests.Session, 'close', spy_close):
            thread = threading.Thread(target=worker)
            thread.start()
            thread.join(timeout=5.0)
            gc.collect()

        self.assertEqual(len(worker_session_ids), 1)
        self.assertIn(worker_session_ids[0], [id(s) for s in closed_sessions])

    def test_close_all_http_sessions_refreshes_session_for_live_threads(self) -> None:
        first_session = _get_http_session()

        _close_all_http_sessions()

        second_session = _get_http_session()
        self.assertIsNot(first_session, second_session)


class TestHttpResponseIntelJsonStr(TestCase):
    def test_json_str_returns_text(self) -> None:
        response_intel = HttpResponseIntel(status_code=200, text='{"a": 1}')

        self.assertEqual(response_intel.json_str, '{"a": 1}')

    def test_json_str_serializes_json_data_lazily_when_text_absent(self) -> None:
        response_intel = HttpResponseIntel(status_code=200, json_data={'a': 1})

        self.assertIsNone(response_intel.text)
        self.assertEqual(json.loads(response_intel.json_str), {'a': 1})


def streamed_response(lines: list[str], status_code: int = 200) -> mock.MagicMock:
    fake_response = mock.MagicMock()
    fake_response.status_code = status_code
    fake_response.reason = 'OK'
    fake_response.ok = status_code < 400
    fake_response.iter_lines.return_value = iter(lines)
    fake_response.text = '{"error": "boom"}'
    fake_response.json.return_value = {'error': 'boom'}
    return fake_response


class TestHttpRequestIntelStreaming(TestCase):
    def make_request_intel(self, stream: bool = True) -> HttpRequestIntel:
        return HttpRequestIntel(
            method='POST', url='https://example.com/v1/chat/completions', stream=stream
        )

    @mock.patch.object(requests.Session, 'request')
    def test_the_stream_flag_reaches_requests_and_the_body_is_assembled(
        self, mock_request: mock.MagicMock
    ) -> None:
        mock_request.return_value = streamed_response(
            ['data: {"choices": [{"index": 0, "delta": {"content": "pong"}}]}', 'data: [DONE]']
        )

        response_intel = self.make_request_intel().to_http_response_intel()

        self.assertTrue(mock_request.call_args.kwargs['stream'])
        self.assertEqual(response_intel.status_code, 200)
        self.assertEqual(response_intel.reason, 'OK')
        self.assertEqual(response_intel.json_data['choices'][0]['message']['content'], 'pong')
        self.assertIsNone(response_intel.text)
        self.assertEqual(json.loads(response_intel.json_str), response_intel.json_data)
        mock_request.return_value.close.assert_called_once()

    @mock.patch.object(requests.Session, 'request')
    def test_a_non_streamed_request_does_not_ask_for_a_stream(
        self, mock_request: mock.MagicMock
    ) -> None:
        mock_request.return_value = requests_response()

        self.make_request_intel(stream=False).to_http_response_intel()

        self.assertNotIn('stream', mock_request.call_args.kwargs)

    @mock.patch.object(requests.Session, 'request')
    def test_a_failed_streamed_status_keeps_the_real_error_body(
        self, mock_request: mock.MagicMock
    ) -> None:
        fake_response = streamed_response([], status_code=503)
        mock_request.return_value = fake_response

        response_intel = self.make_request_intel().to_http_response_intel()

        self.assertEqual(response_intel.status_code, 503)
        self.assertEqual(response_intel.json_data, {'error': 'boom'})
        fake_response.iter_lines.assert_not_called()

    @mock.patch.object(requests.Session, 'request')
    def test_a_broken_stream_propagates_so_the_connector_can_retry(
        self, mock_request: mock.MagicMock
    ) -> None:
        fake_response = streamed_response([])
        fake_response.iter_lines.side_effect = requests.exceptions.ChunkedEncodingError('broken')
        mock_request.return_value = fake_response

        with self.assertRaises(requests.exceptions.ChunkedEncodingError):
            self.make_request_intel().to_http_response_intel()

        fake_response.close.assert_called_once()


class TestHttpSessionKeepaliveAndWakeRecovery(TestCase):
    def test_http_session_enables_tcp_keepalive_socket_options(self) -> None:
        import socket

        from dandy.infrastructure.http.session import (
            _KeepAliveHTTPAdapter,
            build_keepalive_socket_options,
        )

        options = build_keepalive_socket_options()
        self.assertIn((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), options)

        _close_all_http_sessions()
        session = _get_http_session()
        adapter = session.get_adapter('https://example.com')
        self.assertIsInstance(adapter, _KeepAliveHTTPAdapter)

    def test_notify_system_wake_unblocks_hanging_request_and_retries(self) -> None:
        import socket
        import time

        from dandy.infrastructure.http.connector import HttpConnector
        from dandy.infrastructure.http.session import notify_system_wake

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        port = server.getsockname()[1]
        server.listen(4)

        first_accepted = threading.Event()
        accepted_sockets: list[socket.socket] = []
        attempts = [0]

        def serve() -> None:
            for _ in range(2):
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                accepted_sockets.append(conn)
                attempts[0] += 1
                try:
                    conn.recv(4096)
                except OSError:
                    return
                if attempts[0] == 1:
                    first_accepted.set()
                    time.sleep(2.0)
                else:
                    body = b'{"ok": true}'
                    conn.sendall(
                        b'HTTP/1.1 200 OK\r\n'
                        b'Content-Type: application/json\r\n'
                        + f'Content-Length: {len(body)}\r\n'.encode()
                        + b'Connection: close\r\n\r\n'
                        + body
                    )
                    conn.close()

        server_thread = threading.Thread(target=serve, daemon=True)
        server_thread.start()

        try:
            request = HttpRequestIntel(method='GET', url=f'http://127.0.0.1:{port}/wake')
            result_box: list[HttpResponseIntel] = []
            error_box: list[BaseException] = []

            def run_request() -> None:
                try:
                    with mock.patch(
                        'dandy.infrastructure.http.connector.retry_backoff_seconds', return_value=0
                    ):
                        result_box.append(HttpConnector.request_to_response(request))
                except BaseException as error:
                    error_box.append(error)

            started = time.monotonic()
            worker = threading.Thread(target=run_request, daemon=True)
            worker.start()

            self.assertTrue(first_accepted.wait(timeout=3.0))
            interrupted = notify_system_wake()
            self.assertGreaterEqual(interrupted, 1)

            worker.join(timeout=5.0)
            elapsed = time.monotonic() - started
            self.assertFalse(worker.is_alive())
            self.assertEqual(error_box, [])
            self.assertEqual(len(result_box), 1)
            self.assertEqual(result_box[0].status_code, 200)
            self.assertEqual(result_box[0].json_data, {'ok': True})
            self.assertEqual(attempts[0], 2)
            self.assertLess(elapsed, 3.0)
        finally:
            for sock in accepted_sockets:
                sock.close()
            server.close()

    def test_notify_system_wake_aborts_mid_stream_and_retries_without_truncation(self) -> None:
        import socket
        import time

        from dandy.infrastructure.http.connector import HttpConnector
        from dandy.infrastructure.http.session import notify_system_wake

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        port = server.getsockname()[1]
        server.listen(4)

        partial_sent = threading.Event()
        accepted_sockets: list[socket.socket] = []
        attempts = [0]

        def serve() -> None:
            for _ in range(2):
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                accepted_sockets.append(conn)
                attempts[0] += 1
                try:
                    conn.recv(4096)
                except OSError:
                    return
                if attempts[0] == 1:
                    conn.sendall(
                        b'HTTP/1.1 200 OK\r\n'
                        b'Content-Type: text/event-stream\r\n'
                        b'Connection: close\r\n\r\n'
                        b'data: {"choices": [{"index": 0, "delta": {"content": "partial"}}]}\n\n'
                    )
                    partial_sent.set()
                    time.sleep(2.0)
                else:
                    conn.sendall(
                        b'HTTP/1.1 200 OK\r\n'
                        b'Content-Type: text/event-stream\r\n'
                        b'Connection: close\r\n\r\n'
                        b'data: {"choices": [{"index": 0, "delta": {"content": "complete"}}]}\n\n'
                        b'data: [DONE]\n\n'
                    )
                    conn.close()

        server_thread = threading.Thread(target=serve, daemon=True)
        server_thread.start()

        try:
            request = HttpRequestIntel(
                method='POST', url=f'http://127.0.0.1:{port}/stream', stream=True
            )
            result_box: list[HttpResponseIntel] = []
            error_box: list[BaseException] = []

            def run_request() -> None:
                try:
                    with mock.patch(
                        'dandy.infrastructure.http.connector.retry_backoff_seconds', return_value=0
                    ):
                        result_box.append(HttpConnector.request_to_response(request))
                except BaseException as error:
                    error_box.append(error)

            worker = threading.Thread(target=run_request, daemon=True)
            worker.start()

            self.assertTrue(partial_sent.wait(timeout=3.0))
            time.sleep(0.05)
            interrupted = notify_system_wake()
            self.assertGreaterEqual(interrupted, 1)

            worker.join(timeout=5.0)
            self.assertFalse(worker.is_alive())
            self.assertEqual(error_box, [])
            self.assertEqual(len(result_box), 1)
            self.assertEqual(
                result_box[0].json_data['choices'][0]['message']['content'], 'complete'
            )
            self.assertEqual(attempts[0], 2)
        finally:
            for sock in accepted_sockets:
                sock.close()
            server.close()
