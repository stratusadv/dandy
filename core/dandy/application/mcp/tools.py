"""The tools an MCP server contributes, and the tools that drive MCP itself.

A server's tool is described by a JSON Schema it wrote, not by a Python
signature, so its parameter schema comes from `IntelFactory.json_schema_to_intel_class`
(the one seam `BaseTool` caches its derived schema on) and the validated keyword
arguments are forwarded to the server unchanged.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.mcp.store import block_is_audio, block_is_image, store_content_block
from dandy.domain.intel.factory import IntelFactory
from dandy.domain.mcp.intel import (
    MCP_CONTENT_KIND_AUDIO,
    MCP_CONTENT_KIND_IMAGE,
    MCP_CONTENT_KIND_TEXT,
    McpCallIntel,
    McpToolIntel,
)
from dandy.domain.tool.naming import qualified_tool_name
from dandy.domain.tool.tool import BaseTool, ToolResult

if TYPE_CHECKING:
    from dandy.application.mcp.service import McpService
    from dandy.domain.intel.intel import BaseIntel

ACTIVATE_MCP_SERVER_TOOL_NAME = 'activate_mcp_server'
MCP_GET_PROMPT_TOOL_NAME = 'mcp_get_prompt'
MCP_LIST_RESOURCES_TOOL_NAME = 'mcp_list_resources'
MCP_READ_RESOURCE_TOOL_NAME = 'mcp_read_resource'

MCP_CONTROL_TOOL_NAMES = (
    ACTIVATE_MCP_SERVER_TOOL_NAME,
    MCP_GET_PROMPT_TOOL_NAME,
    MCP_LIST_RESOURCES_TOOL_NAME,
    MCP_READ_RESOURCE_TOOL_NAME,
)

_EMPTY_OBJECT_SCHEMA = {'type': 'object', 'properties': {}}


def call_intel_to_result(intel: McpCallIntel, name_hint: str = 'content') -> str | ToolResult:
    """A server's content blocks as tool output, with media handed to the model as files.

    Text blocks read in order, structured content rides along as JSON, and an
    image or audio block is written into the project and returned in a
    `ToolResult` so the tool loop attaches it to the conversation natively. A
    call the server reported as failed returns the server's own text as the
    result, which is what lets the model correct itself.
    """
    lines: list[str] = []
    media_paths: dict[str, list] = {'image': [], 'audio': []}

    for block in intel.blocks:
        if block.kind == MCP_CONTENT_KIND_TEXT:
            lines.append(block.text)
            continue

        saved_path = store_content_block(block, name_hint)

        if saved_path is None:
            lines.append(f'[{block.kind} content that could not be read: {block.mime_type}]')
            continue

        if block.kind == MCP_CONTENT_KIND_IMAGE or (block.base64_data and block_is_image(block)):
            media_paths['image'].append(saved_path)
            lines.append(f'[image saved to {saved_path}]')
            continue

        if block.kind == MCP_CONTENT_KIND_AUDIO or (block.base64_data and block_is_audio(block)):
            media_paths['audio'].append(saved_path)
            lines.append(f'[audio saved to {saved_path}]')
            continue

        lines.append(f'[{block.kind} content saved to {saved_path}]')

    if intel.structured_text:
        lines.append(intel.structured_text)

    text = '\n'.join(line for line in lines if line)

    if intel.is_error:
        text = f'The MCP server reported an error: {text or "no detail was given."}'

    if media_paths['image'] or media_paths['audio']:
        return ToolResult(
            text=text,
            image_file_paths=tuple(media_paths['image']),
            audio_file_paths=tuple(media_paths['audio']),
        )

    return text or '(the server returned no content)'


class McpTool(BaseTool):
    """One server tool, exposed under a provider-safe qualified name.

    The server's `inputSchema` is the parameter schema (so the model sees the
    arguments exactly as the server described them), and the server's own
    annotations decide how a UI styles the tool's story beat.
    """

    can_affect_system = True

    def __init__(self, service: McpService, server_name: str, tool: McpToolIntel) -> None:
        self._service: McpService = service
        self._server_name: str = server_name
        self._tool_name: str = tool.name
        self._input_schema: dict = dict(tool.input_schema or _EMPTY_OBJECT_SCHEMA)

        self.name = qualified_tool_name(server_name, tool.name)
        self.description = (
            tool.description or f'The {tool.name} tool of the MCP server {server_name}.'
        )
        self.action_label = f'Calling {server_name}'
        self.can_mutate_state = not tool.read_only_hint
        self.is_dangerous = tool.destructive_hint

        super().__init__()

        self._parameters_intel_class = IntelFactory.json_schema_to_intel_class(
            self._input_schema, f'{self.name.title().replace(" ", "")}Intel'
        )

    def get_parameters_intel_class(self) -> type[BaseIntel]:
        return self._parameters_intel_class

    def to_function_dict(self) -> dict:
        """The wire description: the server's own schema, not a pydantic re-render.

        The model should see the arguments exactly as the server documented them,
        and a schema the derived Intel class cannot express (a property with no
        declared type) still describes a real tool, so the schema travels as
        written. The derived class still validates what the model sends.
        """
        return {
            'type': 'function',
            'function': {
                'name': self.name,
                'description': self.description,
                'parameters': wire_parameters_schema(self._input_schema),
            },
        }

    @tool_error('calling an MCP tool')
    def handle(self, **arguments: Any) -> str | BaseIntel | ToolResult:
        return self._service.call_tool(
            self._server_name,
            self._tool_name,
            _without_omitted_arguments(arguments),
            name_hint=self._tool_name,
        )

    def action_output(self, **kwargs: Any) -> str:
        return _arguments_summary(kwargs)


class ActivateMcpServerTool(BaseTool):
    name = ACTIVATE_MCP_SERVER_TOOL_NAME
    description = (
        'Connect to a configured MCP server by name so its tools become available '
        "from the next step onward. The result carries the server's own "
        'instructions plus the list of tools, prompts, and resources it offers.'
    )

    action_label = 'Using MCP Server'
    can_affect_system = True
    is_dangerous = True

    def __init__(self, service: McpService) -> None:
        self._service: McpService = service

        super().__init__()

    @tool_error('activating an MCP server')
    def handle(self, name: str) -> str:
        return self._service.activate(name)

    def action_output(self, **kwargs: Any) -> str:
        return str(kwargs.get('name') or '')


class McpGetPromptTool(BaseTool):
    name = MCP_GET_PROMPT_TOOL_NAME
    description = (
        "Load one of an MCP server's prompts by name, with its arguments as an "
        'object, and get the prompt text back to follow or use as context.'
    )

    action_label = 'Reading MCP Prompt'
    can_affect_system = True

    def __init__(self, service: McpService) -> None:
        self._service: McpService = service

        super().__init__()

    @tool_error('getting an MCP prompt')
    def handle(self, server: str, name: str, arguments: dict | None = None) -> str:
        return self._service.get_prompt(server, name, arguments or {})

    def action_output(self, **kwargs: Any) -> str:
        return f'{kwargs.get("server", "")}:{kwargs.get("name", "")}'


class McpListResourcesTool(BaseTool):
    name = MCP_LIST_RESOURCES_TOOL_NAME
    description = (
        'List the resources an MCP server exposes (uri, name, description) so one '
        'can be read with mcp_read_resource.'
    )

    action_label = 'Listing MCP Resources'
    can_affect_system = True

    def __init__(self, service: McpService) -> None:
        self._service: McpService = service

        super().__init__()

    @tool_error('listing MCP resources')
    def handle(self, server: str) -> str:
        return self._service.list_resources(server)

    def action_output(self, **kwargs: Any) -> str:
        return str(kwargs.get('server') or '')


class McpReadResourceTool(BaseTool):
    name = MCP_READ_RESOURCE_TOOL_NAME
    description = (
        'Read one resource of an MCP server by its uri. Text comes back inline; '
        'image, audio, and binary resources are saved as files in the project.'
    )

    action_label = 'Reading MCP Resource'
    can_affect_system = True

    def __init__(self, service: McpService) -> None:
        self._service: McpService = service

        super().__init__()

    @tool_error('reading an MCP resource')
    def handle(self, server: str, uri: str) -> str | BaseIntel | ToolResult:
        return self._service.read_resource(server, uri)

    def action_output(self, **kwargs: Any) -> str:
        return f'{kwargs.get("server", "")}:{kwargs.get("uri", "")}'


MCP_CONTROL_TOOLS: tuple[type[BaseTool], ...] = (
    ActivateMcpServerTool,
    McpGetPromptTool,
    McpListResourcesTool,
    McpReadResourceTool,
)


def wire_parameters_schema(input_schema: dict) -> dict:
    """A server's input schema in the shape the provider's tools field expects.

    Providers require an object schema with a properties map; a server that
    published a schema without them gets the empty-argument shape rather than a
    schema the provider rejects for the whole request.
    """
    schema = dict(input_schema) if isinstance(input_schema, dict) else {}
    properties = schema.get('properties')

    schema['type'] = 'object'

    if not isinstance(properties, dict):
        schema['properties'] = {}

    return schema


def _without_omitted_arguments(arguments: dict) -> dict:
    """Drop the arguments the model left out, so the server applies its own defaults.

    An optional property the model omitted reads as None, which the server would
    see as an explicit null; only values the model actually gave are forwarded.
    """
    return {name: value for name, value in arguments.items() if value is not None}


def _arguments_summary(arguments: dict, limit: int = 120) -> str:
    if not arguments:
        return ''

    parts = [
        f'{name}={value}' if isinstance(value, (int, float, bool)) else f'{name}={value!r}'
        for name, value in arguments.items()
    ]
    summary = ', '.join(parts)

    return summary if len(summary) <= limit else f'{summary[:limit]}...'
