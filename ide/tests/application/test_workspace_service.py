from dandy_ide.application.workspace_service import (
    STATS_REFRESH_SECONDS,
    WorkspaceService,
)
from dandy_ide.domain.workspace import PanelViewState, SystemStats


class FakeStatsRepository:
    def __init__(self, readings: list[SystemStats]) -> None:
        self._readings = list(readings)
        self._index = 0

    def read(self) -> SystemStats:
        reading = self._readings[min(self._index, len(self._readings) - 1)]
        self._index += 1
        return reading


def test_workspace_service_panel_switch_and_stats_poll() -> None:
    repo = FakeStatsRepository(
        [
            SystemStats(memory=30.0, processor_percent=10.0),
            SystemStats(memory=60.0, processor_percent=50.0),
        ]
    )
    svc = WorkspaceService(repo)
    assert STATS_REFRESH_SECONDS == 2.0
    assert svc.stats.memory == 30.0
    assert svc.workspace.view_state("explore") == PanelViewState.FULL

    assert svc.select_panel("spec") is True
    assert svc.workspace.view_state("spec") == PanelViewState.FULL
    assert svc.workspace.view_state("discover") == PanelViewState.INFO

    svc.tick(STATS_REFRESH_SECONDS)
    assert svc.target_stats.memory == 45.0
    assert svc.is_stats_animating is True
    svc.tick(0.25)
    assert 30.0 < svc.stats.memory < 45.0

    for _ in range(4):
        svc.tick(STATS_REFRESH_SECONDS)
    assert svc.target_stats.memory == 60.0
    for _ in range(30):
        svc.tick(0.1)
    assert svc.stats.memory == 60.0
    assert svc.is_stats_animating is False


def test_workspace_service_overlays_are_mutually_exclusive() -> None:
    repo = FakeStatsRepository(
        [
            SystemStats(memory=25.0, processor_percent=10.0),
            SystemStats(memory=75.0, processor_percent=70.0),
        ]
    )
    svc = WorkspaceService(repo)
    assert svc.toggle_settings() is True
    assert svc.settings.open
    assert svc.toggle_connection_dropdown() is True
    assert svc.workspace.connection_dropdown_open
    assert not svc.settings.open
    assert svc.toggle_system_dropdown() is True
    assert svc.workspace.system_dropdown_open
    assert not svc.workspace.connection_dropdown_open
    assert not svc.settings.open

    svc.refresh_stats()
    assert svc.target_stats.memory == 50.0
    assert svc.target_stats.processor_percent == 40.0

    assert svc.toggle_settings() is True
    assert not svc.workspace.system_dropdown_open
