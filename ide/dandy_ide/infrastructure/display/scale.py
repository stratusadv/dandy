from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
import json
import math
import os
import shutil
import subprocess
import time

from dandy_ide.domain.settings import MINIMUM_UI_SCALE, clamp_refresh_rate, clamp_ui_scale

EXPLICIT_SCALE_ENVIRONMENT_KEY = 'DANDY_UI_SCALE'
SCALE_ENVIRONMENT_KEYS = (
    EXPLICIT_SCALE_ENVIRONMENT_KEY,
    'GDK_SCALE_FACTOR',
    'GDK_SCALE',
    'QT_SCALE_FACTOR',
)
XRDB_EXECUTABLE = 'xrdb'
XRDB_TIMEOUT_SECONDS = 2.0
XRDB_DPI_RESOURCE = 'Xft.dpi'
KSCREEN_EXECUTABLE = 'kscreen-doctor'
KSCREEN_TIMEOUT_SECONDS = 1.5
KSCREEN_CACHE_TTL_SECONDS = 1.0
REFERENCE_DPI = 96.0

_KSCREEN_CACHE: list[tuple[float, object, object, tuple['MonitorGeometry', ...]]] = []


@dataclass(frozen=True)
class MonitorGeometry:
    name: str
    x: int
    y: int
    width: int
    height: int
    scale: float
    refresh_rate: int | None = None
    primary: bool = False

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.width, self.height)

    @property
    def logical_width(self) -> int:
        return max(1, round(self.width / max(0.5, self.scale)))

    @property
    def logical_height(self) -> int:
        return max(1, round(self.height / max(0.5, self.scale)))


@dataclass(frozen=True)
class DisplaySnapshot:
    scale_factor: float
    refresh_rate: int | None = None
    monitor: MonitorGeometry | None = None


def scale_factor_from_environment(
    environment_values: dict[str, str], *, keys: Sequence[str] = SCALE_ENVIRONMENT_KEYS
) -> float | None:
    # verified-live: these four variables are set by four different toolkits and any one of them can
    # hold a non-numeric value (GDK_SCALE="auto" ships in the wild). Declared best-effort boundary:
    # an unparsable value means "this key has no signal", so the next key is tried.
    for key in keys:
        raw_value = environment_values.get(key)
        if not raw_value:
            continue
        parsed_value = parse_number(raw_value)
        if parsed_value is not None:
            return clamp_ui_scale(parsed_value)
    return None


