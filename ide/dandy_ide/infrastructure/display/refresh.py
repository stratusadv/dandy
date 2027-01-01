import os
from collections.abc import Iterable, Mapping

import pygame

from dandy_ide.domain.settings import DEFAULT_REFRESH_RATE, MINIMUM_REFRESH_RATE, clamp_refresh_rate

REFRESH_RATE_ENVIRONMENT_KEY = 'DANDY_REFRESH_RATE'


def refresh_rate_from_environment(environment_values: Mapping[str, str]) -> int | None:
    raw_value = environment_values.get(REFRESH_RATE_ENVIRONMENT_KEY)
    if not raw_value:
        return None
    cleaned = raw_value.strip().lower().removesuffix('hz').removesuffix('fps').strip()
    try:
        parsed = float(cleaned)
    except ValueError:
        return None
    if parsed <= 0:
        return None
    return clamp_refresh_rate(round(parsed))


def select_refresh_rate(rates: Iterable[int]) -> int | None:
    valid = [int(rate) for rate in rates if int(rate) >= MINIMUM_REFRESH_RATE]
    if not valid:
        return None
    return clamp_refresh_rate(max(valid))


def desktop_refresh_rates() -> list[int]:
    # Declared best-effort boundary (verified-live): pygame display may be uninitialized
    # (e.g. headless MCP) or dummy SDL backends may return 0/empty rates; fall back to 60 Hz.
    if not pygame.display.get_init():
        return []
    getter = getattr(pygame.display, 'get_desktop_refresh_rates', None)
    if getter is None:
        return []
    try:
        return [int(rate) for rate in getter()]
    except (pygame.error, TypeError, ValueError):
        return []


def detect_refresh_rate() -> int:
    environment_rate = refresh_rate_from_environment(os.environ)
    if environment_rate is not None:
        return environment_rate
    detected = select_refresh_rate(desktop_refresh_rates())
    if detected is not None:
        return detected
    return DEFAULT_REFRESH_RATE


def detect_refresh_rate_for_display(display_index: int | None = None) -> int:
    environment_rate = refresh_rate_from_environment(os.environ)
    if environment_rate is not None:
        return environment_rate
    rates = desktop_refresh_rates()
    if (
        display_index is not None
        and 0 <= display_index < len(rates)
        and rates[display_index] >= MINIMUM_REFRESH_RATE
    ):
        return clamp_refresh_rate(rates[display_index])
    detected = select_refresh_rate(rates)
    if detected is not None:
        return detected
    return DEFAULT_REFRESH_RATE
