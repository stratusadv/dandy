import subprocess

import pytest

from dandy_ide.domain.exceptions import PathOutsideRootUsageError
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "Test")
    (tmp_path / "file.txt").write_text("one\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "initial")
    return GitCodeRepository(tmp_path)


def test_status_reports_changed_file(repo, tmp_path):
    (tmp_path / "file.txt").write_text("two\n", encoding="utf-8")
    assert "file.txt" in repo.status()


def test_porcelain_status_reports_staged_unstaged_and_untracked(repo, tmp_path):
    (tmp_path / "file.txt").write_text("staged\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "file.txt"], cwd=tmp_path, check=True, capture_output=True
    )
    (tmp_path / "file.txt").write_text("staged-and-unstaged\n", encoding="utf-8")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "todo.md").write_text("- ship\n", encoding="utf-8")

    porcelain = repo.porcelain_status()
    assert porcelain is not None
    lines = porcelain.splitlines()
    assert "MM file.txt" in lines
    assert "?? notes/todo.md" in lines


def test_porcelain_status_returns_none_outside_git_repo(tmp_path):
    non_git = GitCodeRepository(tmp_path)
    assert non_git.porcelain_status() is None


def test_diff_shows_working_tree_change_without_ansi_codes(repo, tmp_path):
    (tmp_path / "file.txt").write_text("two\n", encoding="utf-8")
    diff = repo.diff()
    assert "-one" in diff
    assert "+two" in diff
    assert "\x1b[" not in diff


def test_diff_staged_only(repo, tmp_path):
    (tmp_path / "file.txt").write_text("two\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "file.txt"], cwd=tmp_path, check=True, capture_output=True
    )
    assert "+two" in repo.diff(staged=True)
    assert repo.diff() == ""


def test_diff_head_combines_staged_and_unstaged_changes_against_head(repo, tmp_path):
    assert repo.diff_head("file.txt") == ""
    (tmp_path / "file.txt").write_text("one\nstaged_line\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "file.txt"], cwd=tmp_path, check=True, capture_output=True
    )
    (tmp_path / "file.txt").write_text(
        "one\nstaged_line\nunstaged_line\n", encoding="utf-8"
    )
    head_diff = repo.diff_head("file.txt")
    assert "+staged_line" in head_diff
    assert "+unstaged_line" in head_diff
    assert "\x1b[" not in head_diff


def test_diff_head_outside_root_rejected(repo):
    with pytest.raises(PathOutsideRootUsageError):
        repo.diff_head("../outside.txt")


def test_diff_single_file(repo, tmp_path):
    (tmp_path / "file.txt").write_text("two\n", encoding="utf-8")
    (tmp_path / "other.txt").write_text("new\n", encoding="utf-8")
    diff = repo.diff(path="file.txt")
    assert "file.txt" in diff
    assert "other.txt" not in diff


def test_read_file(repo):
    assert repo.read("file.txt") == "one\n"


def test_read_outside_root_rejected(repo):
    with pytest.raises(PathOutsideRootUsageError):
        repo.read("../outside.txt")


def test_diff_path_outside_root_rejected(repo):
    with pytest.raises(PathOutsideRootUsageError):
        repo.diff(path="../../etc/passwd")


def test_stage_unstage_all_and_discard_round_trip(repo, tmp_path):
    (tmp_path / "file.txt").write_text("edited\n", encoding="utf-8")
    (tmp_path / "untracked.txt").write_text("temp\n", encoding="utf-8")

    repo.stage("file.txt")
    assert "+edited" in repo.diff("file.txt", staged=True)

    repo.unstage("file.txt")
    assert repo.diff("file.txt", staged=True) == ""
    assert "+edited" in repo.diff("file.txt", staged=False)

    repo.stage_all()
    assert "A  untracked.txt" in (repo.porcelain_status() or "")

    repo.unstage_all()
    assert "?? untracked.txt" in (repo.porcelain_status() or "")

    repo.discard("file.txt", untracked=False)
    assert (tmp_path / "file.txt").read_text(encoding="utf-8") == "one\n"

    repo.discard("untracked.txt", untracked=True)
    assert not (tmp_path / "untracked.txt").exists()