def xft_dots_per_inch() -> float | None:
    # verified-live: KDE Plasma publishes its desktop scale to X clients as Xft.dpi = 96 * scale
    # (`xrdb -query` answers `Xft.dpi: 120` on this 1.25-scaled 3840x2160 panel) and SDL ignores the
    # resource, so the app reads the hint itself. Declared best-effort boundary: a missing xrdb, a
    # timeout, no Xft.dpi entry, or unparsable output all mean "no signal", never an error.
    try:
        completed = subprocess.run(
            [XRDB_EXECUTABLE, '-query'],
            check=False,
            capture_output=True,
            text=True,
            timeout=XRDB_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for line in completed.stdout.splitlines():
        name, separator, raw_value = line.partition(':')
        if separator and name.strip() == XRDB_DPI_RESOURCE:
            return parse_number(raw_value.strip())
    return None


def parse_kscreen_outputs(raw_stdout: str) -> tuple[MonitorGeometry, ...]:
    # verified-live: Plasma 6 `kscreen-doctor -j` may append extra trailing text after the JSON
    # object, so `raw_decode` reads the first complete JSON payload cleanly.
    stripped = raw_stdout.lstrip()
    if not stripped.startswith('{'):
        return ()
    try:
        payload, _ = json.JSONDecoder().raw_decode(stripped)
    except (ValueError, json.JSONDecodeError):
        return ()
    if not isinstance(payload, dict):
        return ()
    raw_outputs = payload.get('outputs')
    if not isinstance(raw_outputs, list):
        return ()

    monitors: list[MonitorGeometry] = []
    for output in raw_outputs:
        if not isinstance(output, dict) or not output.get('enabled'):
            continue
        name = str(output.get('name') or '').strip() or f'output-{len(monitors)}'
        pos = output.get('pos') if isinstance(output.get('pos'), dict) else {}
        size = output.get('size') if isinstance(output.get('size'), dict) else {}
        current_mode_id = output.get('currentModeId')
        modes = output.get('modes') if isinstance(output.get('modes'), list) else []
        current_mode = next(
            (
                mode
                for mode in modes
                if isinstance(mode, dict) and mode.get('id') == current_mode_id
            ),
            None,
        )
        mode_size = (
            current_mode.get('size')
            if isinstance(current_mode, dict) and isinstance(current_mode.get('size'), dict)
            else {}
        )
        width = _parse_positive_int(size.get('width')) or _parse_positive_int(
            mode_size.get('width')
        )
        height = _parse_positive_int(size.get('height')) or _parse_positive_int(
            mode_size.get('height')
        )
        if width is None or height is None:
            continue
        x = _parse_int(pos.get('x'), default=0)
        y = _parse_int(pos.get('y'), default=0)
        raw_scale = output.get('scale')
        scale_num = (
            float(raw_scale)
            if isinstance(raw_scale, (int, float))
            and not isinstance(raw_scale, bool)
            and math.isfinite(raw_scale)
            and raw_scale > 0
            else MINIMUM_UI_SCALE
        )
        refresh_rate: int | None = None
        if isinstance(current_mode, dict):
            raw_rate = current_mode.get('refreshRate')
            if (
                isinstance(raw_rate, (int, float))
                and not isinstance(raw_rate, bool)
                and math.isfinite(raw_rate)
                and raw_rate > 0
            ):
                refresh_rate = clamp_refresh_rate(round(raw_rate))
        primary = bool(output.get('primary')) or output.get('priority') == 1
        monitors.append(
            MonitorGeometry(
                name=name,
                x=x,
                y=y,
                width=width,
                height=height,
                scale=clamp_ui_scale(scale_num),
                refresh_rate=refresh_rate,
                primary=primary,
            )
        )
    return tuple(monitors)


def query_kscreen_monitors() -> tuple[MonitorGeometry, ...]:
    now = time.monotonic()
    if _KSCREEN_CACHE:
        cached_at, cached_run, cached_which, cached_monitors = _KSCREEN_CACHE[0]
        if (
            (now - cached_at) < KSCREEN_CACHE_TTL_SECONDS
            and cached_run is subprocess.run
            and cached_which is shutil.which
        ):
            return cached_monitors
    if shutil.which(KSCREEN_EXECUTABLE) is None:
        return ()
    try:
        completed = subprocess.run(
            [KSCREEN_EXECUTABLE, '-j'],
            check=False,
            capture_output=True,
            text=True,
            timeout=KSCREEN_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    monitors = parse_kscreen_outputs(getattr(completed, 'stdout', '') or '')
    _KSCREEN_CACHE[:] = [(now, subprocess.run, shutil.which, monitors)]
    return monitors


def _contains_point(x: int, y: int, width: int, height: int, px: float, py: float) -> bool:
    return x <= px < x + width and y <= py < y + height


def _distance_sq_to_rect(x: int, y: int, width: int, height: int, px: float, py: float) -> float:
    clamped_x = min(max(px, float(x)), float(x + width))
    clamped_y = min(max(py, float(y)), float(y + height))
    dx = px - clamped_x
    dy = py - clamped_y
    return dx * dx + dy * dy


def monitor_for_window(
    monitors: Sequence[MonitorGeometry],
    window_pos: tuple[int, int] | None = None,
    window_size: tuple[int, int] | None = None,
    display_index: int | None = None,
    desktop_sizes: Sequence[tuple[int, int]] | None = None,
) -> MonitorGeometry | None:
    if not monitors:
        return None
    if len(monitors) == 1:
        return monitors[0]

    # verified-live: Plasma XWayland may place outputs in logical coordinates while
    # reporting physical mode dimensions, so check both physical and logical spans.
    if window_pos is not None:
        w = window_size[0] if window_size is not None else 0
        h = window_size[1] if window_size is not None else 0
        center_x = window_pos[0] + w / 2.0
        center_y = window_pos[1] + h / 2.0
        for monitor in monitors:
            if _contains_point(
                monitor.x,
                monitor.y,
                monitor.logical_width,
                monitor.logical_height,
                center_x,
                center_y,
            ):
                return monitor
        for monitor in monitors:
            if _contains_point(
                monitor.x, monitor.y, monitor.width, monitor.height, center_x, center_y
            ):
                return monitor

    # verified-live: native Wayland compositors do not expose window.position, so match
    # SDL display index by desktop resolution when unique.
    if (
        display_index is not None
        and desktop_sizes is not None
        and 0 <= display_index < len(desktop_sizes)
    ):
        target_size = desktop_sizes[display_index]
        exact_matches = [
            monitor
            for monitor in monitors
            if target_size
            in ((monitor.width, monitor.height), (monitor.logical_width, monitor.logical_height))
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]

    if display_index is not None and 0 <= display_index < len(monitors):
        return monitors[display_index]

    if window_pos is not None:
        w = window_size[0] if window_size is not None else 0
        h = window_size[1] if window_size is not None else 0
        center_x = window_pos[0] + w / 2.0
        center_y = window_pos[1] + h / 2.0
        return min(
            monitors,
            key=lambda monitor: _distance_sq_to_rect(
                monitor.x, monitor.y, monitor.width, monitor.height, center_x, center_y
            ),
        )

    for monitor in monitors:
        if monitor.primary:
            return monitor
    return monitors[0]


def detect_display_for_window(
    window_pos: tuple[int, int] | None = None,
    window_size: tuple[int, int] | None = None,
    display_index: int | None = None,
    *,
    monitors: Sequence[MonitorGeometry] | None = None,
    desktop_sizes: Sequence[tuple[int, int]] | None = None,
    refresh_rates: Sequence[int] | None = None,
) -> DisplaySnapshot:
    environment = dict(os.environ)
    explicit_scale = scale_factor_from_environment(
        environment, keys=(EXPLICIT_SCALE_ENVIRONMENT_KEY,)
    )
    resolved_monitors = tuple(monitors) if monitors is not None else query_kscreen_monitors()
    matched_monitor = monitor_for_window(
        resolved_monitors,
        window_pos=window_pos,
        window_size=window_size,
        display_index=display_index,
        desktop_sizes=desktop_sizes,
    )

    scale: float
    if explicit_scale is not None:
        scale = explicit_scale
    elif matched_monitor is not None:
        scale = matched_monitor.scale
    else:
        toolkit_scale = scale_factor_from_environment(environment, keys=SCALE_ENVIRONMENT_KEYS[1:])
        if toolkit_scale is not None:
            scale = toolkit_scale
        else:
            dots_per_inch = xft_dots_per_inch()
            scale = (
                clamp_ui_scale(dots_per_inch / REFERENCE_DPI)
                if dots_per_inch is not None
                else MINIMUM_UI_SCALE
            )

    refresh_rate: int | None = None
    if matched_monitor is not None and matched_monitor.refresh_rate is not None:
        refresh_rate = matched_monitor.refresh_rate
    elif (
        display_index is not None
        and refresh_rates is not None
        and 0 <= display_index < len(refresh_rates)
        and refresh_rates[display_index] > 0
    ):
        refresh_rate = clamp_refresh_rate(int(refresh_rates[display_index]))

    return DisplaySnapshot(scale_factor=scale, refresh_rate=refresh_rate, monitor=matched_monitor)


def parse_number(raw_value: str) -> float | None:
    try:
        return float(raw_value)
    except ValueError:
        return None


def _parse_int(value: object, *, default: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return round(value)


def _parse_positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    parsed = round(value)
    return parsed if parsed > 0 else None


@lru_cache(maxsize=1)
def detect_scale_factor() -> float:
    return detect_display_for_window().scale_factor
