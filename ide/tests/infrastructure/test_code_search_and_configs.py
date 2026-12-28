import subprocess
from pathlib import Path

from dandy_ide.domain.agent import LlmConfigValues
from dandy_ide.domain.explorer.search import InFileSearchState, find_in_lines
from dandy_ide.infrastructure.code_search import DiskCodeSearchRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.llm_config_store import EnvLlmConfigRepository
from dandy_ide.infrastructure.recent_projects import JsonRecentProjectsRepository


def _init_git_repo(root: Path) -> GitCodeRepository:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(
        ["git", "config", "user.email", "dev@example.com"], cwd=root, check=True
    )
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=root, check=True)
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=root, check=True)
    return GitCodeRepository(root)


def test_in_file_find_case_and_navigation() -> None:
    lines = ("Alpha beta", "alpha ALPHA", "gamma")
    state = InFileSearchState(open=True)
    first = state.set_query("alpha", lines)
    assert first is not None
    assert len(state.matches) == 3
    assert state.status_label == "1/3"
    second = state.step(1)
    assert second is not None and second.line_index == 1 and second.start_col == 0
    state.toggle_case_sensitive(lines)
    assert len(state.matches) == 1
    assert state.matches[0].line_index == 1
    assert find_in_lines(lines, "missing") == ()


def test_disk_code_search_skips_binary_and_ignored_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "hello.py").write_text(
        "def greet():\n    return 'Hello World'\n", encoding="utf-8"
    )
    (tmp_path / "src" / "binary.bin").write_bytes(b"\x00\x01Hello World\x02")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "ignored.py").write_text("Hello World\n", encoding="utf-8")

    repo = DiskCodeSearchRepository()
    result = repo.search(str(tmp_path), "hello")
    assert len(result.matches) == 1
    assert result.matches[0].relative_path == "src/hello.py"
    assert result.matches[0].line_number == 2

    cs_result = repo.search(str(tmp_path), "hello", case_sensitive=True)
    assert len(cs_result.matches) == 0


def test_git_rollback_to_checkpoint_restores_tracked_files(tmp_path: Path) -> None:
    repo = _init_git_repo(tmp_path)
    checkpoint = repo.head_sha()
    assert checkpoint is not None

    (tmp_path / "app.py").write_text("x = 999\n", encoding="utf-8")
    assert "999" in repo.diff_since(checkpoint)

    repo.rollback_to(checkpoint)
    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "x = 1\n"
    assert repo.diff_since(checkpoint) == ""


def test_recent_projects_repository_deduplicates_and_orders(tmp_path: Path) -> None:
    store = JsonRecentProjectsRepository(tmp_path / "recent_projects.json")
    proj_a = tmp_path / "alpha"
    proj_b = tmp_path / "beta"
    proj_a.mkdir()
    proj_b.mkdir()

    store.record(str(proj_a))
    store.record(str(proj_b))
    store.record(str(proj_a))

    loaded = store.load()
    assert loaded == (str(proj_a.resolve()), str(proj_b.resolve()))


def test_recent_projects_repository_removes_existing_and_stale_entries(tmp_path: Path) -> None:
    store = JsonRecentProjectsRepository(tmp_path / "recent_projects.json")
    proj_a = tmp_path / "alpha"
    proj_b = tmp_path / "beta"
    stale_dir = tmp_path / "deleted-project"
    proj_a.mkdir()
    proj_b.mkdir()
    stale_dir.mkdir()

    store.record(str(proj_a))
    store.record(str(proj_b))
    store.record(str(stale_dir))
    stale_dir.rmdir()

    remaining = store.remove(str(stale_dir))
    assert remaining == (str(proj_b.resolve()), str(proj_a.resolve()))
    assert store.load() == remaining

    remaining_after_second = store.remove(str(proj_a))
    assert remaining_after_second == (str(proj_b.resolve()),)
    assert store.load() == remaining_after_second

    unchanged = store.remove(str(tmp_path / "never-recorded"))
    assert unchanged == remaining_after_second


def test_env_llm_config_repository_preserves_other_keys_and_saves(
    tmp_path: Path, monkeypatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nCUSTOM_FLAG=1\nAI_API_HOST=old.host\n", encoding="utf-8")
    monkeypatch.delenv("AI_API_HOST", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_DEFAULT_MODEL", raising=False)
    monkeypatch.delenv("LLM_THINKING_MODEL", raising=False)

    repo = EnvLlmConfigRepository(env_path=env_file)
    repo.save(
        LlmConfigValues(
            host="https://api.example.com",
            api_key="sk-live-12345678",
            default_model="fast-model",
            thinking_model="deep-model",
        )
    )
    raw = env_file.read_text(encoding="utf-8")
    assert "# comment" in raw
    assert "CUSTOM_FLAG=1" in raw
    assert "AI_API_HOST=https://api.example.com" in raw
    assert "AI_API_KEY=sk-live-12345678" in raw

    loaded = repo.load(str(tmp_path))
    assert loaded.host == "https://api.example.com"
    assert loaded.default_model == "fast-model"
    assert loaded.thinking_model == "deep-model"
    assert loaded.masked_api_key == "sk-••••5678"
