"""Scoped, thread-safe cancellation tokens for agents, bots, tools, and HTTP/MCP calls.

Each concurrent run can bind its own ``CancellationToken`` via
``cancellation_scope(token)`` (backed by a ``ContextVar`` that also propagates
automatically into Dandy's daemon worker pool). Cancelling one token never
affects sibling runs. Outside an explicit scope, ``current_cancellation_token``
falls back to the process-default ``stop_signal`` so standalone callers keep
working unchanged.
"""

from __future__ import annotations

import threading
import weakref
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError

if TYPE_CHECKING:
    from collections.abc import Iterator


class CancellationToken:
    """A thread-safe, optionally parent-linked cancellation token."""

    def __init__(self, *, parent: CancellationToken | None = None) -> None:
        self._event: threading.Event = threading.Event()
        self._parent: CancellationToken | None = parent
        self._children: weakref.WeakSet[CancellationToken] = weakref.WeakSet()
        self._lock: threading.Lock = threading.Lock()

        if parent is not None:
            parent._register_child(self)

    def _register_child(self, child: CancellationToken) -> None:
        with self._lock:
            self._children.add(child)
            already_cancelled = self._event.is_set()

        if already_cancelled:
            child.cancel()

    @property
    def is_cancelled(self) -> bool:
        return self.is_set()

    def is_set(self) -> bool:
        if self._event.is_set():
            return True

        return self._parent is not None and self._parent.is_set()

    def cancel(self) -> None:
        """Mark this token (and any linked children) as cancelled."""
        self.set()

    def set(self) -> None:
        with self._lock:
            self._event.set()
            children = list(self._children)

        for child in children:
            child.set()

    def reset(self) -> None:
        """Clear this token's own cancellation flag."""
        self.clear()

    def clear(self) -> None:
        self._event.clear()

    def wait(self, timeout_seconds: float | None = None) -> bool:
        """Block until cancelled or ``timeout_seconds`` elapses.

        Returns ``True`` if cancelled (including via a linked parent), waking
        immediately instead of sitting out the full retry or poll delay.
        """
        if self.is_set():
            return True

        return self._event.wait(timeout_seconds)

    def check(self) -> None:
        """Raise ``RunStoppedError`` if this token has been cancelled."""
        if self.is_set():
            raise RunStoppedError(RUN_STOPPED_MESSAGE)

    def child(self) -> CancellationToken:
        """Create a child token that cancels automatically when this token cancels."""
        return CancellationToken(parent=self)


StopSignal = CancellationToken

stop_signal = CancellationToken()

_active_cancellation_token: ContextVar[CancellationToken | None] = ContextVar(
    'dandy_cancellation_token', default=None
)


def current_cancellation_token() -> CancellationToken:
    """Return the active scoped ``CancellationToken``, or the process-default ``stop_signal``."""
    scoped = _active_cancellation_token.get()
    return scoped if scoped is not None else stop_signal


@contextmanager
def cancellation_scope(token: CancellationToken) -> Iterator[CancellationToken]:
    """Bind ``token`` as the active cancellation token for the current execution context."""
    reset_token = _active_cancellation_token.set(token)
    try:
        yield token
    finally:
        _active_cancellation_token.reset(reset_token)


def check_cancelled(token: CancellationToken | None = None) -> None:
    """Raise ``RunStoppedError`` when ``token`` (or the active scoped token) is cancelled."""
    active = token if token is not None else current_cancellation_token()
    active.check()


def wait_for_cancellation(
    timeout_seconds: float | None = None, token: CancellationToken | None = None
) -> bool:
    """Wait on ``token`` (or the active scoped token) up to ``timeout_seconds``."""
    active = token if token is not None else current_cancellation_token()
    return active.wait(timeout_seconds)
