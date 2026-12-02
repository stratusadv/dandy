import base64
import contextlib
import hashlib
import os
import socket
import struct
import time
from urllib.parse import urlparse

from dandy.shared.exceptions import DandyExternalError

# The RFC 6455 magic GUID every handshake hashes with the client key.
_WEBSOCKET_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

_HTTP_HANDSHAKE_END = b'\r\n\r\n'
_MAX_HANDSHAKE_BYTES = 65536

_OPCODE_CONTINUATION = 0x0
_OPCODE_TEXT = 0x1
_OPCODE_BINARY = 0x2
_OPCODE_CLOSE = 0x8
_OPCODE_PING = 0x9
_OPCODE_PONG = 0xA

_MAX_IMMEDIATE_PAYLOAD_LENGTH = 125
_NORMAL_CLOSE_CODE = b'\x03\xe8'


class WebSocketError(DandyExternalError):
    """Raised when the WebSocket handshake or transport fails."""


class WebSocketTimeoutError(WebSocketError):
    """Raised when a read did not complete before its deadline."""


class WebSocketConnection:
    """A minimal RFC 6455 client speaking text frames over a stdlib socket.

    Deliberately small: it only needs to carry DevTools JSON messages over the
    loopback, so it implements the handshake, fragmented text/binary frames,
    the client-side masking every client frame must carry, ping/pong replies,
    and the close handshake. TLS (wss) and extensions are out of scope.
    """

    def __init__(self, sock: socket.socket) -> None:
        self._socket = sock
        self._closed = False

    @classmethod
    def connect(cls, url: str, timeout_seconds: float | None = None) -> 'WebSocketConnection':
        parsed = urlparse(url)

        if parsed.scheme != 'ws':
            message = f'Unsupported WebSocket scheme "{parsed.scheme}" (only ws:// is supported)'
            raise WebSocketError(message)

        host = parsed.hostname or ''
        port = parsed.port or 80
        path = parsed.path or '/'

        if parsed.query:
            path = f'{path}?{parsed.query}'

        try:
            sock = socket.create_connection((host, port), timeout=timeout_seconds)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        except OSError as error:
            message = f'WebSocket connection to {url} failed: {error}'
            raise WebSocketError(message) from error

        try:
            key = base64.b64encode(os.urandom(16)).decode('ascii')
            request_headers = {
                'Host': f'{host}:{port}',
                'Upgrade': 'websocket',
                'Connection': 'Upgrade',
                'Sec-WebSocket-Key': key,
                'Sec-WebSocket-Version': '13',
            }
            header_lines = '\r\n'.join(
                f'{name}: {value}' for name, value in request_headers.items()
            )
            sock.sendall(f'GET {path} HTTP/1.1\r\n{header_lines}\r\n\r\n'.encode('ascii'))

            handshake_head = cls._read_handshake_head(sock)
            cls._validate_handshake(key, handshake_head)

        except WebSocketError:
            sock.close()
            raise

        return cls(sock)

    @staticmethod
    def _read_handshake_head(sock: socket.socket) -> bytes:
        chunks: list[bytes] = []
        total_bytes = 0

        while _HTTP_HANDSHAKE_END not in b''.join(chunks):
            if total_bytes >= _MAX_HANDSHAKE_BYTES:
                message = 'WebSocket handshake response was unreasonably large'
                raise WebSocketError(message)

            try:
                chunk = sock.recv(4096)

            except OSError as error:
                message = f'WebSocket handshake failed: {error}'
                raise WebSocketError(message) from error

            if not chunk:
                message = 'WebSocket handshake closed without a response'
                raise WebSocketError(message)

            chunks.append(chunk)
            total_bytes += len(chunk)

        return b''.join(chunks).split(_HTTP_HANDSHAKE_END, maxsplit=1)[0]

    @staticmethod
    def _validate_handshake(key: str, handshake_head: bytes) -> None:
        text = handshake_head.decode('latin-1')
        status_line, _, header_text = text.partition('\r\n')

        if ' 101 ' not in f'{status_line} ':
            message = f'WebSocket handshake failed: {status_line}'
            raise WebSocketError(message)

        # SHA-1 here is the fixed RFC 6455 handshake digest, not a security hash.
        expected_accept = base64.b64encode(
            hashlib.sha1(f'{key}{_WEBSOCKET_GUID}'.encode('ascii'), usedforsecurity=False).digest()
        ).decode('ascii')

        received_accept = ''

        for line in header_text.split('\r\n'):
            name, _, value = line.partition(':')

            if name.strip().lower() == 'sec-websocket-accept':
                received_accept = value.strip()

        if received_accept != expected_accept:
            message = 'WebSocket handshake returned an invalid Sec-WebSocket-Accept'
            raise WebSocketError(message)

    @property
    def is_closed(self) -> bool:
        return self._closed

    def send_text(self, text: str) -> None:
        self._send_frame(_OPCODE_TEXT, text.encode('utf-8'))

    def receive_text(self, deadline: float | None = None) -> str:
        """Read one complete text message, optionally giving up at a monotonic deadline.

        The socket timeout only ever expires between chunks, so a partial
        frame is never abandoned and every read resumes exactly where it
        stopped. A deadline breach raises `WebSocketTimeoutError`; a closed or
        broken connection raises `WebSocketError`.
        """
        payload_parts: list[bytes] = []
        stream_open = False

        try:
            self._socket.settimeout(None)

        except OSError as error:
            message = f'WebSocket timeout could not be cleared: {error}'
            raise WebSocketError(message) from error

        while True:
            fin, opcode, payload = self._read_frame(deadline)

            if opcode == _OPCODE_CLOSE:
                self._close_with(_OPCODE_CLOSE, payload[:2] if len(payload) >= 2 else b'')
                message = 'WebSocket connection closed by peer'
                raise WebSocketError(message)

            if opcode == _OPCODE_PING:
                self._send_frame(_OPCODE_PONG, payload)
                continue

            if opcode == _OPCODE_PONG:
                continue

            if opcode in (_OPCODE_TEXT, _OPCODE_BINARY):
                stream_open = True
                payload_parts = [payload]

            elif opcode == _OPCODE_CONTINUATION and stream_open:
                payload_parts.append(payload)

            else:
                message = f'Unexpected WebSocket opcode {opcode}'
                raise WebSocketError(message)

            if fin:
                return b''.join(payload_parts).decode('utf-8')

    def close(self) -> None:
        if self._closed:
            return

        self._close_with(_OPCODE_CLOSE, _NORMAL_CLOSE_CODE)

    def _close_with(self, opcode: int, payload: bytes) -> None:
        self._closed = True

        try:
            self._send_frame(opcode, payload)

        except WebSocketError:
            pass

        finally:
            self._socket.close()

    def _close_silently(self) -> None:
        """Mark closed and drop the socket without the close handshake."""
        self._closed = True

        with contextlib.suppress(OSError):
            self._socket.close()

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        header = bytes([0x80 | opcode])
        length = len(payload)

        if length <= _MAX_IMMEDIATE_PAYLOAD_LENGTH:
            header += bytes([length])
        elif length <= 0xFFFF:
            header += bytes([126]) + struct.pack('>H', length)
        else:
            header += bytes([127]) + struct.pack('>Q', length)

        mask_key = os.urandom(4)
        header = bytes([header[0], header[1] | 0x80]) + header[2:] + mask_key
        masked_payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

        try:
            self._socket.sendall(header + masked_payload)

        except OSError as error:
            self._closed = True
            message = f'WebSocket send failed: {error}'
            raise WebSocketError(message) from error

    def _read_frame(self, deadline: float | None = None) -> tuple[bool, int, bytes]:
        first_two_bytes = self._read_exactly(2, deadline)

        fin = bool(first_two_bytes[0] & 0x80)
        opcode = first_two_bytes[0] & 0x0F
        is_masked = bool(first_two_bytes[1] & 0x80)
        length = first_two_bytes[1] & 0x7F

        if length == 126:
            length = int.from_bytes(self._read_exactly(2, deadline), 'big')
        elif length == 127:
            length = int.from_bytes(self._read_exactly(8, deadline), 'big')

        mask_key = self._read_exactly(4, deadline) if is_masked else b''
        payload = self._read_exactly(length, deadline) if length else b''

        if mask_key:
            payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

        return fin, opcode, payload

    def _read_exactly(self, byte_count: int, deadline: float | None = None) -> bytes:
        chunks: list[bytes] = []
        remaining = byte_count

        while remaining:
            try:
                if deadline is not None:
                    self._socket.settimeout(max(deadline - time.monotonic(), 0.0))

                chunk = self._socket.recv(min(remaining, 65536))

            except TimeoutError as error:
                message = 'WebSocket read timed out'
                raise WebSocketTimeoutError(message) from error

            except OSError as error:
                self._close_silently()
                message = f'WebSocket read failed: {error}'
                raise WebSocketError(message) from error

            if not chunk:
                self._close_silently()
                message = 'WebSocket connection closed by peer'
                raise WebSocketError(message)

            chunks.append(chunk)
            remaining -= len(chunk)

        return b''.join(chunks)
