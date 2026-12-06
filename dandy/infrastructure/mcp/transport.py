"""The transports Dandy speaks to an MCP server over.

stdio goes through the SDK's own spawn parameters; a remote server's transport
is built here because the headers a server demands ride on the HTTP client the
transport uses.
"""

from typing import Any

from mcp import StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from dandy.domain.mcp.config import McpServerConfig, MCP_TRANSPORT_SSE


def stdio_parameters(config: McpServerConfig) -> StdioServerParameters:
    """The SDK's spawn parameters for one stdio entry.

    The SDK hands a spawned server only a small allow-list of inherited
    environment variables, so everything the entry declares is passed
    explicitly.
    """
    return StdioServerParameters(
        command=config.command,
        args=list(config.args),
        env=dict(config.env) or None,
        cwd=config.cwd or None,
    )


def remote_transport(config: McpServerConfig) -> Any:
    """The Streamable HTTP or SSE transport context for one remote entry."""
    headers = dict(config.headers) or None

    if config.transport == MCP_TRANSPORT_SSE:
        return sse_client(config.url, headers=headers)

    return streamable_http_client(config.url, http_client=create_mcp_http_client(headers=headers))
