from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_UNSTAGED,
    EXPLORE_MODE_CHANGES,
    FileNode,
    GitChangeItem,
    GitStatusResult,
)
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.background_worker import GitStatusWorker
from dandy_ide.presentation import composition
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubCodeRepository,
    StubDocumentRepository,
    StubFileTreeRepository,
    StubStatusWorker,
)


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=1.0, processor_percent=1.0)


class _FakeTreeRepo(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(name="proj", path=path, is_dir=True, children=())


class _FakeDocRepo(StubDocumentRepository):
    def load(self, path: str) -> str:
        return "x = 1\n"


class _NeverPorcelainCodeRepo(StubCodeRepository):
    def __init__(self) -> None:
        self.porcelain_calls = 0

    def current_branch(self) -> str | None:
        return "main"

    def status(self) -> str:
        return "on branch main"

    def porcelain_status(self) -> str | None:
        self.porcelain_calls += 1
        return ""


class _NullAgent(StubAgentRunner):
    pass


class _NullBot(StubBotRunner):
    pass


class _ScriptWorker(StubStatusWorker):
    def __init__(self, batches: list[list[GitStatusResult]]) -> None:
        self._batches = batches
        self._pending = False
        self.triggered_roots: list[str] = []

    @property
    def pending(self) -> bool:
        return self._pending

    def trigger(self, root: str | Path) -> None:
        self.triggered_roots.append(str(root))
        self._pending = True

    def collect(self) -> list[GitStatusResult]:
        self._pending = False
        return self._batches.pop(0) if self._batches else []


def _make_ide(tmp_path: Path, worker: _ScriptWorker) -> IdeService:
    return IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(),
        document_repository=_FakeDocRepo(),
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
        code_repository=_NeverPorcelainCodeRepo(),
        status_worker=worker,
    )


def test_run_frame_delivers_worker_results_through_service_poll(
    tmp_path: Path,
) -> None:
    result = GitStatusResult(
        sequence=1,
        timestamp=1.0,
        changes=(
            GitChangeItem(path="app.py", status_code="M", scope=CHANGE_SCOPE_UNSTAGED),
        ),
        root=str(tmp_path),
    )
    worker = _ScriptWorker([[result]])
    ide = _make_ide(tmp_path, worker)
    build_calls = ide.code.repository.porcelain_calls
    try:
        app = WorkspaceApp(size=(1280, 800), fps=0, service=ide)
        ide.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
        ide.trigger_git_refresh()
        assert worker.triggered_roots == [str(tmp_path)]
        assert ide.explorer.explorer.git_changes.items == ()

        app.run_frame(0.016)
        assert [
            item.path for item in ide.explorer.explorer.git_changes.items
        ] == ["app.py"]
        assert ide.code.repository.porcelain_calls == build_calls
    finally:
        pygame.quit()


def test_default_service_wires_git_status_worker(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(
        composition,
        "workspace_db_path",
        lambda *args, **kwargs: tmp_path / "workspace.db",
    )
    monkeypatch.setattr(
        composition,
        "workspace_state_path",
        lambda *args, **kwargs: tmp_path / "workspace.json",
    )
    service = composition.default_service(project_arg=str(tmp_path))
    try:
        assert isinstance(service._status_worker, GitStatusWorker)
    finally:
        service.close()
