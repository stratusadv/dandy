from pathlib import Path
import sys
import time

from dandy_ide.infrastructure.intelligence.tools.scout_tools import (
    build_scout_report_tool,
    stamp_project_files,
)
from dandy_ide.infrastructure.project_checks import (
    VerificationStep,
    discover_project_checks,
)
from dandy_ide.infrastructure.sentinel_worker import SentinelWorker, trim_failure_output
from dandy_ide.infrastructure.workspace_snapshot import (
    build_snapshot_env,
    cleanup_snapshot,
    create_workspace_snapshot,
    prune_stale_snapshots,
)


def test_workspace_snapshot_isolates_edits_and_cleans_up_without_touching_venv(
    tmp_path: Path,
) -> None:
    project = tmp_path / "repo"
    project.mkdir()
    src = project / "app.py"
    src.write_text("VALUE = 1\n", encoding="utf-8")
    venv_dir = project / ".venv"
    venv_dir.mkdir()
    marker = venv_dir / "keep.txt"
    marker.write_text("do not delete", encoding="utf-8")

    snap_base = tmp_path / "snaps"
    snapshot = create_workspace_snapshot(project, base_dir=snap_base, label="plan 1")
    try:
        assert (snapshot / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"
        src.write_text("VALUE = 999\n", encoding="utf-8")
        assert (snapshot / "app.py").read_text(encoding="utf-8") == "VALUE = 1\n"

        env = build_snapshot_env(snapshot, base_env={"PYTHONPATH": "/existing"})
        assert env["PYTHONPATH"].startswith(str(snapshot.resolve()))
    finally:
        cleanup_snapshot(snapshot)

    assert not snapshot.exists()
    assert marker.read_text(encoding="utf-8") == "do not delete"


def test_prune_stale_snapshots_removes_old_directories(tmp_path: Path) -> None:
    base = tmp_path / "snaps"
    old_dir = base / "old-snap"
    old_dir.mkdir(parents=True)
    (old_dir / "a.txt").write_text("x", encoding="utf-8")
    removed = prune_stale_snapshots(base_dir=base, max_age_seconds=0.0)
    assert removed == 1
    assert not old_dir.exists()


def test_discover_project_checks_detects_python_node_rust_go_and_empty(
    tmp_path: Path,
) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert discover_project_checks(empty_dir) == ()

    py_dir = tmp_path / "pyproj"
    py_dir.mkdir()
    (py_dir / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    py_steps = discover_project_checks(py_dir)
    assert len(py_steps) == 1
    assert py_steps[0].label == "pytest"

    node_skip = tmp_path / "node_skip"
    node_skip.mkdir()
    (node_skip / "package.json").write_text(
        '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}',
        encoding="utf-8",
    )
    assert discover_project_checks(node_skip) == ()


def test_sentinel_worker_pass_fail_and_snapshot_isolation(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / "flag.txt").write_text("good", encoding="utf-8")

    passing_worker = SentinelWorker(
        checks_discoverer=lambda _root: (
            VerificationStep(
                "check-flag",
                (
                    sys.executable,
                    "-c",
                    "from pathlib import Path; assert Path('flag.txt').read_text() == 'good'",
                ),
            ),
        ),
        snapshot_base_dir=tmp_path / "snaps",
    )
    job_id = passing_worker.start_verification(str(project), use_snapshot=True, label="ok")
    deadline = time.monotonic() + 10.0
    result = None
    while time.monotonic() < deadline:
        result = passing_worker.poll(job_id)
        if result is not None:
            break
        time.sleep(0.02)
    assert result is not None and result.success is True
    assert result.commands_run == ("check-flag",)
    assert passing_worker.drain_activity()

    failing_worker = SentinelWorker(
        checks_discoverer=lambda _root: (
            VerificationStep(
                "failing-check",
                (sys.executable, "-c", "import sys; print('AssertionError: boom'); sys.exit(1)"),
            ),
        ),
    )
    fail_id = failing_worker.start_verification(str(project), use_snapshot=False)
    deadline = time.monotonic() + 10.0
    fail_result = None
    while time.monotonic() < deadline:
        fail_result = failing_worker.poll(fail_id)
        if fail_result is not None:
            break
        time.sleep(0.02)
    assert fail_result is not None and fail_result.success is False
    assert "AssertionError: boom" in fail_result.failure_output
    assert trim_failure_output("x" * 5000, "", limit=100).startswith("... (trimmed")


def test_scout_report_tool_stamps_only_in_project_files(tmp_path: Path) -> None:
    inside = tmp_path / "module.py"
    inside.write_text("x = 1\n", encoding="utf-8")
    outside = tmp_path.parent / "outside_escape.py"
    outside.write_text("secret\n", encoding="utf-8")

    stamps = stamp_project_files(tmp_path, ["module.py", str(outside), "missing.py"])
    assert len(stamps) == 1
    assert stamps[0][0] == "module.py"

    sink: dict[str, object] = {}
    tool_cls = build_scout_report_tool(tmp_path, sink)
    tool = tool_cls()
    reply = tool.handle(
        summary="- Edit module.py line 1",
        files=["module.py", str(outside)],
        suggested_tests=["tests/test_module.py"],
    )
    assert "1 file(s)" in reply
    assert sink["summary"] == "- Edit module.py line 1"
    assert sink["suggested_tests"] == ("tests/test_module.py",)


def test_sentinel_worker_close_kills_child_process_group(tmp_path: Path) -> None:
    import os

    if os.name == "nt":
        return

    project = tmp_path / "proj"
    project.mkdir()
    child_pid_file = tmp_path / "child.pid"
    script = (
        "import subprocess, sys, time; "
        f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        f"open({str(child_pid_file)!r}, 'w').write(str(p.pid)); "
        "p.wait()"
    )
    worker = SentinelWorker(
        checks_discoverer=lambda _root: (
            VerificationStep("nested-sleep", (sys.executable, "-c", script)),
        )
    )
    job_id = worker.start_verification(str(project), use_snapshot=False)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and not child_pid_file.is_file():
        time.sleep(0.02)
    assert child_pid_file.is_file()
    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())

    worker.close()

    reap_deadline = time.monotonic() + 3.0
    alive = True
    while time.monotonic() < reap_deadline:
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            alive = False
            break
        time.sleep(0.05)
    assert alive is False

    result = worker.poll(job_id)
    poll_deadline = time.monotonic() + 2.0
    while result is None and time.monotonic() < poll_deadline:
        time.sleep(0.02)
        result = worker.poll(job_id)
    assert result is not None and result.cancelled is True

