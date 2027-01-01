from types import SimpleNamespace

import pytest

from dandy_ide.domain.settings import MAXIMUM_UI_SCALE, MINIMUM_UI_SCALE
from dandy_ide.infrastructure.display import scale as display_scale
from dandy_ide.infrastructure.display.scale import (
    SCALE_ENVIRONMENT_KEYS,
    detect_scale_factor,
    scale_factor_from_environment,
    xft_dots_per_inch,
)


@pytest.fixture
def clean_cache():
    detect_scale_factor.cache_clear()
    yield
    detect_scale_factor.cache_clear()


def clear_environment(monkeypatch):
    for key in SCALE_ENVIRONMENT_KEYS:
        monkeypatch.delenv(key, raising=False)


def stub_xrdb(monkeypatch, stdout=None, error=None):
    def fake_run(command, **kwargs):
        if error is not None:
            raise error
        return SimpleNamespace(stdout=stdout)

    monkeypatch.setattr(display_scale.subprocess, 'run', fake_run)


def test_environment_variables_are_read_in_order():
    assert scale_factor_from_environment({'DANDY_UI_SCALE': '1.5'}) == 1.5
    assert scale_factor_from_environment({'GDK_SCALE': '2', 'QT_SCALE_FACTOR': '1'}) == 2.0
    assert scale_factor_from_environment({}) is None


def test_environment_values_are_clamped_and_garbage_skipped():
    assert scale_factor_from_environment({'DANDY_UI_SCALE': '9'}) == MAXIMUM_UI_SCALE
    assert (
        scale_factor_from_environment({'DANDY_UI_SCALE': 'junk', 'QT_SCALE_FACTOR': '1.5'}) == 1.5
    )


def test_xft_dpi_is_read_from_the_x_resource_database(monkeypatch):
    stub_xrdb(monkeypatch, stdout='Xft.dpi:\t120\nXft.hinting:\t1\n')
    assert xft_dots_per_inch() == 120.0


def test_xft_dpi_without_a_usable_value_means_no_signal(monkeypatch):
    stub_xrdb(monkeypatch, stdout='Xft.hinting:\t1\n')
    assert xft_dots_per_inch() is None
    stub_xrdb(monkeypatch, stdout='Xft.dpi:\tsteady\n')
    assert xft_dots_per_inch() is None
    stub_xrdb(monkeypatch, error=FileNotFoundError('no xrdb'))
    assert xft_dots_per_inch() is None


def test_detect_falls_back_to_one_without_any_signal(monkeypatch, clean_cache):
    clear_environment(monkeypatch)
    stub_xrdb(monkeypatch, stdout='')
    assert detect_scale_factor() == MINIMUM_UI_SCALE


def test_detect_divides_xft_dpi_by_the_ninety_six_reference(monkeypatch, clean_cache):
    clear_environment(monkeypatch)
    stub_xrdb(monkeypatch, stdout='Xft.dpi:\t120\n')
    assert detect_scale_factor() == 1.25


def test_detect_prefers_the_explicit_environment(monkeypatch, clean_cache):
    monkeypatch.setenv('DANDY_UI_SCALE', '2')
    stub_xrdb(monkeypatch, stdout='Xft.dpi:\t120\n')
    assert detect_scale_factor() == 2.0


def test_parse_kscreen_outputs_extracts_enabled_monitors_with_trailing_data():
    raw = (
        '{"outputs": ['
        '{"name": "eDP-1", "enabled": false, "scale": 1.75, "pos": {"x": 0, "y": 0}, '
        '"size": {"width": 2880, "height": 1800}, "currentModeId": "1", '
        '"modes": [{"id": "1", "refreshRate": 120}]}, '
        '{"name": "DP-1", "enabled": true, "priority": 1, "scale": 1.25, "pos": {"x": 0, "y": 0}, '
        '"size": {"width": 3840, "height": 2160}, "currentModeId": "27", '
        '"modes": [{"id": "27", "refreshRate": 59.997}]}, '
        '{"name": "HDMI-1", "enabled": true, "priority": 2, "scale": 1.0, "pos": {"x": 3072, "y": 0}, '
        '"size": {"width": 1920, "height": 1080}, "currentModeId": "2", '
        '"modes": [{"id": "2", "refreshRate": 144.0}]}'
        ']}\nextra trailing output\n'
    )
    monitors = display_scale.parse_kscreen_outputs(raw)
    assert len(monitors) == 2
    assert monitors[0].name == 'DP-1'
    assert monitors[0].scale == 1.25
    assert monitors[0].refresh_rate == 60
    assert monitors[0].primary is True
    assert monitors[1].name == 'HDMI-1'
    assert monitors[1].scale == 1.0
    assert monitors[1].refresh_rate == 144


def test_monitor_for_window_and_detect_display_for_window_follow_active_monitor(monkeypatch):
    clear_environment(monkeypatch)
    laptop = display_scale.MonitorGeometry(
        name='eDP-1', x=0, y=0, width=2880, height=1800, scale=1.75, refresh_rate=120, primary=True
    )
    external = display_scale.MonitorGeometry(
        name='DP-1',
        x=1646,
        y=0,
        width=3840,
        height=2160,
        scale=1.25,
        refresh_rate=60,
        primary=False,
    )

    snap_laptop = display_scale.detect_display_for_window(
        window_pos=(100, 100), window_size=(1000, 700), monitors=(laptop, external)
    )
    assert snap_laptop.scale_factor == 1.75
    assert snap_laptop.refresh_rate == 120
    assert snap_laptop.monitor == laptop

    snap_external = display_scale.detect_display_for_window(
        window_pos=(2000, 200), window_size=(1200, 800), monitors=(laptop, external)
    )
    assert snap_external.scale_factor == 1.25
    assert snap_external.refresh_rate == 60
    assert snap_external.monitor == external

    snap_wayland = display_scale.detect_display_for_window(
        window_pos=None,
        window_size=(1200, 800),
        display_index=1,
        monitors=(laptop, external),
        desktop_sizes=[
            (laptop.logical_width, laptop.logical_height),
            (external.logical_width, external.logical_height),
        ],
    )
    assert snap_wayland.monitor == external
    assert snap_wayland.scale_factor == 1.25

    monkeypatch.setenv('QT_SCALE_FACTOR', '2')
    snap_monitor_wins = display_scale.detect_display_for_window(
        window_pos=(2000, 200), window_size=(1200, 800), monitors=(laptop, external)
    )
    assert snap_monitor_wins.scale_factor == 1.25

    monkeypatch.setenv('DANDY_UI_SCALE', '1.5')
    snap_explicit = display_scale.detect_display_for_window(
        window_pos=(2000, 200), window_size=(1200, 800), monitors=(laptop, external)
    )
    assert snap_explicit.scale_factor == 1.5
