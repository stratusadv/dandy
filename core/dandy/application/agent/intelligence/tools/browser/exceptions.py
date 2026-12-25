"""The browser slice's exception tree.

`WebSocketError`/`WebSocketTimeoutError` describe the stdlib RFC 6455
transport failing; `BrowserError`/`BrowserConnectionError` describe the
browser process, its DevTools endpoints, or a command failing — the
connection subclass tells the session its transport died and it must
restart.
"""

from dandy.shared.exceptions import DandyExternalError


class WebSocketError(DandyExternalError):
    """Raised when the WebSocket handshake or transport fails."""


class WebSocketTimeoutError(WebSocketError):
    """Raised when a read did not complete before its deadline."""


class BrowserError(DandyExternalError):
    """Raised when the browser process, its DevTools endpoints, or a command fails."""


class BrowserConnectionError(BrowserError):
    """Raised when the DevTools connection died; the session must restart."""
