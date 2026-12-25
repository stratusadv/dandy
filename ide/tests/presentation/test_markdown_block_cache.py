from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.discover import DiscoverChat, DiscoverMessage
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer
from dandy_ide.presentation.markdown_block_cache import BlockCache

_RICH_REPLY = (
    "# Heading\n\nA paragraph with **bold** text and `code`.\n\n"
    "- first item\n- second item\n\n```python\ndef f():\n    return 1\n```\n"
)


def _counting_parse(monkeypatch) -> list[str]:  # type: ignore[no-untyped-def]
    import dandy_ide.presentation.markdown_block_cache as block_cache_module

    calls: list[str] = []
    original_parse = block_cache_module.parse_markdown

    def _spy(text: str, **kwargs: object) -> object:
        calls.append(text)
        return original_parse(text, **kwargs)

    monkeypatch.setattr(block_cache_module, "parse_markdown", _spy)
    return calls


def test_same_content_parses_once_across_repeated_lookups(monkeypatch) -> None:
    calls = _counting_parse(monkeypatch)
    cache = BlockCache()
    first = cache.get_or_parse("m1", _RICH_REPLY)
    second = cache.get_or_parse("m1", _RICH_REPLY)
    third = cache.get_or_parse("m1", _RICH_REPLY)
    assert len(calls) == 1
    assert first is second is third


def test_mutated_content_reparses_that_message_only(monkeypatch) -> None:
    calls = _counting_parse(monkeypatch)
    cache = BlockCache()
    cache.get_or_parse("m1", _RICH_REPLY)
    cache.get_or_parse("m2", "unrelated message")
    assert len(calls) == 2
    streamed = cache.get_or_parse("m1", _RICH_REPLY + "\n\nmore streaming tokens")
    assert len(calls) == 3
    assert cache.get_or_parse("m2", "unrelated message") is not streamed
    assert len(calls) == 3


def test_clear_forces_full_reparse(monkeypatch) -> None:
    calls = _counting_parse(monkeypatch)
    cache = BlockCache()
    cached_blocks = cache.get_or_parse("m1", _RICH_REPLY)
    cache.get_or_parse("m2", "second message")
    cache.clear()
    reparsed = cache.get_or_parse("m1", _RICH_REPLY)
    cache.get_or_parse("m2", "second message")
    assert len(calls) == 4
    assert reparsed is not cached_blocks


from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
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


def _ide_with_chat(tmp_path: Path) -> tuple[IdeService, DiscoverChat]:
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(),
        document_repository=_FakeDocRepo(),
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
    )
    chat = ide.create_discover_chat("Cache probe chat")
    chat.add_user_message("How does caching work?")
    chat.add_assistant_message(_RICH_REPLY, mark_unread=False)
    chat.add_assistant_message("A short follow-up note.", mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel("discover")
    return ide, chat


def _renderer(ide: IdeService, message_blocks: BlockCache) -> WorkspaceRenderer:
    pygame.font.init()
    surface = pygame.Surface((1280, 800))
    return WorkspaceRenderer(surface, message_blocks=message_blocks)


def test_repeated_draws_of_unchanged_chat_do_not_reparse(tmp_path: Path, monkeypatch) -> None:
    calls = _counting_parse(monkeypatch)
    ide, _chat = _ide_with_chat(tmp_path)
    try:
        renderer = _renderer(ide, BlockCache())
        for _ in range(3):
            renderer.render(ide)
        assert len(calls) == 3
    finally:
        pygame.quit()


def test_streamed_message_reparse_does_not_reparse_older_messages(
    tmp_path: Path, monkeypatch
) -> None:
    calls = _counting_parse(monkeypatch)
    ide, chat = _ide_with_chat(tmp_path)
    try:
        renderer = _renderer(ide, BlockCache())
        renderer.render(ide)
        assert len(calls) == 3
        last = chat.messages[-1]
        chat.messages[-1] = DiscoverMessage(
            role=last.role,
            content=last.content + " streamed tokens keep arriving…",
            timestamp=last.timestamp + 1.0,
            links=last.links,
        )
        renderer.render(ide)
        assert len(calls) == 4
    finally:
        pygame.quit()
