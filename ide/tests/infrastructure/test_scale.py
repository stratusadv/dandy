import pytest

from dandy_ide.infrastructure.scale import (
    DEFAULT_WINDOW_SIZE,
    MINIMUM_PIXEL_SIZE,
    rescale_window_geometry,
    scaled_pixel,
    scaled_window_size,
)


def test_scaled_pixel_scales_a_design_value():
    assert scaled_pixel(10, 1.0) == 10
    assert scaled_pixel(16, 1.25) == 20
    assert scaled_pixel(1280, 2.0) == 2560


def test_scaled_pixel_resolves_a_half_pixel_toward_the_even_neighbour():
    assert scaled_pixel(10, 1.25) == 12
    assert scaled_pixel(2.5, 1.0) == 2
    assert scaled_pixel(3.5, 1.0) == 4


@pytest.mark.parametrize('value', [0.0, 0.2, 0.6, 0.9])
def test_scaled_pixel_never_rounds_away_a_visible_pixel(value):
    assert scaled_pixel(value, 1.0) == MINIMUM_PIXEL_SIZE


def test_scaled_window_size_scales_both_axes():
    assert scaled_window_size(DEFAULT_WINDOW_SIZE, 1.25) == (1600, 1000)


def test_scaled_window_size_keeps_a_collapsed_axis_visible():
    assert scaled_window_size((10, 4), 0.0) == (MINIMUM_PIXEL_SIZE, MINIMUM_PIXEL_SIZE)


def test_default_window_size_is_untouched_at_desktop_scale_one():
    assert scaled_window_size(DEFAULT_WINDOW_SIZE, 1.0) == DEFAULT_WINDOW_SIZE


def test_rescale_window_geometry_preserves_logical_size_and_clamps_to_monitor():
    size, pos = rescale_window_geometry(
        current_size=(2240, 1400),
        current_pos=(200, 100),
        old_scale=1.75,
        new_scale=1.25,
        monitor_bounds=(0, 0, 3840, 2160),
    )
    assert size == (1600, 1000)
    assert pos == (520, 300)

    clamped_size, clamped_pos = rescale_window_geometry(
        current_size=(2400, 1600),
        current_pos=(2900, 900),
        old_scale=1.0,
        new_scale=1.0,
        monitor_bounds=(1920, 0, 1920, 1080),
    )
    assert clamped_size[0] <= 1920 - 48
    assert clamped_size[1] <= 1080 - 80
    assert clamped_pos is not None
    assert 1920 <= clamped_pos[0] <= 1920 + 1920 - clamped_size[0]
    assert 0 <= clamped_pos[1] <= 1080 - clamped_size[1]
