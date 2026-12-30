import json
from pathlib import Path

import pytest
from mcp import Client

from dandy_ide.application.discover_workspace_bridge import build_discover_ide_snapshot
from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.theme import DEFAULT_THEME
from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.image_repository import FileImageRepository
from dandy_ide.infrastructure.intelligence.tools.ide_tools import build_ide_inspection_tools
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.system_stats import ProcStatsRepository
from dandy_ide.infrastructure.terminal import NoopPtySpawner
from dandy_ide.presentation.mcp_server import build_server

pytestmark = pytest.mark.anyio


def _payload(result: object) -> dict[str, object]:
    structured = getattr(result, 'structured_content', None)
    if isinstance(structured, dict):
        return structured
    content = getattr(result, 'content', ())
    return json.loads(content[0].text)


async def test_mcp_and_discover_can_always_read_terminal_even_in_read_only_mode(
    tmp_path: Path,
) -> None:
    spawner = NoopPtySpawner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
        image_repository=FileImageRepository(),
        connection_monitor=DefaultConnectionMonitor(probe_network=False),
        pty_spawner=spawner,
        theme=DEFAULT_THEME,
    )
    try:
        ide.terminal.open(animated=False, focus=True, ensure_tab=True)
        spawner.spawned[0].push_output(b'pytest: 12 passed in 0.21s\r\n')
        ide.terminal.poll()

        # Always readable via MCP even when server is --read-only
        server = build_server(service=ide, project_root=tmp_path, read_only=True)
        async with Client(server) as client:
            state_res = await client.call_tool('terminal_state', {})
            assert not state_res.is_error
            state_data = _payload(state_res)
            assert state_data['open'] is True
            assert state_data['tab_count'] == 1

            out_res = await client.call_tool('terminal_output', {'lines': 50})
            assert not out_res.is_error
            out_data = _payload(out_res)
            tabs = out_data['tabs']
            assert isinstance(tabs, list) and len(tabs) == 1
            assert 'pytest: 12 passed' in tabs[0]['panes'][0]['output']

        # Always readable via Discover snapshot & ReadTerminalTool
        _summary, discover_snapshot = build_discover_ide_snapshot(ide)
        tools = build_ide_inspection_tools(discover_snapshot)
        read_terminal_cls = next(cls for cls in tools if cls.name == 'read_terminal')
        rendered = read_terminal_cls().handle()
        assert 'pytest: 12 passed' in rendered
    finally:
        ide.close()
