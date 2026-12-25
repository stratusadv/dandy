from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

import pygame

from dandy_ide.infrastructure.display_refresh import detect_refresh_rate_for_display
from dandy_ide.infrastructure.display_scale import (
    DisplaySnapshot,
    MonitorGeometry,
    detect_display_for_window,
)
from dandy_ide.infrastructure.scale import rescale_window_geometry

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService

DisplayProbe = Callable[
    [tuple[int, int] | None, tuple[int, int] | None, int | None], DisplaySnapshot | None
]


def sdl_desktop_sizes() -> list[tuple[int, int]]:
    if not pygame.display.get_init():
        return []
    getter = getattr(pygame.display, 'get_desktop_sizes', None)
    if getter is None:
        return []
    try:
        return [(int(w), int(h)) for w, h in getter()]
    except (pygame.error, TypeError, ValueError):
        return []


def sdl_refresh_rates() -> list[int]:
    if not pygame.display.get_init():
        return []
    getter = getattr(pygame.display, 'get_desktop_refresh_rates', None)
    if getter is None:
        return []
    try:
        return [int(rate) for rate in getter()]
    except (pygame.error, TypeError, ValueError):
        return []


def default_display_probe(
    window_pos: tuple[int, int] | None,
    window_size: tuple[int, int] | None,
    display_index: int | None,
) -> DisplaySnapshot:
    desktop_sizes = sdl_desktop_sizes()
    refresh_rates = sdl_refresh_rates()
    snapshot = detect_display_for_window(
        window_pos=window_pos,
        window_size=window_size,
        display_index=display_index,
        desktop_sizes=desktop_sizes,
        refresh_rates=refresh_rates,
    )
    if snapshot.refresh_rate is None:
        fallback_rate = detect_refresh_rate_for_display(display_index)
        return DisplaySnapshot(
            scale_factor=snapshot.scale_factor, refresh_rate=fallback_rate, monitor=snapshot.monitor
        )
    return snapshot


def monitor_bounds_in_window_coords(
    monitor: MonitorGeometry | None,
) -> tuple[int, int, int, int] | None:
    if monitor is None:
        return None
    desktop_sizes = sdl_desktop_sizes()
    # verified-live: native Wayland windows size in logical pixels while X11/XWayland client-scaled
    # windows size in physical pixels; match whichever matches SDL's reported desktop size.
    if (monitor.logical_width, monitor.logical_height) in desktop_sizes and (
        monitor.width,
        monitor.height,
    ) not in desktop_sizes:
        return (monitor.x, monitor.y, monitor.logical_width, monitor.logical_height)
    return monitor.bounds


def capture_window_position(window: object) -> tuple[int, int] | None:
    try:
        position = getattr(window, 'position', None)
        if isinstance(position, tuple) and len(position) == 2:
            return (int(position[0]), int(position[1]))
    except pygame.error:
        pass
    return None


class DisplaySyncController:
    """Tracks display scale, refresh rate, and monitor transitions for ``WorkspaceApp``."""

    def __init__(self, *, probe: DisplayProbe | None, minimum_window_size: tuple[int, int]) -> None:
        self.probe = probe
        self.minimum_window_size = minimum_window_size
        self.last_display_index: int | None = None
        self.last_monitor_name: str | None = None
        self.last_display_check_at: float = 0.0
        self.pending_display_check_at: float | None = None
        self.initial_display_synced: bool = False

    def sync_for_window(
        self,
        *,
        window: object,
        service: IdeService,
        is_maximized: bool,
        is_fullscreen: bool,
        windowed_size: tuple[int, int],
        windowed_position: tuple[int, int] | None,
        sync_surface: Callable[[], None],
        allow_resize: bool = True,
        display_index: int | None = None,
    ) -> tuple[bool, tuple[int, int], tuple[int, int] | None]:
        if self.probe is None:
            return False, windowed_size, windowed_position

        self.last_display_check_at = time.monotonic()
        current_pos = capture_window_position(window)
        raw_size = getattr(window, 'size', windowed_size)
        min_w, min_h = self.minimum_window_size
        current_size = (max(min_w, int(raw_size[0])), max(min_h, int(raw_size[1])))
        resolved_index = display_index if display_index is not None else self.last_display_index
        snapshot = self.probe(current_pos, current_size, resolved_index)
        if snapshot is None:
            return False, windowed_size, windowed_position

        old_scale = service.settings.ui_scale
        old_monitor_name = self.last_monitor_name
        changed = service.update_detected_display(
            scale_factor=snapshot.scale_factor, refresh_rate=snapshot.refresh_rate
        )
        new_scale = service.settings.ui_scale
        new_monitor_name = (
            snapshot.monitor.name if snapshot.monitor is not None else old_monitor_name
        )
        monitor_switched = (
            new_monitor_name is not None
            and old_monitor_name is not None
            and new_monitor_name != old_monitor_name
        )
        scale_changed = abs(new_scale - old_scale) > 1e-4

        updated_size = windowed_size
        updated_pos = windowed_position
        if allow_resize and (scale_changed or monitor_switched):
            monitor_bounds = monitor_bounds_in_window_coords(snapshot.monitor)
            if is_maximized or is_fullscreen:
                updated_size, updated_pos = rescale_window_geometry(
                    windowed_size,
                    windowed_position,
                    old_scale,
                    new_scale,
                    minimum_size=self.minimum_window_size,
                    monitor_bounds=monitor_bounds,
                )
            else:
                target_size, target_pos = rescale_window_geometry(
                    current_size,
                    current_pos,
                    old_scale,
                    new_scale,
                    minimum_size=self.minimum_window_size,
                    monitor_bounds=monitor_bounds,
                )
                if target_size != current_size:
                    with contextlib.suppress(pygame.error):
                        window.size = target_size  # type: ignore[attr-defined]
                if target_pos is not None and current_pos is not None and target_pos != current_pos:
                    with contextlib.suppress(pygame.error):
                        window.position = target_pos  # type: ignore[attr-defined]
                after_size = getattr(window, 'size', target_size)
                updated_size = (max(min_w, int(after_size[0])), max(min_h, int(after_size[1])))
                updated_pos = capture_window_position(window)
            sync_surface()

        if scale_changed and self.initial_display_synced:
            pct = round(new_scale * 100)
            suffix = f' ({new_monitor_name})' if new_monitor_name else ''
            service.show_notice(f'UI scale: {pct}%{suffix}')

        self.initial_display_synced = True
        if new_monitor_name is not None:
            self.last_monitor_name = new_monitor_name
        return (changed or scale_changed), updated_size, updated_pos
