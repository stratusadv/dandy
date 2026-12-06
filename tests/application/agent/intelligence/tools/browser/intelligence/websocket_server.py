import base64
import contextlib
import hashlib
import select
import socket
import struct
import threading
from collections.abc import Callable

_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

# measured: a server-side read blocks at most this long before re-checking
# whether the server or connection was closed, so stop() never has to wait out
# a wedged handler thread in an uninterruptible blocking recv.
_IDLE_POLL_SECONDS = 0.05


class _ConnectionClosedError(Exception):
    """Raised when a server-side read observes EOF or a shutdown connection."""


def _frame(opcode: int, payload: bytes, mask: bool = False) -> bytes:
    header = bytes([0x80 | opcode])
    length = len(payload)

    if length <= 125:
        header += bytes([length])
    elif length <= 0xFFFF:
        header += bytes([126]) + struct.pack('>H', length)
    else:
        header += bytes([127]) + struct.pack('>Q', length)

    if mask:
        mask_key = b'\x01\x02\x03\x04'
        header = bytes([header[0], header[1] | 0x80]) + header[2:] + mask_key
        payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

    return header + payload


def _read_exactly(
    sock: socket.socket, count: int, is_closed: Callable[[], bool] = lambda: False
) -> bytes:
    """Read exactly count bytes, waking every idle slice to honour is_closed.

    A pending close (server stop or client close) surfaces as
    _ConnectionClosedError within one idle slice instead of hanging the serve
    thread until the OS times the socket out.
    """
    if count <= 0:
        return b''

    chunks = []
    remaining = count

    while remaining:
        if is_closed():
            raise _ConnectionClosedError

        try:
            readable, _, _ = select.select([sock], [], [], _IDLE_POLL_SECONDS)

        except (OSError, ValueError):
            raise _ConnectionClosedError from None

        if not readable:
            continue

        try:
            chunk = sock.recv(remaining)

        except OSError:
            raise _ConnectionClosedError from None

        if not chunk:
            raise _ConnectionClosedError

        chunks.append(chunk)
        remaining -= len(chunk)

    return b''.join(chunks)


def _read_handshake_bytes(sock: socket.socket, is_closed: Callable[[], bool]) -> bytes:
    """Accumulate the handshake request until CRLF-CRLF or a shutdown."""
    data = b''

    while b'\r\n\r\n' not in data:
        if is_closed():
            raise _ConnectionClosedError

        try:
            readable, _, _ = select.select([sock], [], [], _IDLE_POLL_SECONDS)

        except (OSError, ValueError):
            raise _ConnectionClosedError from None

        if not readable:
            continue

        try:
            chunk = sock.recv(4096)

        except OSError:
            raise _ConnectionClosedError from None

        if not chunk:
            raise _ConnectionClosedError

        data += chunk

    return data.split(b'\r\n\r\n')[0]


def _server_read_frame(
    sock: socket.socket, is_closed: Callable[[], bool] = lambda: False
) -> tuple[bool, int, bytes]:
    first, second = _read_exactly(sock, 2, is_closed)
    fin = bool(first & 0x80)
    opcode = first & 0x0F
    is_masked = bool(second & 0x80)
    length = second & 0x7F

    if length == 126:
        length = int.from_bytes(_read_exactly(sock, 2, is_closed), 'big')
    elif length == 127:
        length = int.from_bytes(_read_exactly(sock, 8, is_closed), 'big')

    mask_key = _read_exactly(sock, 4, is_closed) if is_masked else b''
    payload = _read_exactly(sock, length, is_closed) if length else b''

    if mask_key:
        payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

    return fin, opcode, payload