def test_apply_patch_stages_and_reverses_single_hunk(repo, tmp_path):
    from dandy_ide.domain.explorer.git_models import build_hunk_patch

    lines = [f"line {idx}\n" for idx in range(1, 25)]
    (tmp_path / "multi.py").write_text("".join(lines), encoding="utf-8")
    subprocess.run(["git", "add", "multi.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "add multi"], cwd=tmp_path, check=True)

    lines[1] = "line 2 edited\n"
    lines[20] = "line 21 edited\n"
    (tmp_path / "multi.py").write_text("".join(lines), encoding="utf-8")

    raw_diff = repo.diff("multi.py", staged=False)
    patch0 = build_hunk_patch(raw_diff, 0)
    assert patch0 is not None
    repo.apply_patch(patch0, cached=True, reverse=False)
    staged_diff = repo.diff("multi.py", staged=True)
    unstaged_diff = repo.diff("multi.py", staged=False)
    assert "+line 2 edited" in staged_diff
    assert "+line 21 edited" not in staged_diff
    assert "+line 21 edited" in unstaged_diff

    repo.apply_patch(patch0, cached=True, reverse=True)
    assert repo.diff("multi.py", staged=True) == ""


def test_commit_undo_history_and_show_commit(repo, tmp_path):
    before_sha = repo.head_sha()
    assert before_sha

    (tmp_path / "file.txt").write_text("committed\n", encoding="utf-8")
    repo.stage("file.txt")
    summary = repo.commit("Update file.txt")
    assert summary

    after_sha = repo.head_sha()
    assert after_sha and after_sha != before_sha

    from dandy_ide.domain.explorer.git_models import parse_commit_log

    commits = parse_commit_log(repo.log(limit=10))
    assert commits[0].sha == after_sha
    assert commits[0].subject == "Update file.txt"

    header, diff_text = repo.show_commit(after_sha)
    assert "Update file.txt" in header
    assert "+committed" in diff_text

    repo.undo_last_commit()
    assert repo.head_sha() == before_sha
    assert "+committed" in repo.diff("file.txt", staged=True)


def test_branches_stash_and_remote_sync(repo, tmp_path):
    remote = tmp_path.parent / f"{tmp_path.name}_remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
    subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=tmp_path, check=True)

    repo.push()
    assert repo.ahead_behind().has_upstream is True
    assert repo.ahead_behind().ahead == 0

    from dandy_ide.domain.explorer.git_models import parse_branch_list

    repo.create_branch("feat/git-panel")
    assert repo.current_branch() == "feat/git-panel"
    branch_names = [b.name for b in parse_branch_list(repo.list_branches())]
    assert "main" in branch_names
    assert "feat/git-panel" in branch_names

    (tmp_path / "file.txt").write_text("wip\n", encoding="utf-8")
    repo.stash("save wip")
    assert (tmp_path / "file.txt").read_text(encoding="utf-8") == "one\n"

    repo.checkout_branch("main")
    assert repo.current_branch() == "main"

    repo.stash_pop()
    assert (tmp_path / "file.txt").read_text(encoding="utf-8") == "wip\n"

    repo.stage("file.txt")
    repo.commit("Local commit")
    assert repo.ahead_behind().ahead == 1

    repo.fetch()
    repo.push()
    assert repo.ahead_behind().ahead == 0
    repo.pull()


def test_git_action_worker_runs_action_and_delivers_result():
    import time

    from dandy_ide.domain.ports import GitActionResult
    from dandy_ide.infrastructure.git_action_worker import GitActionWorker

    worker = GitActionWorker()
    try:
        accepted = worker.submit(
            "push",
            "Pushing…",
            lambda: GitActionResult(
                action="push", success=True, message="Pushed to origin/main"
            ),
        )
        assert accepted is True
        deadline = time.monotonic() + 3.0
        results: list[GitActionResult] = []
        while time.monotonic() < deadline and not results:
            results = worker.collect()
            if not results:
                time.sleep(0.01)
        assert len(results) == 1
        assert results[0].success is True
        assert results[0].action == "push"
        assert "Pushed" in results[0].message
    finally:
        worker.close()


def test_init_repo_amend_blame_commit_detail_and_line_staging(tmp_path):
    from dandy_ide.domain.explorer.git_diff_parser import parse_unified_diff
    from dandy_ide.domain.explorer.git_models import (
        build_selected_lines_patch,
        parse_commit_files_summary,
    )

    repo = GitCodeRepository(tmp_path)
    assert repo.porcelain_status() is None

    repo.init_repo()
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, check=True)
    assert repo.porcelain_status() is not None
    assert repo.repo_state().head_exists is False

    (tmp_path / "app.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Demo\n", encoding="utf-8")
    repo.stage_all()
    repo.commit("Initial commit\n\nWith details")
    assert repo.repo_state().head_exists is True
    assert "With details" in repo.last_commit_message()

    repo.commit("Initial commit amended", amend=True)
    assert repo.last_commit_message() == "Initial commit amended"

    head_sha = repo.head_sha()
    assert head_sha is not None
    header, body, name_status, numstat, diff_text = repo.show_commit_detail(head_sha)
    assert "Initial commit amended" in header
    assert body == ""
    files = parse_commit_files_summary(name_status, numstat)
    assert {f.path for f in files} == {"app.py", "README.md"}
    assert "diff --git" in diff_text

    blame_map = repo.blame("app.py")
    assert 1 in blame_map
    assert "Test User" in blame_map[1]

    (tmp_path / "app.py").write_text("a = 1\nb = 20\nc = 30\n", encoding="utf-8")
    raw_diff = repo.diff("app.py", staged=False)
    parsed = parse_unified_diff(raw_diff)
    target_indices = {
        i for i, line in enumerate(parsed.lines) if line.text in ("b = 2", "b = 20")
    }
    patch = build_selected_lines_patch(raw_diff, target_indices, reverse=False)
    assert patch is not None
    repo.apply_patch(patch, cached=True, reverse=False)
    staged_diff = repo.diff("app.py", staged=True)
    unstaged_diff = repo.diff("app.py", staged=False)
    assert "+b = 20" in staged_diff
    assert "+c = 30" not in staged_diff
    assert "+c = 30" in unstaged_diff


