import http.client
import json
import time
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import ProxyHandler, build_opener, urlopen

from dandy.application.agent.intelligence.tools.browser.exceptions import (
    BrowserConnectionError,
    BrowserError,
    WebSocketError,
    WebSocketTimeoutError,
)
from dandy.application.agent.intelligence.tools.browser.websocket import WebSocketConnection
from dandy.shared.cancellation import check_cancelled
from dandy.shared.constants import BROWSER_COMMAND_TIMEOUT_SECONDS

_DEFAULT_URLOPEN = urlopen
_MAX_DEVTOOLS_HTTP_BYTES = 1_048_576
_DEVTOOLS_HTTP_TIMEOUT_SECONDS = 5

# measured: socket waits sliced to this interval so a user stop interrupts a
# quiet wait within a quarter second instead of the full command timeout.
_STOP_POLL_INTERVAL_SECONDS = 0.25


class DevToolsClient:
    """A minimal Chrome DevTools Protocol client over the stdlib WebSocket.

    Commands are JSON messages with a monotonically increasing id; responses
    are matched back by id and events (messages with a `method`) are kept only
    when they are the event a `wait_for_event` call is looking for. A default
    `session_id` routes commands to an attached page target. Every wait ends
    the moment the user stop signal is set, and every read runs under a
    deadline, so a wedged browser fails the turn instead of hanging it.

    Dynamic seam: every `dict[str, Any]` below is a DevTools JSON message --
    the protocol's payloads are open-ended and versioned by the browser, not
    by this client, so only the outer JSON shape can be named here.
    """

    def __init__(
        self,
        connection: WebSocketConnection,
        command_timeout_seconds: float | None = None,
        session_id: str | None = None,
    ) -> None:
        self._connection: WebSocketConnection = connection
        self._command_timeout_seconds: float | None = command_timeout_seconds
        self._session_id: str | None = session_id
        self._next_id: int = 0
        self._pending_ids: set[int] = set()
        self._responses: dict[int, dict[str, Any]] = {}
        self._failures: dict[int, str] = {}

    @classmethod
    def for_target(
        cls,
        ws_url: str,
        timeout_seconds: float | None = None,
        command_timeout_seconds: float | None = None,
    ) -> 'DevToolsClient':
        connection = WebSocketConnection.connect(ws_url, timeout_seconds=timeout_seconds)

        return cls(
            connection,
            command_timeout_seconds=(
                command_timeout_seconds
                if command_timeout_seconds is not None
                else BROWSER_COMMAND_TIMEOUT_SECONDS
            ),
        )

    @property
    def session_id(self) -> str | None:
        return self._session_id

    def set_session_id(self, session_id: str | None) -> None:
        self._session_id = session_id

    @property
    def is_closed(self) -> bool:
        return self._connection.is_closed

    def close(self) -> None:
        self._pending_ids.clear()
        self._responses.clear()
        self._failures.clear()
        self._connection.close()

    def send_command(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        session_id: str | None = 'default',
    ) -> dict[str, Any]:
        """Send one command and wait for its response.

        `session_id` routes the command to an attached page target; the string
        `'default'` (the sentinel default) means "use the client's attached
        session", and an explicit None addresses the browser itself.
        """
        self._check_stop_signal()

        command_id = self._next_id
        self._next_id += 1

        message: dict[str, Any] = {'id': command_id, 'method': method}

        if params:
            message['params'] = params

        resolved_session_id = self._session_id if session_id == 'default' else session_id

        if resolved_session_id:
            message['sessionId'] = resolved_session_id

        self._pending_ids.add(command_id)
        try:
            self._transmit(json.dumps(message))

            deadline = time.monotonic() + self._resolve_timeout(timeout_seconds)

            while True:
                self._check_stop_signal()

                if command_id in self._responses:
                    return self._responses.pop(command_id)

                if command_id in self._failures:
                    failure = self._failures.pop(command_id)
                    failure_message = f'DevTools command "{method}" failed: {failure}'
                    raise BrowserError(failure_message)

                self._pump_one(deadline, f'the response to "{method}"')
        finally:
            self._pending_ids.discard(command_id)
            self._responses.pop(command_id, None)
            self._failures.pop(command_id, None)

    def wait_for_event(
        self,
        method: str,
        predicate: Callable[[dict[str, Any]], bool] | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Wait until an event named `method` arrives (optionally passing `predicate`)."""
        deadline = time.monotonic() + self._resolve_timeout(timeout_seconds)

        while True:
            self._check_stop_signal()

            message = self._pump_one(deadline, f'event "{method}"')

            if (
                message is not None
                and message.get('method') == method
                and (predicate is None or predicate(message))
            ):
                return message

    def _resolve_timeout(self, timeout_seconds: float | None) -> float:
        if timeout_seconds is not None:
            return timeout_seconds

        if self._command_timeout_seconds is not None:
            return self._command_timeout_seconds

        return _command_timeout_setting()

    @staticmethod
    def _check_stop_signal() -> None:
        check_cancelled()

    def _transmit(self, text: str) -> None:
        try:
            self._connection.send_text(text)

        except WebSocketError as error:
            message = f'DevTools connection lost: {error}'
            raise BrowserConnectionError(message) from error

    def _pump_one(self, deadline: float, waiting_for: str) -> dict[str, Any] | None:
        while True:
            self._check_stop_signal()

            now = time.monotonic()
            if now >= deadline:
                message = f'Timed out waiting for {waiting_for}'
                raise BrowserError(message)

            slice_deadline = min(deadline, now + _STOP_POLL_INTERVAL_SECONDS)

            try:
                text = self._connection.receive_text(deadline=slice_deadline)
                break

            except WebSocketTimeoutError as error:
                self._check_stop_signal()
                if time.monotonic() >= deadline:
                    message = f'Timed out waiting for {waiting_for}'
                    raise BrowserError(message) from error

            except WebSocketError as error:
                message = f'DevTools connection lost: {error}'
                raise BrowserConnectionError(message) from error

        try:
            message = json.loads(text)

        except ValueError:
            return None

        if not isinstance(message, dict):
            return None

        message_id = message.get('id')

        if isinstance(message_id, int) and message_id in self._pending_ids:
            if 'error' in message:
                error_details = message['error']
                self._failures[message_id] = str(error_details.get('message', error_details))
            else:
                self._responses[message_id] = message.get('result', {})

        return message


def _command_timeout_setting() -> float:
    return float(BROWSER_COMMAND_TIMEOUT_SECONDS)


def http_get_json(url: str, timeout_seconds: float = _DEVTOOLS_HTTP_TIMEOUT_SECONDS) -> Any:
    # Dynamic seam: the DevTools HTTP endpoint's JSON payload, any shape.
    """GET a DevTools HTTP endpoint and parse its JSON body."""
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        message = f'DevTools endpoint "{url}" uses unsupported scheme "{parsed.scheme}"'
        raise BrowserConnectionError(message)

    try:
        if urlopen is _DEFAULT_URLOPEN:
            opener = build_opener(ProxyHandler({}))
            response_context = opener.open(url, timeout=timeout_seconds)
        else:
            response_context = urlopen(url, timeout=timeout_seconds)  # noqa: S310
        with response_context as response:
            try:
                raw = response.read(_MAX_DEVTOOLS_HTTP_BYTES + 1)
            except TypeError:
                raw = response.read()
            if len(raw) > _MAX_DEVTOOLS_HTTP_BYTES:
                message = f'DevTools endpoint "{url}" response exceeded size limit'
                raise BrowserConnectionError(message)
            return json.loads(raw.decode('utf-8'))

    except (OSError, ValueError, http.client.HTTPException) as error:
        # stdlib-documented: URLError subclasses OSError, json.JSONDecodeError
        # subclasses ValueError, and http.client raises HTTPException on a
        # malformed status line — the three failure shapes a DevTools endpoint
        # actually produces.
        message = f'DevTools endpoint "{url}" failed: {error}'
        raise BrowserConnectionError(message) from error
