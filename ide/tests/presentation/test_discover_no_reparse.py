from pathlib import Path
from unittest.mock import MagicMock

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.discover import DiscoverChat
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer
from dandy_ide.presentation.markdown_block_cache import BlockCache
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)

_REPLY = (
    "# Design notes\n\nThe renderer **caches** parsed blocks per message.\n\n"
    "- parse once\n- measure once\n- draw many times\n"
)


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=1.0, processor_percent=1.0)


class _FakeTreeRepo(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()):  # type: ignore[no-untyped-def]
        from dandy_ide.domain.explorer import FileNode

        return FileNode(name="project", path=path, is_dir=True, children=())


class _FakeDocRepo(StubDocumentRepository):
    def load(self, path: str) -> str:
        return "x = 1\n"


class _NullAgent(StubAgentRunner):
    pass


class _NullBot(StubBotRunner):
    pass


def _mock_parse(monkeypatch) -> MagicMock:
    import dandy_ide.presentation.markdown_block_cache as block_cache_module

    mock_parse = MagicMock(side_effect=block_cache_module.parse_markdown)
    monkeypatch.setattr(block_cache_module, "parse_markdown", mock_parse)
    return mock_parse


def _ide_with_chat(tmp_path: Path) -> tuple[IdeService, DiscoverChat]:
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(),
        document_repository=_FakeDocRepo(),
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
    )
    chat = ide.create_discover_chat("No-reparse chat")
    chat.add_assistant_message(_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel("discover")
    return ide, chat


def test_repeated_discover_draws_of_unchanged_chat_parse_once(
    tmp_path: Path, monkeypatch
) -> None:
    mock_parse = _mock_parse(monkeypatch)
    ide, _chat = _ide_with_chat(tmp_path)
    try:
        pygame.font.init()
        surface = pygame.Surface((1280, 800))
        renderer = WorkspaceRenderer(surface, message_blocks=BlockCache())
        renderer.render(ide)
        assert mock_parse.call_count == 1

        renderer.render(ide)
        renderer.render(ide)
        renderer.render(ide)
        assert mock_parse.call_count == 1
    finally:
        pygame.quit()
