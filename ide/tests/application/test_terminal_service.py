from pathlib import Path

from dandy_ide.application.terminal_service import TerminalService
from dandy_ide.domain.terminal import TerminalStatus
from dandy_ide.infrastructure.terminal import NoopPtySpawner


def test_terminal_service_is_scoped_per_project(tmp_path: Path) -> None:
    proj_a = tmp_path / 'alpha'
    proj_b = tmp_path / 'beta'
    proj_a.mkdir()
    proj_b.mkdir()

    spawner = NoopPtySpawner()
    service = TerminalService(project_root=proj_a, spawner=spawner)
    service.open(animated=False)
    assert len(service.tabs) == 1
    pane_a = service.active_pane
    assert pane_a is not None
    spawner.spawned[0].push_output(b'hello from alpha\r\n')
    service.poll()
    assert 'hello from alpha' in service.snapshot_for_agent()['tabs'][0]['panes'][0]['output']

    # Switch to project B: alpha's process stays alive and beta gets its own workspace
    service.set_project_root(proj_b)
    assert len(service.tabs) == 1
    pane_b = service.active_pane
    assert pane_b is not None
    assert pane_b.pane_id != pane_a.pane_id
    assert spawner.spawned[0].is_alive is True

    # Switch back to project A: restores alpha's tab and output
    service.set_project_root(proj_a)
    assert service.active_pane is not None
    assert service.active_pane.pane_id == pane_a.pane_id
    assert 'hello from alpha' in service.snapshot_for_agent()['tabs'][0]['panes'][0]['output']

    service.close()
    assert all(not proc.is_alive for proc in spawner.spawned)


def test_terminal_service_tabs_splits_search_and_venv(tmp_path: Path) -> None:
    spawner = NoopPtySpawner()
    service = TerminalService(project_root=tmp_path, spawner=spawner, auto_activate_venv=True)
    service.open(animated=False)
    assert spawner.spawn_requests[0]['activate_venv'] is True

    right = service.split_active_pane()
    assert right is not None
    assert service.active_tab is not None
    assert len(service.active_tab.panes) == 2

    spawner.spawned[1].push_output(b'alpha line\r\nneedle match here\r\n')
    service.poll()
    service.open_search()
    service.set_search_query('needle')
    assert len(service.workspace.search.matches) == 1

    # Resize propagates to PTY process
    assert service.resize_pane(right.pane_id, 100, 28) is True
    assert spawner.spawned[1].resized[-1] == (100, 28)

    # Close split pane leaves first pane open; close last pane collapses drawer
    service.close_pane(right.pane_id)
    assert len(service.active_tab.panes) == 1
    assert service.is_open is True
    service.close_pane()
    assert service.is_open is False
    service.close()


def test_exited_split_pane_auto_closes_and_focuses_remaining_pane(tmp_path: Path) -> None:
    spawner = NoopPtySpawner()
    service = TerminalService(project_root=tmp_path, spawner=spawner)
    service.open(animated=False)
    left_pane = service.active_pane
    assert left_pane is not None

    right_pane = service.split_active_pane()
    assert right_pane is not None
    assert service.active_tab is not None
    assert len(service.active_tab.panes) == 2
    assert service.active_pane is right_pane

    # Exiting the active split pane automatically closes it and focuses the remaining pane
    spawner.spawned[1].mark_exited(0)
    assert service.poll() is True
    assert len(service.active_tab.panes) == 1
    assert service.active_pane is left_pane
    assert left_pane.exited is False

    # Exiting the sole remaining pane keeps it open with exited=True so Restart is offered
    spawner.spawned[0].mark_exited(1)
    assert service.poll() is True
    assert len(service.active_tab.panes) == 1
    assert left_pane.exited is True
    assert left_pane.exit_code == 1
    service.close()


