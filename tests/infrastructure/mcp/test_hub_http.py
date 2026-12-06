from unittest import TestCase

from dandy.domain.mcp.config import McpServerConfig
from dandy.infrastructure.mcp.exceptions import McpConnectionError
from dandy.infrastructure.mcp.hub import McpHub
from tests.infrastructure.mcp.intelligence.http_server import FixtureHttpServer


class TestMcpHubOverHttp(TestCase):
    """The remote transport against a real loopback endpoint (no external network)."""

    def setUp(self) -> None:
        self.observed_headers: dict[str, str] = {}
        self.server = FixtureHttpServer(self.observed_headers)
        self.url = self.server.start()
        self.addCleanup(self.server.stop)
        self.hub = McpHub()
        self.addCleanup(self.hub.shutdown)

    def remote_config(self, name: str = 'remote') -> McpServerConfig:
        return McpServerConfig(
            name=name,
            transport='http',
            url=self.url,
            headers={'Authorization': 'Bearer token-123'},
            description='A fixture server over Streamable HTTP.',
        )

    def test_a_remote_server_answers_a_tool_call(self) -> None:
        intel = self.hub.connect(self.remote_config())

        self.assertIn('add', [tool.name for tool in intel.tools])
        self.assertEqual(
            self.hub.call_tool('remote', 'add', {'a': 20, 'b': 22}).blocks[0].text, '42'
        )

    def test_the_entry_headers_reach_the_server(self) -> None:
        self.hub.connect(self.remote_config())

        self.assertEqual(self.observed_headers.get('authorization'), 'Bearer token-123')

    def test_a_remote_resource_reads_back_its_text(self) -> None:
        self.hub.connect(self.remote_config())

        result = self.hub.read_resource('remote', 'note://todo')

        self.assertEqual(result.blocks[0].text, 'buy milk')

    def test_an_unreachable_url_raises_naming_the_server(self) -> None:
        unreachable = McpServerConfig(
            name='gone', transport='http', url='http://127.0.0.1:9/mcp', timeout_seconds=2
        )

        with self.assertRaises(McpConnectionError) as outcome:
            self.hub.connect(unreachable)

        self.assertIn('gone', str(outcome.exception))

    def test_close_ends_the_remote_connection(self) -> None:
        self.hub.connect(self.remote_config())

        self.hub.close('remote')

        self.assertEqual(self.hub.connected_names, [])
