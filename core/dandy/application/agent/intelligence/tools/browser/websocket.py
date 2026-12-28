import base64
import contextlib
import hashlib
import os
import socket
import struct
import time
from urllib.parse import urlparse

from dandy.application.agent.intelligence.tools.browser.exceptions import (
    WebSocketError,
    WebSocketTimeoutError,
)

_WEBSOCKET_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

_HTTP_HANDSHAKE_END = b'\r\n\r\n'
_MAX_HANDSHAKE_BYTES = 65536
_MAX_MESSAGE_BYTES = 64 * 1024 * 1024
_MASK_CHUNK_BYTES = 65536

_OPCODE_CONTINUATION = 0x0
_OPCODE_TEXT = 0x1
_OPCODE_BINARY = 0x2
_OPCODE_CLOSE = 0x8
_OPCODE_PING = 0x9
_OPCODE_PONG = 0xA

_MAX_IMMEDIATE_PAYLOAD_LENGTH = 125
_NORMAL_CLOSE_CODE = b'\x03\xe8'


def _mask_payload(payload: bytes, mask_key: bytes) -> bytes:
    """XOR `payload` with a 4-byte RFC 6455 mask key using chunked big-int bitwise ops."""
    length = len(payload)
    if not length:
        return b''

    if length <= _MASK_CHUNK_BYTES:
        repeated = (mask_key * ((length + 3) // 4))[:length]
        return (int.from_bytes(payload, 'big') ^ int.from_bytes(repeated, 'big')).to_bytes(
            length, 'big'
        )

    full_chunk_mask = int.from_bytes(mask_key * (_MASK_CHUNK_BYTES // 4), 'big')
    out = bytearray(length)
    view = memoryview(payload)

    for offset in range(0, length, _MASK_CHUNK_BYTES):
        chunk = view[offset : offset + _MASK_CHUNK_BYTES]
        chunk_len = len(chunk)
        if chunk_len == _MASK_CHUNK_BYTES:
            mask_int = full_chunk_mask
        else:
            repeated = (mask_key * ((chunk_len + 3) // 4))[:chunk_len]
            mask_int = int.from_bytes(repeated, 'big')

        out[offset : offset + chunk_len] = (int.from_bytes(chunk, 'big') ^ mask_int).to_bytes(
            chunk_len, 'big'
        )

    return bytes(out)


class WebSocketConnection:
    """A minimal RFC 6455 client speaking text frames over a stdlib socket.

    Deliberately small: it only needs to carry DevTools JSON messages over the
    loopback, so it implements the handshake, fragmented text/binary frames,
    the client-side masking every client frame must carry, ping/pong replies,
    and the close handshake. TLS (wss) and extensions are out of scope.
    """

    def __init__(self, sock: socket.socket, initial_buffer: bytes = b'') -> None:
        self._socket: socket.socket = sock
        self._closed: bool = False
        self._buffer: bytearray = bytearray(initial_buffer)
        self._fragment_parts: list[bytes] = []
        self._fragment_bytes: int = 0
        self._fragment_open: bool = False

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

        if any(char in host for char in ('\r', '\n', ' ', '\t')) or any(
            char in path for char in ('\r', '\n', ' ', '\t')
        ):
            message = 'WebSocket URL contains invalid control or whitespace characters'
            raise WebSocketError(message)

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

            handshake_head, trailing = cls._read_handshake_head(sock)
            cls._validate_handshake(key, handshake_head)

        except WebSocketError:
            sock.close()
            raise

        except OSError as error:
            sock.close()
            message = f'WebSocket handshake failed: {error}'
            raise WebSocketError(message) from error

        return cls(sock, initial_buffer=trailing)

    @staticmethod
    def _read_handshake_head(sock: socket.socket) -> tuple[bytes, bytes]:
        buffer = bytearray()

        while True:
            end_index = buffer.find(_HTTP_HANDSHAKE_END)
            if end_index != -1:
                head = bytes(buffer[:end_index])
                trailing = bytes(buffer[end_index + len(_HTTP_HANDSHAKE_END) :])
                return head, trailing

            if len(buffer) >= _MAX_HANDSHAKE_BYTES:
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

            buffer.extend(chunk)

    @staticmethod
    def _validate_handshake(key: str, handshake_head: bytes) -> None:
        text = handshake_head.decode('latin-1')
        status_line, _, header_text = text.partition('\r\n')

        parts = status_line.split(' ', 2)
        if len(parts) < 2 or not parts[0].startswith('HTTP/1.') or parts[1] != '101':
            message = f'WebSocket handshake failed: {status_line}'
            raise WebSocketError(message)

        # upstream-standard: SHA-1 here is the fixed RFC 6455 handshake digest,
        # not a security hash.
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

    def _read_validated_frame(self, deadline: float | None) -> tuple[bool, int, bytes]:
        if deadline is not None and time.monotonic() >= deadline:
            message = 'WebSocket read timed out'
            raise WebSocketTimeoutError(message)

        fin, opcode, payload = self._read_frame(deadline)

        if opcode >= 0x8 and (not fin or len(payload) > _MAX_IMMEDIATE_PAYLOAD_LENGTH):
            self._close_silently()
            message = 'Invalid WebSocket control frame'
            raise WebSocketError(message)

        return fin, opcode, payload

    def receive_text(self, deadline: float | None = None) -> str:
        """Read one complete text message, optionally giving up at a monotonic deadline.

        The socket timeout only ever expires between chunks, so a partial
        frame or fragmented message is never abandoned and every read resumes
        exactly where it stopped. A deadline breach raises
        `WebSocketTimeoutError`; a closed or broken connection raises
        `WebSocketError`.
        """
        try:
            self._socket.settimeout(None)

        except OSError as error:
            message = f'WebSocket timeout could not be cleared: {error}'
            raise WebSocketError(message) from error

        while True:
            fin, opcode, payload = self._read_validated_frame(deadline)

            if opcode == _OPCODE_CLOSE:
                self._reset_fragments()
                self._close_with(_OPCODE_CLOSE, payload[:2] if len(payload) >= 2 else b'')
                message = 'WebSocket connection closed by peer'
                raise WebSocketError(message)

            if opcode == _OPCODE_PING:
                self._send_frame(_OPCODE_PONG, payload)
                continue

            if opcode == _OPCODE_PONG:
                continue

            if opcode in (_OPCODE_TEXT, _OPCODE_BINARY):
                self._fragment_open = True
                self._fragment_parts = [payload]
                self._fragment_bytes = len(payload)

            elif opcode == _OPCODE_CONTINUATION and self._fragment_open:
                self._fragment_bytes += len(payload)
                if self._fragment_bytes > _MAX_MESSAGE_BYTES:
                    self._reset_fragments()
                    self._close_silently()
                    message = 'WebSocket message exceeded maximum allowed size'
                    raise WebSocketError(message)
                self._fragment_parts.append(payload)

            else:
                self._reset_fragments()
                message = f'Unexpected WebSocket opcode {opcode}'
                raise WebSocketError(message)

            if fin:
                raw_message = b''.join(self._fragment_parts)
                self._reset_fragments()
                try:
                    return raw_message.decode('utf-8')
                except UnicodeDecodeError as error:
                    message = f'WebSocket received invalid UTF-8 payload: {error}'
                    raise WebSocketError(message) from error

    def close(self) -> None:
        if self._closed:
            return

        self._close_with(_OPCODE_CLOSE, _NORMAL_CLOSE_CODE)

    def _reset_fragments(self) -> None:
        self._fragment_parts = []
        self._fragment_bytes = 0
        self._fragment_open = False

    def _close_with(self, opcode: int, payload: bytes) -> None:
        self._closed = True

        try:
            self._send_frame(opcode, payload)

        except WebSocketError:
            pass

        finally:
            with contextlib.suppress(OSError):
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
        masked_payload = _mask_payload(payload, mask_key)

        try:
            self._socket.settimeout(None)
            self._socket.sendall(header + masked_payload)

        except OSError as error:
            self._close_silently()
            message = f'WebSocket send failed: {error}'
            raise WebSocketError(message) from error

    def _read_frame(self, deadline: float | None = None) -> tuple[bool, int, bytes]:
        # measured: a partial read left bytes in the socket while the buffer was
        # discarded, desynchronizing every later frame after a
        # WebSocketTimeoutError mid-frame; all bytes stay in self._buffer until
        # the entire frame has arrived.
        self._ensure_buffered(2, deadline)

        fin = bool(self._buffer[0] & 0x80)
        opcode = self._buffer[0] & 0x0F
        is_masked = bool(self._buffer[1] & 0x80)
        length = self._buffer[1] & 0x7F
        offset = 2

        if length == 126:
            self._ensure_buffered(4, deadline)
            length = int.from_bytes(self._buffer[2:4], 'big')
            offset = 4
        elif length == 127:
            self._ensure_buffered(10, deadline)
            length = int.from_bytes(self._buffer[2:10], 'big')
            offset = 10

        if length > _MAX_MESSAGE_BYTES:
            self._close_silently()
            message = f'WebSocket frame length {length} exceeded maximum allowed size'
            raise WebSocketError(message)

        header_end = offset + (4 if is_masked else 0)
        frame_end = header_end + length
        self._ensure_buffered(frame_end, deadline)

        mask_key = bytes(self._buffer[offset:header_end]) if is_masked else b''
        payload = bytes(self._buffer[header_end:frame_end]) if length else b''
        del self._buffer[:frame_end]

        if mask_key:
            payload = _mask_payload(payload, mask_key)

        return fin, opcode, payload

    def _ensure_buffered(self, byte_count: int, deadline: float | None = None) -> None:
        while len(self._buffer) < byte_count:
            if deadline is not None:
                remaining_time = deadline - time.monotonic()
                if remaining_time <= 0.0:
                    message = 'WebSocket read timed out'
                    raise WebSocketTimeoutError(message)
            else:
                remaining_time = None

            try:
                if remaining_time is not None:
                    self._socket.settimeout(remaining_time)

                chunk = self._socket.recv(min(byte_count - len(self._buffer), 65536))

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

            self._buffer.extend(chunk)