def test_exited_tab_auto_closes_and_focuses_other_tab(tmp_path: Path) -> None:
    spawner = NoopPtySpawner()
    service = TerminalService(project_root=tmp_path, spawner=spawner)
    service.open(animated=False)
    first_tab = service.active_tab
    assert first_tab is not None
    first_pane = first_tab.active_pane
    assert first_pane is not None

    second_tab = service.new_tab()
    assert len(service.tabs) == 2
    assert service.active_tab is second_tab

    # Exiting the active second tab closes it and focuses the remaining first tab
    spawner.spawned[1].mark_exited(0)
    assert service.poll() is True
    assert len(service.tabs) == 1
    assert service.active_tab is first_tab
    assert service.active_pane is first_pane
    assert first_pane.exited is False

    # Exiting the sole remaining tab keeps it open with exited=True so Restart is offered
    spawner.spawned[0].mark_exited(2)
    assert service.poll() is True
    assert len(service.tabs) == 1
    assert first_pane.exited is True
    assert first_pane.exit_code == 2
    service.close()


def test_terminal_service_tracks_bel_sound_trigger(tmp_path: Path) -> None:
    spawner = NoopPtySpawner()
    service = TerminalService(project_root=tmp_path, spawner=spawner)
    service.open(animated=False)
    assert service.consume_bell_triggered() is False

    spawner.spawned[0].push_output(b'ping\x07\r\n')
    assert service.poll() is True
    assert service.consume_bell_triggered() is True
    assert service.consume_bell_triggered() is False
    service.close()


def test_terminal_tab_status_tracks_busy_error_and_idle_via_osc_and_foreground_child(
    tmp_path: Path,
) -> None:
    spawner = NoopPtySpawner()
    service = TerminalService(project_root=tmp_path, spawner=spawner)
    service.open(animated=False)
    tab = service.active_tab
    assert tab is not None
    pane = tab.active_pane
    assert pane is not None
    assert tab.status == TerminalStatus.IDLE

    # OSC 133 command start -> BUSY, non-zero end -> ERROR, zero end -> IDLE
    spawner.spawned[0].push_output(b'\x1b]133;C\x07')
    assert service.poll() is True
    assert tab.status == TerminalStatus.BUSY

    spawner.spawned[0].push_output(b'\x1b]133;D;1\x07')
    assert service.poll() is True
    assert tab.status == TerminalStatus.ERROR

    spawner.spawned[0].push_output(b'\x1b]133;D;0\x07')
    assert service.poll() is True
    assert tab.status == TerminalStatus.IDLE

    # OSC 3008 (systemd Linux shell integration) start -> BUSY, failure -> ERROR, success -> IDLE
    spawner.spawned[0].push_output(b'\x1b]3008;start=abc;type=command\x1b\\')
    assert service.poll() is True
    assert tab.status == TerminalStatus.BUSY

    spawner.spawned[0].push_output(b'\x1b]3008;end=abc;exit=failure;status=2\x1b\\')
    assert service.poll() is True
    assert tab.status == TerminalStatus.ERROR

    # Foreground child starts -> BUSY (and clears stale non-zero exit code); finishes -> IDLE
    spawner.spawned[0].foreground_busy = True
    assert service.poll() is True
    assert tab.status == TerminalStatus.BUSY

    spawner.spawned[0].foreground_busy = False
    assert service.poll() is True
    assert tab.status == TerminalStatus.IDLE

    # Multi-pane tab prioritizes BUSY over ERROR over IDLE
    right = service.split_active_pane()
    assert right is not None
    spawner.spawned[1].push_output(b'\x1b]133;D;1\x07')
    service.poll()
    assert tab.status == TerminalStatus.ERROR

    spawner.spawned[0].foreground_busy = True
    service.poll()
    assert tab.status == TerminalStatus.BUSY

    # Exited sole pane with non-zero exit code reports ERROR
    service.close_pane(right.pane_id)
    spawner.spawned[0].mark_exited(127)
    service.poll()
    assert tab.status == TerminalStatus.ERROR
    service.close()
