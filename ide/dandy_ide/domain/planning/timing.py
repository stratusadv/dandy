from dataclasses import dataclass
from datetime import datetime
import math
import time

from dandy_ide.domain.serialization import JsonObject

_SECONDS_PER_MINUTE = 60
_SECONDS_PER_HOUR = 3600


def _parse_optional_epoch(raw_value: object) -> float | None:
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        return None
    numeric_value = float(raw_value)
    if not math.isfinite(numeric_value) or numeric_value <= 0.0:
        return None
    return numeric_value


def _parse_non_negative_seconds(raw_value: object) -> float:
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
        return 0.0
    numeric_value = float(raw_value)
    if not math.isfinite(numeric_value) or numeric_value <= 0.0:
        return 0.0
    return numeric_value


def format_duration(seconds: float) -> str:
    """Format an elapsed duration compactly for UI pills and timing summaries."""
    if not math.isfinite(seconds) or seconds <= 0.0:
        return '0s'
    if seconds < 1.0:
        return '<1s'
    total_seconds = round(seconds)
    if total_seconds < _SECONDS_PER_MINUTE:
        return f'{total_seconds}s'
    if total_seconds < _SECONDS_PER_HOUR:
        minutes, remainder_seconds = divmod(total_seconds, _SECONDS_PER_MINUTE)
        return f'{minutes}m {remainder_seconds:02d}s'
    hours, remainder = divmod(total_seconds, _SECONDS_PER_HOUR)
    minutes = remainder // _SECONDS_PER_MINUTE
    return f'{hours}h {minutes:02d}m'


def format_local_timestamp(epoch_seconds: float | None) -> str:
    """Format a UTC epoch timestamp in the host's local timezone."""
    if epoch_seconds is None or not math.isfinite(epoch_seconds) or epoch_seconds <= 0.0:
        return '—'
    local_datetime = datetime.fromtimestamp(epoch_seconds).astimezone()
    return local_datetime.strftime('%b %d %H:%M:%S')


@dataclass
class WorkTiming:
    created_at: float | None = None
    started_at: float | None = None
    completed_at: float | None = None
    active_seconds: float = 0.0
    active_since: float | None = None

    @classmethod
    def created_now(cls, now: float | None = None) -> 'WorkTiming':
        timestamp = time.time() if now is None else float(now)
        return cls(created_at=timestamp)

    def ensure_created(self, now: float | None = None) -> None:
        if self.created_at is None:
            self.created_at = time.time() if now is None else float(now)

    def mark_started(self, now: float | None = None) -> None:
        timestamp = time.time() if now is None else float(now)
        if self.created_at is None:
            self.created_at = timestamp
        if self.started_at is None:
            self.started_at = timestamp
        if self.active_since is None:
            self.active_since = timestamp

    def pause(self, now: float | None = None) -> None:
        if self.active_since is None:
            return
        timestamp = time.time() if now is None else float(now)
        delta = max(0.0, timestamp - self.active_since)
        self.active_seconds += delta
        self.active_since = None

    def mark_completed(self, now: float | None = None) -> None:
        timestamp = time.time() if now is None else float(now)
        self.pause(timestamp)
        if self.created_at is None:
            self.created_at = timestamp
        if self.started_at is None:
            self.started_at = timestamp
        self.completed_at = timestamp

    def reset_completion(self) -> None:
        self.completed_at = None

    def effective_active_seconds(self, now: float | None = None) -> float:
        total = max(0.0, self.active_seconds)
        if self.active_since is not None:
            timestamp = time.time() if now is None else float(now)
            total += max(0.0, timestamp - self.active_since)
        return total

    def wall_seconds(self, now: float | None = None) -> float | None:
        if self.started_at is None:
            return None
        end_timestamp = (
            self.completed_at
            if self.completed_at is not None
            else (time.time() if now is None else float(now))
        )
        return max(0.0, end_timestamp - self.started_at)

    @property
    def has_data(self) -> bool:
        return (
            self.created_at is not None
            or self.started_at is not None
            or self.completed_at is not None
            or self.active_seconds > 0.0
            or self.active_since is not None
        )

    def to_dict(self) -> JsonObject:
        payload: JsonObject = {}
        if self.created_at is not None:
            payload['created_at'] = round(self.created_at, 3)
        if self.started_at is not None:
            payload['started_at'] = round(self.started_at, 3)
        if self.completed_at is not None:
            payload['completed_at'] = round(self.completed_at, 3)
        effective_active = round(self.effective_active_seconds(), 3)
        if effective_active > 0.0:
            payload['active_seconds'] = effective_active
        return payload

    @classmethod
    def from_dict(cls, raw_data: object) -> 'WorkTiming':
        if not isinstance(raw_data, dict):
            return cls()
        return cls(
            created_at=_parse_optional_epoch(raw_data.get('created_at')),
            started_at=_parse_optional_epoch(raw_data.get('started_at')),
            completed_at=_parse_optional_epoch(raw_data.get('completed_at')),
            active_seconds=_parse_non_negative_seconds(raw_data.get('active_seconds')),
            active_since=None,
        )
