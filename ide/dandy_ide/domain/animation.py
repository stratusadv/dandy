import math
from dataclasses import dataclass

DISCOVER_BREATH_STEP_SECONDS = 0.45
DEVIATION_SLIDE_SECONDS = 0.22
SMOOTH_SCROLL_SPEED = 18.0
EXPLORE_WHEEL_LINES_PER_NOTCH = 3.5
EXPLORE_HORIZONTAL_WHEEL_COLS_PER_NOTCH = 6.0
_DISCOVER_BREATH_SEQUENCE: tuple[int, ...] = (0, 1, 2, 1)


def discover_breath_frame(pulse_clock: float) -> int:
    step_index = int(max(0.0, pulse_clock) // DISCOVER_BREATH_STEP_SECONDS)
    return _DISCOVER_BREATH_SEQUENCE[step_index % len(_DISCOVER_BREATH_SEQUENCE)]


def seconds_until_next_discover_breath(pulse_clock: float) -> float:
    elapsed = max(0.0, pulse_clock)
    remainder = elapsed % DISCOVER_BREATH_STEP_SECONDS
    return max(0.01, DISCOVER_BREATH_STEP_SECONDS - remainder)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def ease_out_cubic(progress: float) -> float:
    t = clamp(progress, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3


def smooth_approach(current: float, target: float, dt: float, speed: float = 16.0) -> float:
    if dt <= 0.0:
        return current
    if abs(target - current) < 1e-4:
        return target
    factor = 1.0 - math.exp(-speed * dt)
    return current + (target - current) * factor


def smooth_damp(
    current: float,
    target: float,
    velocity: float,
    dt: float,
    *,
    smooth_time: float = 0.65,
    epsilon: float = 1e-4,
    minimum: float | None = None,
) -> tuple[float, float]:
    """Critically damped spring interpolation with soft ease-in and floaty settle.

    Uses the exact analytical solution of a critically damped 2nd-order spring
    (omega = 2 / smooth_time), so motion is frame-rate independent, carries
    momentum smoothly across consecutive readings, and settles without ringing.
    """
    if dt <= 0.0:
        return current, velocity
    omega = 2.0 / max(1e-4, smooth_time)
    if abs(target - current) <= epsilon and abs(velocity) <= epsilon * omega:
        return target, 0.0
    delta = current - target
    decay = math.exp(-omega * dt)
    coeff = velocity + omega * delta
    updated = target + (delta + coeff * dt) * decay
    next_velocity = (velocity - omega * coeff * dt) * decay
    if minimum is not None and updated < minimum:
        updated = minimum
        next_velocity = max(next_velocity, 0.0)
    if abs(target - updated) <= epsilon and abs(next_velocity) <= epsilon * omega:
        return target, 0.0
    return updated, next_velocity


class SmoothScroll:
    """Float current/target scroll tracker matching Explore's 18/s easing curve."""

    def __init__(self, initial: float = 0.0, *, speed: float = SMOOTH_SCROLL_SPEED) -> None:
        clamped = max(0.0, float(initial))
        self.current: float = clamped
        self.target: float = clamped
        self.speed: float = speed

    @property
    def is_animating(self) -> bool:
        return abs(self.target - self.current) >= 1e-3

    @property
    def int_value(self) -> int:
        return max(0, round(self.current))

    def snap(self, value: float) -> float:
        clamped = max(0.0, float(value))
        self.current = clamped
        self.target = clamped
        return clamped

    def scroll_by(
        self, delta: float, *, max_scroll: float | None = None, animated: bool = True
    ) -> float:
        return self.scroll_to(self.target + float(delta), max_scroll=max_scroll, animated=animated)

    def scroll_to(
        self, value: float, *, max_scroll: float | None = None, animated: bool = True
    ) -> float:
        next_target = max(0.0, float(value))
        if max_scroll is not None:
            next_target = min(max(0.0, float(max_scroll)), next_target)
        self.target = next_target
        if not animated:
            self.current = next_target
        return self.current

    def clamp_max(self, max_scroll: float) -> None:
        limit = max(0.0, float(max_scroll))
        self.target = min(self.target, limit)
        self.current = min(self.current, limit)

    def tick(self, dt: float, *, animated: bool = True) -> bool:
        if not animated:
            changed = self.current != self.target
            self.current = self.target
            return changed
        if not self.is_animating:
            if self.current != self.target:
                self.current = self.target
                return True
            return False
        updated = smooth_approach(self.current, self.target, dt, speed=self.speed)
        if abs(self.target - updated) < 1e-3:
            updated = self.target
        changed = updated != self.current
        self.current = updated
        return changed


@dataclass
class PulseState:
    duration: float = 0.28
    remaining: float = 0.0
    label: str = ''

    def trigger(self, label: str = '') -> None:
        self.remaining = self.duration
        self.label = label

    def tick(self, dt: float) -> None:
        if self.remaining > 0.0:
            self.remaining = max(0.0, self.remaining - max(dt, 0.0))

    @property
    def active(self) -> bool:
        return self.remaining > 0.0

    @property
    def intensity(self) -> float:
        if self.duration <= 0.0 or self.remaining <= 0.0:
            return 0.0
        return ease_out_cubic(self.remaining / self.duration)


@dataclass
class SlideTransition:
    duration: float = DEVIATION_SLIDE_SECONDS
    progress: float = 1.0
    direction: int = 1
    outgoing_id: str | None = None
    outgoing_scroll: int = 0
    outgoing_acknowledged: bool = False

    def start(
        self,
        *,
        outgoing_id: str,
        direction: int,
        outgoing_scroll: int = 0,
        outgoing_acknowledged: bool = False,
        animate: bool = True,
    ) -> None:
        if not animate or self.duration <= 0.0:
            self.clear()
            return
        self.outgoing_id = outgoing_id
        self.direction = 1 if direction >= 0 else -1
        self.outgoing_scroll = outgoing_scroll
        self.outgoing_acknowledged = outgoing_acknowledged
        self.progress = 0.0

    def clear(self) -> None:
        self.progress = 1.0
        self.outgoing_id = None
        self.outgoing_scroll = 0
        self.outgoing_acknowledged = False

    def tick(self, dt: float) -> None:
        if self.progress < 1.0 and self.duration > 0.0:
            self.progress = min(1.0, self.progress + max(dt, 0.0) / self.duration)
            if self.progress >= 1.0:
                self.clear()

    @property
    def active(self) -> bool:
        return self.outgoing_id is not None and self.progress < 1.0

    @property
    def eased(self) -> float:
        return ease_out_cubic(self.progress)


@dataclass
class SpinnerState:
    angle_degrees: float = 0.0
    current_tps: float = 0.0
    _turn_timestamps: list[float] | None = None
    _clock: float = 0.0

    def __post_init__(self) -> None:
        if self._turn_timestamps is None:
            self._turn_timestamps = []

    @property
    def is_active(self) -> bool:
        return self.current_tps > 1e-3 or bool(self._turn_timestamps)

    def record_turn(self) -> None:
        assert self._turn_timestamps is not None
        self._turn_timestamps.append(self._clock)

    def tick(self, dt: float, active_workers: int = 0) -> None:
        dt = max(dt, 0.0)
        self._clock += dt
        assert self._turn_timestamps is not None
        cutoff = self._clock - 3.0
        self._turn_timestamps = [ts for ts in self._turn_timestamps if ts >= cutoff]
        measured_tps = len(self._turn_timestamps) / 3.0
        target_tps = max(measured_tps, 0.35 * active_workers if active_workers > 0 else 0.0)
        self.current_tps = smooth_approach(self.current_tps, target_tps, dt, speed=8.0)
        degrees_per_second = self.current_tps * 180.0
        self.angle_degrees = (self.angle_degrees + degrees_per_second * dt) % 360.0
