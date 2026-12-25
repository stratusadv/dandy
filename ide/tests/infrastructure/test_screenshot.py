from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.screenshot import capture_workspace
from tests.fakes import StubAgentRunner, StubBotRunner


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=35.0, processor_percent=20.0)


class FakeAgentRunner(StubAgentRunner):
    def poll(self, run_id: str) -> AgentResult | None:
        return AgentResult(success=True, output="done")


class FakeBotRunner(StubBotRunner):
    pass


def test_capture_workspace_writes_valid_png(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(
        "def greet():\n    return 'hi'\n", encoding="utf-8"
    )
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    ide.explorer_open_file(str(tmp_path / "main.py"))
    output = tmp_path / "out" / "workspace.png"
    written = capture_workspace(ide, output, size=(1280, 800))
    assert written == output
    assert output.is_file()
    assert output.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    pygame.quit()
