import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from dandy_ide import __version__
from dandy_ide.presentation.launcher import (
    FOREGROUND_ENV_VAR,
    build_detached_command,
    detached_log_path,
    main,
    parse_args,
    should_detach,
    spawn_detached,
)


def test_parse_args_defaults_and_flags(capsys: pytest.CaptureFixture[str]) -> None:
    default_args = parse_args([])
    assert default_args.project is None
    assert default_args.foreground is False

    project_args = parse_args(["/tmp/demo"])
    assert project_args.project == "/tmp/demo"
    assert project_args.foreground is False

    fg_args = parse_args(["-f", "/tmp/demo"])
    assert fg_args.project == "/tmp/demo"
    assert fg_args.foreground is True

    dash_args = parse_args(["--foreground", "--", "-weird-dir"])
    assert dash_args.project == "-weird-dir"
    assert dash_args.foreground is True

    with pytest.raises(SystemExit) as exit_info:
        parse_args(["--version"])
    assert exit_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_should_detach_respects_flag_and_env() -> None:
    assert should_detach(parse_args([]), env={}) is True
    assert should_detach(parse_args(["--foreground"]), env={}) is False
    assert should_detach(parse_args(["-f"]), env={}) is False
    assert should_detach(parse_args([]), env={FOREGROUND_ENV_VAR: "1"}) is False
    assert should_detach(parse_args([]), env={FOREGROUND_ENV_VAR: "true"}) is False
    assert should_detach(parse_args([]), env={FOREGROUND_ENV_VAR: "0"}) is True


def test_build_detached_command() -> None:
    assert build_detached_command(None, executable="/usr/bin/python3") == [
        "/usr/bin/python3",
        "-m",
        "dandy_ide",
        "--foreground",
    ]
    assert build_detached_command("/tmp/proj", executable="/usr/bin/python3") == [
        "/usr/bin/python3",
        "-m",
        "dandy_ide",
        "--foreground",
        "--",
        "/tmp/proj",
    ]


def test_spawn_detached_sets_session_env_and_log_file(tmp_path: Path) -> None:
    recorded: dict[str, Any] = {}

    def fake_popen(command: list[str], **kwargs: Any) -> str:
        recorded["command"] = command
        recorded["kwargs"] = kwargs
        recorded["stdout_closed_during_popen"] = kwargs["stdout"].closed
        return "child-proc"

    log_file = tmp_path / "logs" / "dandy-ide.log"
    base_env = {"PATH": "/usr/bin"}
    result = spawn_detached(
        "/tmp/my-project",
        popen=fake_popen,
        log_path=log_file,
        executable="/opt/venv/bin/python",
        env=base_env,
    )

    assert result == "child-proc"
    assert recorded["command"] == [
        "/opt/venv/bin/python",
        "-m",
        "dandy_ide",
        "--foreground",
        "--",
        "/tmp/my-project",
    ]
    kwargs = recorded["kwargs"]
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.STDOUT
    assert kwargs["close_fds"] is True
    assert kwargs["env"][FOREGROUND_ENV_VAR] == "1"
    assert FOREGROUND_ENV_VAR not in base_env
    if os.name == "nt":
        assert "creationflags" in kwargs
    else:
        assert kwargs["start_new_session"] is True
    assert recorded["stdout_closed_during_popen"] is False
    assert kwargs["stdout"].closed is True
    assert log_file.is_file()


def test_spawn_detached_falls_back_to_devnull_when_log_unwritable(
    tmp_path: Path,
) -> None:
    recorded: dict[str, Any] = {}

    def fake_popen(command: list[str], **kwargs: Any) -> None:
        recorded["kwargs"] = kwargs

    unwritable_path = tmp_path / "is-a-dir"
    unwritable_path.mkdir()

    spawn_detached(None, popen=fake_popen, log_path=unwritable_path, env={})
    assert recorded["kwargs"]["stdout"] == subprocess.DEVNULL
    assert recorded["kwargs"]["stderr"] == subprocess.DEVNULL


