import time
from unittest import TestCase

from dandy.application.agent.intelligence.tools.browser.websocket import (
    WebSocketConnection,
    WebSocketError,
    WebSocketTimeoutError,
)
from tests.application.agent.intelligence.tools.browser.intelligence.websocket_server import (
    FakeWebSocketServer,
    _fin_frame,
)


class _FailingSendSocket:
    def __init__(self) -> None:
        self.closed = False
        self.timeouts: list[float | None] = []

    def settimeout(self, timeout: float | None) -> None:
        self.timeouts.append(timeout)

    def sendall(self, _data: bytes) -> None:
        msg = 'broken pipe'
        raise OSError(msg)

    def close(self) -> None:
        self.closed = True


class _InvalidUtf8Socket:
    def __init__(self, frame: bytes) -> None:
        self._data = frame
        self.closed = False

    def settimeout(self, _timeout: float | None) -> None:
        pass

    def recv(self, size: int) -> bytes:
        chunk, self._data = self._data[:size], self._data[size:]
        return chunk

    def close(self) -> None:
        self.closed = True


class TestWebSocketTransport(TestCase):
    def start_server(self, handler, accept_override=None) -> FakeWebSocketServer:
        server = FakeWebSocketServer(handler, accept_override=accept_override)
        server.start()
        self.addCleanup(server.stop)
        return server

    def connect(self, server) -> WebSocketConnection:
        connection = WebSocketConnection.connect(server.url, timeout_seconds=5)
        self.addCleanup(connection.close)
        return connection

    def test_handshake_and_text_round_trip(self) -> None:
        def handler(connection) -> None:
            request = connection.read_request()
            self.assertTrue(request[0], 'client text frames are finished frames')
            connection.send_text('hello back')

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text('ping me')

        self.assertEqual(connection.receive_text(), 'hello back')
        self.assertEqual(server.received, ['ping me'])

    def test_client_frames_are_masked_on_the_wire(self) -> None:
        cleartext = 'SECRETTEXT-PLAINTEXT-CHECK'
        observed = {}

        def handler(connection) -> None:
            header_byte, raw_payload, mask_key = connection.read_raw_head()
            observed['masked_flag'] = bool(header_byte & 0x80)
            observed['raw'] = raw_payload
            observed['unmasked'] = bytes(
                byte ^ mask_key[index % 4] for index, byte in enumerate(raw_payload)
            )
            connection.send_text('ok')

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text(cleartext)
        connection.receive_text()

        self.assertTrue(observed['masked_flag'], 'client frames must set the mask bit')
        self.assertNotEqual(observed['raw'], cleartext.encode())
        self.assertNotIn(cleartext.encode(), observed['raw'])
        self.assertEqual(observed['unmasked'], cleartext.encode())

    def test_payload_length_encodings_7bit_16bit_and_64bit(self) -> None:
        sizes = [5, 200, 70_000]
        received = {}

        def handler(connection) -> None:
            for size in sizes:
                _, _, payload = connection.read_request()
                received[size] = payload
            connection.send_text('done')

        server = self.start_server(handler)
        connection = self.connect(server)

        for size in sizes:
            connection.send_text('x' * size)

        self.assertEqual(connection.receive_text(), 'done')

        for size in sizes:
            self.assertEqual(len(received[size]), size)

    def test_large_server_payload_reaches_the_client_intact(self) -> None:
        def handler(connection) -> None:
            connection.read_request()
            connection.send_text('y' * 40_000)

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text('give me a lot')

        self.assertEqual(connection.receive_text(), 'y' * 40_000)

    def test_fragmented_server_message_is_reassembled(self) -> None:
        def handler(connection) -> None:
            connection.read_request()
            # The continuation frames carry FIN=False until the last one, the
            # way a real fragmented message looks on the wire.
            connection.send_fragments(['part one ', 'part two ', 'part three'])

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text('fragment please')

        self.assertEqual(connection.receive_text(), 'part one part two part three')

    def test_timeout_between_fragments_resumes_cleanly(self) -> None:
        def handler(connection) -> None:
            connection.read_request()
            connection.send_raw(_fin_frame(False, 0x1, b'first-half '))
            time.sleep(0.25)
            connection.send_raw(_fin_frame(True, 0x0, b'second-half'))

        server = self.start_server(handler)
        connection = self.connect(server)
        connection.send_text('split across timeout')

        with self.assertRaises(WebSocketTimeoutError):
            connection.receive_text(deadline=time.monotonic() + 0.08)

        self.assertFalse(connection.is_closed)
        self.assertEqual(
            connection.receive_text(deadline=time.monotonic() + 2.0), 'first-half second-half'
        )

    def test_send_failure_clears_timeout_and_closes_socket(self) -> None:
        fake_sock = _FailingSendSocket()
        connection = WebSocketConnection(fake_sock)

        with self.assertRaises(WebSocketError):
            connection.send_text('hello')

        self.assertEqual(fake_sock.timeouts, [None])
        self.assertTrue(fake_sock.closed)
        self.assertTrue(connection.is_closed)

    def test_invalid_utf8_payload_raises_web_socket_error(self) -> None:
        bad_frame = bytes([0x81, 2]) + b'\xff\xfe'
        connection = WebSocketConnection(_InvalidUtf8Socket(bad_frame))

        with self.assertRaises(WebSocketError):
            connection.receive_text()

    def test_each_finished_frame_is_its_own_message(self) -> None:
        def handler(connection) -> None:
            connection.read_request()
            connection.send_text('first')
            connection.send_text('second')

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text('separate please')

        self.assertEqual(connection.receive_text(), 'first')
        self.assertEqual(connection.receive_text(), 'second')

    def test_ping_is_answered_with_pong_and_does_not_surface(self) -> None:
        pong_frames = []

        def handler(connection) -> None:
            connection.read_request()
            connection.send_ping(b'are you there')
            pong_frames.append(connection.read_request())
            connection.send_text('after the ping')

        server = self.start_server(handler)
        connection = self.connect(server)

        connection.send_text('start')

        self.assertEqual(connection.receive_text(), 'after the ping')
        self.assertEqual(pong_frames, [(True, 0xA, b'are you there')])

    def test_server_close_raises_and_marks_closed(self) -> None:
        started = False

        def handler(connection) -> None:
            nonlocal started
            connection.read_request()
            started = True
            connection.send_close()

        server = self.start_server(handler)
        connection = self.connect(server)
        connection.send_text('close me')

        with self.assertRaises(WebSocketError):
            connection.receive_text()

        self.assertTrue(started)
        self.assertTrue(connection.is_closed)

    def test_connection_reset_raises_web_socket_error(self) -> None:
        def handler(connection) -> None:
            connection.read_request()
            connection.close()

        server = self.start_server(handler)
        connection = self.connect(server)
        connection.send_text('then vanish')

        with self.assertRaises(WebSocketError):
            connection.receive_text()

    def test_deadline_passes_while_idle_then_raises_timeout(self) -> None:
        started_sending = False

        def handler(connection) -> None:
            nonlocal started_sending
            connection.read_request()
            time.sleep(0.4)
            started_sending = True
            connection.send_text('late')

        server = self.start_server(handler)
        connection = self.connect(server)
        connection.send_text('slow please')

        with self.assertRaises(WebSocketTimeoutError):
            connection.receive_text(deadline=time.monotonic() + 0.1)

        self.assertFalse(started_sending)

        # The abandoned read resumes exactly where it stopped.
        self.assertEqual(connection.receive_text(), 'late')

    def test_bad_scheme_is_rejected_before_any_socket(self) -> None:
        with self.assertRaises(WebSocketError):
            WebSocketConnection.connect('http://127.0.0.1:1/nope')

    def test_wrong_accept_key_fails_the_handshake(self) -> None:
        def handler(connection) -> None:
            connection.read_request()

        server = self.start_server(handler, accept_override='not-the-right-accept-value')

        with self.assertRaises(WebSocketError):
            WebSocketConnection.connect(server.url, timeout_seconds=5)
