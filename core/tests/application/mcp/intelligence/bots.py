from unittest import mock

from dandy.application.bot.bot import Bot
from tests.application.mcp.intelligence.hub import FakeHub, configured


class McpRegistryBot(Bot):
    """A bot whose MCP servers come from the patched settings, not from this file."""

    task = 'Answer with what the tools say.'


def mcp_bot(test_case, hub: FakeHub, servers: dict | None = None) -> McpRegistryBot:
    """A bot whose settings configure `servers` and whose hub is the fake one.

    Both patches go on before the bot is built because registration — including
    an `active: true` entry connecting — happens while the LLM service is built.
    """
    servers_patcher = mock.patch(
        'dandy.application.llm.service.get_mcp_servers',
        return_value=configured() if servers is None else servers,
    )
    hub_patcher = mock.patch('dandy.application.mcp.service.get_mcp_hub', return_value=hub)

    servers_patcher.start()
    hub_patcher.start()
    test_case.addCleanup(servers_patcher.stop)
    test_case.addCleanup(hub_patcher.stop)

    return McpRegistryBot()