def test_main_auto_detaches_unless_foreground(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(FOREGROUND_ENV_VAR, raising=False)
    calls: list[tuple[str, str | None]] = []

    main(
        ["/tmp/project"],
        spawn=lambda project: calls.append(("spawn", project)),
        run_app=lambda project: calls.append(("run", project)),
    )
    assert calls == [("spawn", "/tmp/project")]

    calls.clear()
    main(
        ["--foreground", "/tmp/project"],
        spawn=lambda project: calls.append(("spawn", project)),
        run_app=lambda project: calls.append(("run", project)),
    )
    assert calls == [("run", "/tmp/project")]

    calls.clear()
    monkeypatch.setenv(FOREGROUND_ENV_VAR, "1")
    main(
        ["/tmp/project"],
        spawn=lambda project: calls.append(("spawn", project)),
        run_app=lambda project: calls.append(("run", project)),
    )
    assert calls == [("run", "/tmp/project")]


def test_main_dispatches_mcp_subcommand() -> None:
    mcp_calls: list[list[str]] = []
    app_calls: list[str | None] = []

    main(
        ["mcp", "--transport", "streamable-http", "--project", "/tmp/demo"],
        spawn=lambda project: app_calls.append(project),
        run_app=lambda project: app_calls.append(project),
        run_mcp=lambda mcp_argv: mcp_calls.append(mcp_argv),
    )
    assert mcp_calls == [["--transport", "streamable-http", "--project", "/tmp/demo"]]
    assert app_calls == []

    main(
        ["--foreground", "--", "mcp"],
        spawn=lambda project: app_calls.append(project),
        run_app=lambda project: app_calls.append(project),
        run_mcp=lambda mcp_argv: mcp_calls.append(mcp_argv),
    )
    assert app_calls == ["mcp"]


def test_detached_log_path_respects_xdg_cache_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert detached_log_path() == tmp_path / "dandy" / "dandy-ide.log"


def test_launcher_import_does_not_import_heavy_modules() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, dandy_ide.presentation.launcher; "
                "forbidden = ('pygame', 'pydantic', 'requests', 'dandy_ide.domain.repositories'); "
                "loaded = [name for name in forbidden if name in sys.modules]; "
                "assert not loaded, f'unexpectedly imported: {loaded}'"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_spawn_detached_appends_log_and_rotates_when_oversized(tmp_path: Path) -> None:
    from dandy_ide.presentation.launcher import _rotate_log_if_oversized

    log_file = tmp_path / "dandy-ide.log"
    log_file.write_text("previous-crash-trace\n", encoding="utf-8")

    spawn_detached(
        None,
        popen=lambda *args, **kwargs: "child",
        log_path=log_file,
        env={},
    )
    content = log_file.read_text(encoding="utf-8")
    assert "previous-crash-trace" in content
    assert "dandy-ide" in content

    _rotate_log_if_oversized(log_file, max_bytes=10)
    rotated = tmp_path / "dandy-ide.log.1"
    assert rotated.is_file()
    assert "previous-crash-trace" in rotated.read_text(encoding="utf-8")


def test_spawn_detached_reports_crash_on_immediate_exit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log_file = tmp_path / "dandy-ide.log"

    class CrashingProc:
        def poll(self) -> int:
            return 1

    def fake_popen(command: list[str], **kwargs: Any) -> CrashingProc:
        kwargs["stdout"].write(b"RuntimeError: boom on boot\n")
        kwargs["stdout"].flush()
        return CrashingProc()

    with pytest.raises(SystemExit) as exit_info:
        spawn_detached(
            None,
            popen=fake_popen,
            log_path=log_file,
            env={},
            startup_check_seconds=0.2,
        )
    assert exit_info.value.code == 1
    stderr = capsys.readouterr().err
    assert "failed to start" in stderr
    assert "RuntimeError: boom on boot" in stderr


def test_instance_lock_prevents_overlap_and_hands_off_on_release(tmp_path: Path) -> None:
    import threading
    from dandy_ide.presentation.launcher import InstanceLock

    lock_file = tmp_path / "ide.lock"
    first = InstanceLock(lock_file)
    second = InstanceLock(lock_file)

    assert first.acquire(wait_timeout=0.1) is True
    assert second.acquire(wait_timeout=0.05) is False

    threading.Timer(0.08, first.release).start()
    try:
        assert second.acquire(wait_timeout=1.0) is True
    finally:
        second.release()
        first.release()


def test_per_project_locks_allow_side_by_side_and_block_same_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dandy_ide.presentation.launcher import InstanceLock, instance_lock_path

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    proj_a = tmp_path / "alpha"
    proj_b = tmp_path / "beta"
    proj_a.mkdir()
    proj_b.mkdir()
    non_normalized_a = proj_a / "."

    assert instance_lock_path(proj_a) == instance_lock_path(non_normalized_a)
    assert instance_lock_path(proj_a) != instance_lock_path(proj_b)

    lock_a = InstanceLock(project_root=proj_a)
    lock_b = InstanceLock(project_root=proj_b)
    dup_a = InstanceLock(project_root=non_normalized_a)

    try:
        assert lock_a.acquire(wait_timeout=0.1) is True
        assert lock_b.acquire(wait_timeout=0.1) is True
        assert dup_a.acquire(wait_timeout=0.05) is False
        assert dup_a.holder_pid == os.getpid()
    finally:
        dup_a.release()
        lock_b.release()
        lock_a.release()


def test_instance_lock_switch_project_hands_off_and_preserves_current_on_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dandy_ide.presentation.launcher import InstanceLock

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    proj_a = tmp_path / "alpha"
    proj_b = tmp_path / "beta"
    proj_c = tmp_path / "gamma"
    proj_a.mkdir()
    proj_b.mkdir()
    proj_c.mkdir()

    window_one = InstanceLock(project_root=proj_a)
    window_two = InstanceLock(project_root=proj_b)
    probe_a = InstanceLock(project_root=proj_a)
    try:
        assert window_one.acquire(wait_timeout=0.1) is True
        assert window_two.acquire(wait_timeout=0.1) is True

        assert window_one.switch_project(proj_a) is True
        assert window_one.switch_project(proj_b, wait_timeout=0.05) is False
        assert window_one.holder_pid == os.getpid()
        assert probe_a.acquire(wait_timeout=0.05) is False

        assert window_one.switch_project(proj_c, wait_timeout=0.1) is True
        assert probe_a.acquire(wait_timeout=0.1) is True
    finally:
        probe_a.release()
        window_two.release()
        window_one.release()


def test_ide_service_switch_project_blocks_when_target_workspace_locked(tmp_path: Path) -> None:
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.infrastructure.file_repository import FileDocumentRepository
    from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
    from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
    from dandy_ide.infrastructure.system_stats import ProcStatsRepository

    proj_a = tmp_path / "alpha"
    proj_b = tmp_path / "beta"
    proj_a.mkdir()
    proj_b.mkdir()

    class BlockingLock:
        holder_pid: int | None = 42424

        def switch_project(self, project_root: Path, *, wait_timeout: float = 0.0) -> bool:
            return False

        def release(self) -> None:
            return None

    service = IdeService(
        project_root=proj_a,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        workspace_lock=BlockingLock(),
    )
    assert service.switch_project(str(proj_b)) is False
    assert Path(service.project.root).resolve() == proj_a.resolve()
    assert "42424" in service.notice


def test_workspace_app_cleans_up_on_partial_init_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    import pygame
    from dandy_ide.presentation import workspace_app

    closed_services: list[bool] = []

    class DummyService:
        def __init__(self) -> None:
            self.settings = type("S", (), {"ui_scale": 1.0})()

        def close(self) -> None:
            closed_services.append(True)

    def exploding_presenter(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("gl driver failed")

    monkeypatch.setattr(workspace_app, "create_window_presenter", exploding_presenter)

    with pytest.raises(RuntimeError, match="gl driver failed"):
        workspace_app.WorkspaceApp(service=DummyService())  # type: ignore[arg-type]

    assert closed_services == [True]
    assert pygame.get_init() is False

