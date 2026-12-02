import base64
import contextlib
import hashlib
import socket
import struct
import threading

_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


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


def _read_exactly(sock: socket.socket, count: int) -> bytes:
    chunks = []
    remaining = count

    while remaining:
        chunk = sock.recv(remaining)

        if not chunk:
            message = 'fake server connection closed'
            raise OSError(message)

        chunks.append(chunk)
        remaining -= len(chunk)

    return b''.join(chunks)


def _server_read_frame(sock: socket.socket) -> tuple[bool, int, bytes]:
    first, second = _read_exactly(sock, 2)
    fin = bool(first & 0x80)
    opcode = first & 0x0F
    is_masked = bool(second & 0x80)
    length = second & 0x7F

    if length == 126:
        length = int.from_bytes(_read_exactly(sock, 2), 'big')
    elif length == 127:
        length = int.from_bytes(_read_exactly(sock, 8), 'big')

    mask_key = _read_exactly(sock, 4) if is_masked else b''
    payload = _read_exactly(sock, length) if length else b''

    if mask_key:
        payload = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(payload))

    return fin, opcode, payload


class FakeWebSocketServer:
    """A stdlib-threaded WebSocket server for exercising the real client transport.

    Performs the handshake (correct or deliberately wrong), then hands the
    accepted connection to a handler callable. The handler reads decoded text
    frames the client sent and pushes raw frames back, so masking, the three
    payload length encodings, fragmentation, ping/pong, and close behaviour
    are all exercised over a real socket.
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
        self.connection: HandledConnection | None = None
        self.handshake_request = ''

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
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
            request = self._read_handshake(sock)

            if request is None:
                return

            key = ''

            for line in request.split('\r\n'):
                if line.lower().startswith('sec-websocket-key:'):
                    key = line.split(':', maxsplit=1)[1].strip()

            accept = self._accept_override

            if accept is None:
                # The RFC 6455 handshake digest; SHA-1 is the protocol here.
                accept = base64.b64encode(
                    hashlib.sha1(f'{key}{_GUID}'.encode('ascii'), usedforsecurity=False).digest()
                ).decode('ascii')

            sock.sendall(
                (
                    'HTTP/1.1 101 Switching Protocols\r\n'
                    'Upgrade: websocket\r\n'
                    'Connection: Upgrade\r\n'
                    f'Sec-WebSocket-Accept: {accept}\r\n'
                    '\r\n'
                ).encode('ascii')
            )

            self.connection = HandledConnection(sock, self.received)

            try:
                self._handler(self.connection)

            except OSError:
                pass

            finally:
                self.connection.close()

    def _read_handshake(self, sock: socket.socket) -> str | None:
        chunks = []

        while b'\r\n\r\n' not in b''.join(chunks):
            try:
                chunk = sock.recv(1024)

            except OSError:
                return None

            if not chunk:
                return None

            chunks.append(chunk)

        self.handshake_request = b''.join(chunks).split(b'\r\n\r\n')[0].decode('latin-1')
        return self.handshake_request


class HandledConnection:
    """The server's view of one accepted WebSocket connection."""

    def __init__(self, sock: socket.socket, received: list[str]) -> None:
        self._socket = sock
        self.received = received

    def read_raw_head(self) -> tuple[int, bytes, bytes]:
        """Read one client frame returning (header byte two, raw payload, mask key).

        The raw payload stays masked on the wire, so tests can assert the mask
        bit is set and that raw bytes differ from the cleartext while the
        unmasked payload (raw XOR the repeated mask key) matches it.
        """
        first, second = _read_exactly(self._socket, 2)
        opcode = first & 0x0F
        length = second & 0x7F

        if length == 126:
            length = int.from_bytes(_read_exactly(self._socket, 2), 'big')
        elif length == 127:
            length = int.from_bytes(_read_exactly(self._socket, 8), 'big')

        if opcode != 0x1:
            message = 'this reader only serves client text frames'
            raise OSError(message)

        mask_key = _read_exactly(self._socket, 4) if second & 0x80 else b''
        raw_payload = _read_exactly(self._socket, length) if length else b''

        return second, raw_payload, mask_key

    def read_request(self) -> tuple[bool, int, bytes]:
        frame = _server_read_frame(self._socket)
        _fin, opcode, payload = frame

        if opcode == 0x1:
            self.received.append(payload.decode('utf-8'))

        return frame

    def read_text(self) -> str:
        return self.read_request()[2].decode('utf-8')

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
        with contextlib.suppress(OSError):
            self._socket.close()


def _fin_frame(is_last: bool, opcode: int, payload: bytes) -> bytes:
    frame = _frame(opcode, payload)
    first_byte = (frame[0] & 0x7F) | (0x80 if is_last else 0x00)
    return bytes([first_byte]) + frame[1:]
