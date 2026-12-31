from pathlib import Path

import pygame
import pytest

from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.infrastructure.diagnostics.sink import get_diagnostic_sink
from dandy_ide.infrastructure.system_wake import SystemWakeDetector
from dandy_ide.presentation.composition import default_service
from dandy_ide.presentation.workspace_app import WorkspaceApp


def test_system_wake_detector_fires_only_on_sleep_gap() -> None:
    wall = [1_000.0]
    mono = [100.0]
    wake_calls: list[float | None] = []

    def _on_wake(*, sleep_started_before: float | None = None) -> int:
        wake_calls.append(sleep_started_before)
        return 2

    detector = SystemWakeDetector(
        threshold_seconds=15.0,
        wall_clock=lambda: wall[0],
        monotonic_clock=lambda: mono[0],
        on_wake=_on_wake,
    )

    # Normal 1-second tick: no wake
    wall[0] += 1.0
    mono[0] += 1.0
    assert detector.check() is None
    assert wake_calls == []

    # Backward NTP step: no wake
    wall[0] -= 30.0
    mono[0] += 1.0
    assert detector.check() is None
    assert wake_calls == []

    # 120s OS suspend: wall jumps 120s while monotonic advances 0.05s
    wall[0] += 120.0
    mono[0] += 0.05
    event = detector.check()
    assert event is not None
    assert event.slept_seconds == pytest.approx(119.95)
    assert event.interrupted_connections == 2
    assert len(wake_calls) == 1
    assert any(
        rec.source == 'SystemWakeDetector' and '2 active connection' in rec.message
        for rec in get_diagnostic_sink().snapshot()
    )


def test_workspace_app_logs_console_notice_on_system_wake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    wall = [2_000.0]
    mono = [50.0]

    service = default_service(project_arg=str(tmp_path))
    app = WorkspaceApp(fps=0, service=service)
    try:
        app._wake_detector = SystemWakeDetector(
            threshold_seconds=15.0,
            wall_clock=lambda: wall[0],
            monotonic_clock=lambda: mono[0],
            on_wake=lambda **_kw: 1,
        )
        app.run_frame(0.016)
        assert not any(
            'Woke from sleep' in entry.message for entry in service.console.console.entries
        )

        wall[0] += 90.0
        mono[0] += 0.02
        app.run_frame(0.016)
        assert any(
            entry.kind == ConsoleEntryKind.SYSTEM and 'Woke from sleep' in entry.message
            for entry in service.console.console.entries
        )
    finally:
        app.close()
        pygame.quit()