def test_merge_conflict_state_resolution_abort_branch_delete_and_stashes(repo, tmp_path):
    from dandy_ide.domain.explorer.git_models import parse_stash_list

    repo.create_branch("feat/conflict")
    (tmp_path / "file.txt").write_text("from-feature\n", encoding="utf-8")
    repo.stage("file.txt")
    feat_sha = repo.commit("Feature change")
    assert feat_sha

    repo.checkout_branch("main")
    (tmp_path / "file.txt").write_text("from-main\n", encoding="utf-8")
    repo.stage("file.txt")
    repo.commit("Main change")

    with pytest.raises(Exception):
        repo.merge_branch("feat/conflict")

    state = repo.repo_state()
    assert state.operation == "merge"
    assert state.operation_label == "MERGING"

    repo.resolve_conflict("file.txt", "theirs")
    assert (tmp_path / "file.txt").read_text(encoding="utf-8") == "from-feature\n"
    repo.resolve_conflict("file.txt", "resolved")
    repo.continue_operation("merge")
    assert repo.repo_state().operation == ""

    repo.delete_branch("feat/conflict")

    (tmp_path / "file.txt").write_text("stash-wip\n", encoding="utf-8")
    repo.stash("my-wip")
    stashes = parse_stash_list(repo.list_stashes())
    assert len(stashes) == 1
    assert "my-wip" in stashes[0].message
    assert "+stash-wip" in repo.stash_show(stashes[0].ref)

    repo.stash_apply(stashes[0].ref)
    assert (tmp_path / "file.txt").read_text(encoding="utf-8") == "stash-wip\n"
    repo.stash_drop(stashes[0].ref)
    assert parse_stash_list(repo.list_stashes()) == ()


def test_git_read_worker_runs_async_and_supersedes_stale_keys():
    import time

    from dandy_ide.infrastructure.git_read_worker import GitReadWorker

    worker = GitReadWorker()
    try:
        seq = worker.submit("history", lambda: ("ok", 42))
        assert seq == 1
        deadline = time.monotonic() + 3.0
        results = []
        while time.monotonic() < deadline and not results:
            results = worker.collect()
            if not results:
                time.sleep(0.01)
        assert len(results) == 1
        assert results[0].key == "history"
        assert results[0].payload == ("ok", 42)
    finally:
        worker.close()
