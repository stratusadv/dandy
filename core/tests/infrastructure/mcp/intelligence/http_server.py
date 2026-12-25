import socket
import threading
import time

import uvicorn

from tests.infrastructure.mcp.intelligence.mcp_fixture_server import fixture_server


class FixtureHttpServer:
    """The fixture server served over a local Streamable HTTP endpoint.

    The remote transport is Dandy's own code (the headers-carrying HTTP client
    and the transport choice), so the suite exercises it against a real socket
    on the loopback interface rather than a stub. The listening socket is bound
    here so the port is known before the server thread starts.
    """

    def __init__(self, observed_headers: dict[str, str] | None = None) -> None:
        """`observed_headers` collects the request headers the client actually sent."""
        self.observed_headers = observed_headers if observed_headers is not None else {}
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._socket: socket.socket | None = None
        self.port: int = 0

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.port}/mcp'

    def start(self, timeout_seconds: float = 15.0) -> str:
        app = _record_headers(fixture_server.streamable_http_app(), self.observed_headers)

        self._socket = _listening_socket()
        self.port = self._socket.getsockname()[1]

        config = uvicorn.Config(app, log_level='critical', lifespan='on')

        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, args=([self._socket],), daemon=True
        )
        self._thread.start()

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:
            if self._server.started and _accepting(self.port):
                return self.url

            time.sleep(0.05)

        message = f'the local MCP HTTP server on port {self.port} never became ready'
        raise RuntimeError(message)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True

        if self._thread is not None:
            self._thread.join(timeout=10)

        self._server, self._thread = None, None
        self.port = 0


def _listening_socket() -> socket.socket:
    listening = socket.socket()
    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listening.bind(('127.0.0.1', 0))
    listening.listen(128)

    return listening


def _accepting(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.2)

        return probe.connect_ex(('127.0.0.1', port)) == 0


def _record_headers(app, observed: dict):
    """An ASGI wrapper that remembers the headers of the requests the client sent."""

    async def recording_app(scope, receive, send):
        if scope['type'] == 'http':
            observed.update(
                {
                    name.decode('latin-1').lower(): value.decode('latin-1')
                    for name, value in scope.get('headers', [])
                }
            )

        return await app(scope, receive, send)

    return recording_app