class FakeWebSocketServer:
    """A stdlib-threaded WebSocket server for exercising the real client transport.

    Performs the handshake (correct or deliberately wrong), then hands the
    accepted connection to a handler callable. The handler reads decoded text
    frames the client sent and pushes raw frames back, so masking, the three
    payload length encodings, fragmentation, ping/pong, and close behaviour
    are all exercised over a real socket. Every server-side read wakes on
    stop()/close(), so cleanup never waits out a wedged handler.
    """

    def __init__(self, handler, accept_override: str | None = None) -> None:
        self._handler = handler
        self._accept_override = accept_override
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(('127.0.0.1', 0))
        self._listener.listen(1)
        self.port = self._listener.getsockname()[1]
        self.received: list[str] = []
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self.connection: HandledConnection | None = None
        self.handshake_request = ''

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        self._listener.close()

        if self.connection is not None:
            self.connection.close()

        if self._thread is not None:
            self._thread.join(timeout=2)

    @property
    def url(self) -> str:
        return f'ws://127.0.0.1:{self.port}/devtools/fake'

    def _serve(self) -> None:
        try:
            sock, _ = self._listener.accept()

        except OSError:
            return

        with sock:
            handshake = self._read_handshake(sock)

            if handshake is None:
                return

            request = handshake.decode('latin-1')
            self.handshake_request = request
            key = ''

            for line in request.split('\r\n'):
                if line.lower().startswith('sec-websocket-key:'):
                    key = line.split(':', maxsplit=1)[1].strip()

            accept = self._accept_override

            if accept is None:
                # provider-documented: RFC 6455 mandates the SHA-1 handshake digest.
                accept = base64.b64encode(
                    hashlib.sha1(f'{key}{_GUID}'.encode('ascii'), usedforsecurity=False).digest()
                ).decode('ascii')

            with contextlib.suppress(OSError):
                sock.sendall(
                    (
                        'HTTP/1.1 101 Switching Protocols\r\n'
                        'Upgrade: websocket\r\n'
                        'Connection: Upgrade\r\n'
                        f'Sec-WebSocket-Accept: {accept}\r\n'
                        '\r\n'
                    ).encode('ascii')
                )

            self.connection = HandledConnection(sock, self.received, self._stopped)

            try:
                self._handler(self.connection)

            except (OSError, _ConnectionClosedError):
                pass

            finally:
                self.connection.close()

    def _read_handshake(self, sock: socket.socket) -> bytes | None:
        try:
            return _read_handshake_bytes(sock, self._stopped.is_set)

        except _ConnectionClosedError:
            return None


class HandledConnection:
    """The server's view of one accepted WebSocket connection."""

    def __init__(self, sock: socket.socket, received: list[str], stopped: threading.Event):
        self._socket = sock
        self.received = received
        self._closed = threading.Event()
        self._stopped = stopped

    @property
    def is_shut_down(self) -> bool:
        return self._closed.is_set() or self._stopped.is_set()

    def read_raw_head(self) -> tuple[int, bytes, bytes]:
        """Read one client frame returning (header byte two, raw payload, mask key).

        The raw payload stays masked on the wire, so tests can assert the mask
        bit is set and that raw bytes differ from the cleartext while the
        unmasked payload (raw XOR the repeated mask key) matches it.
        """
        first, second = _read_exactly(self._socket, 2, self._is_closed)
        opcode = first & 0x0F
        length = second & 0x7F

        if length == 126:
            length = int.from_bytes(_read_exactly(self._socket, 2, self._is_closed), 'big')
        elif length == 127:
            length = int.from_bytes(_read_exactly(self._socket, 8, self._is_closed), 'big')

        if opcode != 0x1:
            message = 'this reader only serves client text frames'
            raise OSError(message)

        mask_key = _read_exactly(self._socket, 4, self._is_closed) if second & 0x80 else b''
        raw_payload = _read_exactly(self._socket, length, self._is_closed) if length else b''

        return second, raw_payload, mask_key

    def read_request(self) -> tuple[bool, int, bytes]:
        frame = _server_read_frame(self._socket, self._is_closed)
        _fin, opcode, payload = frame

        if opcode == 0x1:
            self.received.append(payload.decode('utf-8'))

        return frame

    def read_text(self) -> str:
        _fin, opcode, payload = self.read_request()
        if opcode == 0x8:
            message = 'client closed websocket'
            raise OSError(message)
        return payload.decode('utf-8')

    def send_text(self, text: str) -> None:
        self._socket.sendall(_frame(0x1, text.encode('utf-8')))

    def send_fragments(self, fragments: list[str]) -> None:
        payload = [f.encode('utf-8') for f in fragments]
        frames = b''

        for index, part in enumerate(payload):
            is_last = index == len(payload) - 1
            opcode = 0x1 if index == 0 else 0x0
            frames += _fin_frame(is_last, opcode, part)

        self._socket.sendall(frames)

    def send_ping(self, payload: bytes = b'ping') -> None:
        self._socket.sendall(_frame(0x9, payload))

    def send_close(self) -> None:
        self._socket.sendall(_frame(0x8, b'\x03\xe8'))

    def send_raw(self, data: bytes) -> None:
        self._socket.sendall(data)

    def close(self) -> None:
        self._closed.set()

        with contextlib.suppress(OSError):
            self._socket.close()

    def _is_closed(self) -> bool:
        return self.is_shut_down


def _fin_frame(is_last: bool, opcode: int, payload: bytes) -> bytes:
    frame = _frame(opcode, payload)
    first_byte = (frame[0] & 0x7F) | (0x80 if is_last else 0x00)
    return bytes([first_byte]) + frame[1:]
