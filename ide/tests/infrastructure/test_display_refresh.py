from dandy_ide.domain.settings import (
    DEFAULT_REFRESH_RATE,
    MAXIMUM_REFRESH_RATE,
    MINIMUM_REFRESH_RATE,
)
from dandy_ide.infrastructure.display_refresh import (
    detect_refresh_rate,
    detect_refresh_rate_for_display,
    refresh_rate_from_environment,
    select_refresh_rate,
)


def test_refresh_rate_from_environment_parses_and_clamps():
    assert refresh_rate_from_environment({}) is None
    assert refresh_rate_from_environment({"DANDY_REFRESH_RATE": "144"}) == 144
    assert refresh_rate_from_environment({"DANDY_REFRESH_RATE": "120hz"}) == 120
    assert refresh_rate_from_environment({"DANDY_REFRESH_RATE": "165 fps"}) == 165
    assert (
        refresh_rate_from_environment({"DANDY_REFRESH_RATE": "10"})
        == MINIMUM_REFRESH_RATE
    )
    assert (
        refresh_rate_from_environment({"DANDY_REFRESH_RATE": "999"})
        == MAXIMUM_REFRESH_RATE
    )
    assert refresh_rate_from_environment({"DANDY_REFRESH_RATE": "auto"}) is None
    assert refresh_rate_from_environment({"DANDY_REFRESH_RATE": "0"}) is None


def test_select_refresh_rate_prefers_highest_valid_monitor():
    assert select_refresh_rate([]) is None
    assert select_refresh_rate([0, -1, 15]) is None
    assert select_refresh_rate([60, 144, 60]) == 144
    assert select_refresh_rate([500]) == MAXIMUM_REFRESH_RATE


def test_detect_refresh_rate_prefers_env_then_desktop_then_default(monkeypatch):
    monkeypatch.setenv("DANDY_REFRESH_RATE", "165")
    assert detect_refresh_rate() == 165

    monkeypatch.delenv("DANDY_REFRESH_RATE", raising=False)
    monkeypatch.setattr(
        "dandy_ide.infrastructure.display_refresh.desktop_refresh_rates",
        lambda: [60, 240],
    )
    assert detect_refresh_rate() == 240

    monkeypatch.setattr(
        "dandy_ide.infrastructure.display_refresh.desktop_refresh_rates",
        lambda: [0],
    )
    assert detect_refresh_rate() == DEFAULT_REFRESH_RATE


def test_detect_refresh_rate_for_display_picks_target_monitor(monkeypatch):
    monkeypatch.delenv("DANDY_REFRESH_RATE", raising=False)
    monkeypatch.setattr(
        "dandy_ide.infrastructure.display_refresh.desktop_refresh_rates",
        lambda: [60, 144],
    )
    assert detect_refresh_rate_for_display(0) == 60
    assert detect_refresh_rate_for_display(1) == 144
    assert detect_refresh_rate_for_display(5) == 144
