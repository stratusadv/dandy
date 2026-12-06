"""A stand-in hub so the registry and tools can be tested without the SDK's loop.

The hub is the only thing `McpService` talks to, so a fake here exercises every
application-layer path (activation text, tool building, prompts, resources, the
failure text) with the real transports and the event-loop thread left out.
"""

from dandy.domain.mcp.intel import (
    MCP_CONTENT_KIND_IMAGE,
    MCP_CONTENT_KIND_TEXT,
    McpCallIntel,
    McpContentIntel,
    McpPromptArgumentIntel,
    McpPromptIntel,
    McpPromptTextIntel,
    McpResourceIntel,
    McpServerIntel,
    McpToolIntel,
)
from dandy.infrastructure.mcp.exceptions import McpUsageError

ONE_PIXEL_PNG = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE'
    'hQGAhKmMIQAAAABJRU5ErkJggg=='
)

ADD_INPUT_SCHEMA = {
    'type': 'object',
    'properties': {
        'a': {'type': 'integer', 'description': 'the first number'},
        'b': {'type': 'integer', 'default': 0},
    },
    'required': ['a'],
}

FIXTURE_SERVER_INTEL = McpServerIntel(
    name='docs',
    description='Documentation lookup.',
    instructions='Cite the page you read.',
    server_info='docs 1.2.3',
    tools=[
        McpToolIntel(
            name='add',
            description='Add two numbers.',
            input_schema=ADD_INPUT_SCHEMA,
            read_only_hint=True,
        ),
        McpToolIntel(name='destroy', description='Delete a file.', destructive_hint=True),
    ],
    prompts=[
        McpPromptIntel(
            name='summarize',
            description='Summarize a page.',
            arguments=[McpPromptArgumentIntel(name='page', required=True)],
        )
    ],
    resources=[McpResourceIntel(uri='page://intro', name='intro', description='The intro page')],
)


def configured(name: str = 'docs', **entry) -> dict:
    """One settings-shaped MCP_SERVERS entry for a remote server."""
    entry.setdefault('url', 'https://mcp.example.com/mcp')
    entry.setdefault('description', 'Documentation lookup.')

    return {name: entry}


class FakeHub:
    """The hub surface `McpService` uses, with connect counts and scripted failures."""

    def __init__(
        self,
        server: McpServerIntel = FIXTURE_SERVER_INTEL,
        failure: str = '',
        call_result: McpCallIntel | None = None,
    ) -> None:
        self.server = server
        self.failure = failure
        self.call_result = call_result or McpCallIntel(
            blocks=[McpContentIntel(kind=MCP_CONTENT_KIND_TEXT, text='42')]
        )
        self._connected: set[str] = set()
        self.connect_calls: list[str] = []
        self.closed: list[str] = []
        self.calls: list[tuple[str, str, dict]] = []
        self.prompts: list[tuple[str, str, dict]] = []
        self.reads: list[tuple[str, str]] = []
        self.resource_lists: list[str] = []

    @property
    def connected_names(self) -> list[str]:
        return sorted(self._connected)

    def is_connected(self, server_name: str) -> bool:
        return server_name in self._connected

    def connect(self, config) -> McpServerIntel:
        self.connect_calls.append(config.name)

        if self.failure:
            raise RuntimeError(self.failure)

        self._connected.add(config.name)

        return self.server

    def describe(self, server_name: str) -> McpServerIntel:
        return self.server

    def call_tool(
        self, server_name: str, tool_name: str, arguments: dict, timeout_seconds: int = 0
    ) -> McpCallIntel:
        self._require_connection(server_name)
        self.calls.append((server_name, tool_name, arguments))
        return self.call_result

    def get_prompt(self, server_name: str, prompt_name: str, arguments: dict) -> McpPromptTextIntel:
        self._require_connection(server_name)
        self.prompts.append((server_name, prompt_name, arguments))
        return McpPromptTextIntel(text='summarize the intro page')

    def list_resources(self, server_name: str) -> list[McpResourceIntel]:
        self._require_connection(server_name)
        self.resource_lists.append(server_name)
        return self.server.resources

    def read_resource(self, server_name: str, uri: str) -> McpCallIntel:
        self._require_connection(server_name)
        self.reads.append((server_name, uri))
        return McpCallIntel(
            blocks=[McpContentIntel(kind=MCP_CONTENT_KIND_TEXT, text='the intro page body')]
        )

    def close(self, server_name: str | None = None) -> None:
        closing = self.connected_names if server_name is None else [server_name]

        for name in closing:
            self.closed.append(name)
            self._connected.discard(name)

    def _require_connection(self, server_name: str) -> None:
        if server_name not in self._connected:
            message = f'The MCP server "{server_name}" is not connected; activate it first.'
            raise McpUsageError(message)


def image_call_intel() -> McpCallIntel:
    return McpCallIntel(
        blocks=[
            McpContentIntel(kind=MCP_CONTENT_KIND_TEXT, text='a picture follows'),
            McpContentIntel(
                kind=MCP_CONTENT_KIND_IMAGE, base64_data=ONE_PIXEL_PNG, mime_type='image/png'
            ),
        ]
    )
