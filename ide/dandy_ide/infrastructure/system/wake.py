from __future__ import annotations

from dataclasses import dataclass
import time
from typing import TYPE_CHECKING

from dandy.infrastructure.http.session import notify_system_wake
from dandy_ide.infrastructure.diagnostics.sink import get_diagnostic_sink

if TYPE_CHECKING:
    from collections.abc import Callable

DEFAULT_SLEEP_WAKE_THRESHOLD_SECONDS = 15.0


@dataclass(frozen=True)
class WakeEvent:
    slept_seconds: float
    interrupted_connections: int


class SystemWakeDetector:
    """Detect OS suspend/resume via wall-clock vs monotonic-clock drift and recycle dead HTTP sockets."""

    def __init__(
        self,
        *,
        threshold_seconds: float = DEFAULT_SLEEP_WAKE_THRESHOLD_SECONDS,
        wall_clock: Callable[[], float] = time.time,
        monotonic_clock: Callable[[], float] = time.monotonic,
        on_wake: Callable[..., int] = notify_system_wake,
    ) -> None:
        self._threshold_seconds = max(1.0, float(threshold_seconds))
        self._wall_clock = wall_clock
        self._monotonic_clock = monotonic_clock
        self._on_wake = on_wake
        self._last_wall: float = self._wall_clock()
        self._last_monotonic: float = self._monotonic_clock()

    def check(self) -> WakeEvent | None:
        now_wall = self._wall_clock()
        now_monotonic = self._monotonic_clock()
        wall_delta = now_wall - self._last_wall
        monotonic_delta = max(0.0, now_monotonic - self._last_monotonic)
        self._last_wall = now_wall
        self._last_monotonic = now_monotonic

        # Wall clock jumps forward during OS suspend while monotonic time pauses.
        sleep_gap = wall_delta - monotonic_delta
        if sleep_gap < self._threshold_seconds:
            return None

        interrupted = self._on_wake(sleep_started_before=now_wall)
        get_diagnostic_sink().record(
            level='WARNING',
            source='SystemWakeDetector',
            message=(
                f'System wake detected after ~{round(sleep_gap)}s sleep — '
                f'reset HTTP pool ({interrupted} active connection(s) interrupted for retry)'
            ),
            category='pylog',
        )
        return WakeEvent(slept_seconds=sleep_gap, interrupted_connections=interrupted)
