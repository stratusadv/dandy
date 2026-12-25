"""Translations from the MCP SDK's response models to Dandy's Intels.

The SDK's pydantic types stay inside this module: everything above the
infrastructure layer sees `dandy.domain.mcp.intel`, so an SDK upgrade cannot
reach the agent, the tool loop, or host UIs.
"""

import json
from typing import Any, Sequence

from mcp import Client, types

from dandy.domain.mcp.intel import (
    MCP_CONTENT_KIND_AUDIO,
    MCP_CONTENT_KIND_BLOB,
    MCP_CONTENT_KIND_IMAGE,
    MCP_CONTENT_KIND_OTHER,
    MCP_CONTENT_KIND_RESOURCE,
    MCP_CONTENT_KIND_TEXT,
    McpCallIntel,
    McpContentIntel,
    McpPromptArgumentIntel,
    McpPromptIntel,
    McpPromptTextIntel,
    McpResourceIntel,
    McpToolIntel,
)


def server_info_text(client: Client) -> str:
    """The server's self-reported name and version, or an empty string."""
    server_info = client.server_info

    if server_info is None:
        return ''

    version = f' {server_info.version}' if server_info.version else ''

    return f'{server_info.name}{version}'


def tools_to_intel(tools: Sequence[types.Tool]) -> list[McpToolIntel]:
    return [
        McpToolIntel(
            name=tool.name,
            description=tool.description or '',
            input_schema=dict(tool.input_schema or {}),
            read_only_hint=bool(tool.annotations and tool.annotations.read_only_hint),
            destructive_hint=bool(tool.annotations and tool.annotations.destructive_hint),
            open_world_hint=bool(tool.annotations and tool.annotations.open_world_hint),
        )
        for tool in tools
    ]


def prompts_to_intel(prompts: Sequence[types.Prompt]) -> list[McpPromptIntel]:
    return [
        McpPromptIntel(
            name=prompt.name or '',
            description=prompt.description or '',
            arguments=[
                McpPromptArgumentIntel(
                    name=argument.name,
                    description=argument.description or '',
                    required=bool(argument.required),
                )
                for argument in prompt.arguments or []
            ],
        )
        for prompt in prompts
    ]


def resources_to_intel(resources: Sequence[types.Resource]) -> list[McpResourceIntel]:
    return [
        McpResourceIntel(
            uri=str(resource.uri),
            name=resource.name or '',
            description=resource.description or '',
            mime_type=resource.mime_type or '',
        )
        for resource in resources
    ]


def call_result_to_intel(result: types.CallToolResult) -> McpCallIntel:
    """The blocks, structured payload, and error flag of one tool call."""
    return McpCallIntel(
        blocks=[_content_block_to_intel(block) for block in result.content or []],
        structured_text=_structured_text(result.structured_content),
        is_error=bool(result.is_error),
    )


def read_result_to_intel(result: types.ReadResourceResult) -> McpCallIntel:
    return McpCallIntel(blocks=[_content_to_intel(content) for content in result.contents or []])


def prompt_result_to_intel(result: types.GetPromptResult) -> McpPromptTextIntel:
    """The prompt's message texts joined for the model.

    Each message is labelled with its role so a server that returns both a
    system and a user message reads as one instruction block.
    """
    lines = [
        f'[{message.role}] {text}'
        for message in result.messages
        if (text := _message_text(message.content))
    ]

    return McpPromptTextIntel(description=result.description or '', text='\n\n'.join(lines))


def _content_block_to_intel(block: Any) -> McpContentIntel:
    block_type = getattr(block, 'type', '')

    if block_type == 'text':
        return McpContentIntel(kind=MCP_CONTENT_KIND_TEXT, text=str(getattr(block, 'text', '')))

    if block_type in ('image', 'audio'):
        return McpContentIntel(
            kind=MCP_CONTENT_KIND_IMAGE if block_type == 'image' else MCP_CONTENT_KIND_AUDIO,
            base64_data=str(getattr(block, 'data', '') or ''),
            mime_type=str(getattr(block, 'mime_type', '') or ''),
        )

    if block_type == 'resource_link':
        return McpContentIntel(
            kind=MCP_CONTENT_KIND_RESOURCE,
            uri=str(getattr(block, 'uri', '') or ''),
            text=str(getattr(block, 'name', '') or ''),
            mime_type=str(getattr(block, 'mime_type', '') or ''),
        )

    if block_type == 'resource':
        return _content_to_intel(getattr(block, 'resource', None), label_uri=True)

    return McpContentIntel(kind=MCP_CONTENT_KIND_OTHER, text=_describe(block))


def _content_to_intel(content: Any, label_uri: bool = False) -> McpContentIntel:
    """A resource's text or blob content, or a labelled placeholder for neither."""
    if content is None:
        return McpContentIntel(kind=MCP_CONTENT_KIND_OTHER)

    text = getattr(content, 'text', None)
    blob = getattr(content, 'blob', None)
    uri = str(getattr(content, 'uri', '') or '')
    mime_type = str(getattr(content, 'mime_type', '') or '')

    if isinstance(text, str):
        return McpContentIntel(
            kind=MCP_CONTENT_KIND_TEXT,
            text=f'{uri}: {text}' if label_uri and uri else text,
            mime_type=mime_type,
            uri=uri,
        )

    if isinstance(blob, str):
        return McpContentIntel(
            kind=MCP_CONTENT_KIND_BLOB, base64_data=blob, mime_type=mime_type, uri=uri
        )

    return McpContentIntel(kind=MCP_CONTENT_KIND_OTHER, text=_describe(content), uri=uri)


def _message_text(content: Any) -> str:
    text = getattr(content, 'text', None)

    return text if isinstance(text, str) else _describe(content)


def _structured_text(structured_content: Any) -> str:
    if structured_content is None:
        return ''

    return _describe(structured_content)


def _describe(value: Any) -> str:
    """A value as model-facing text: JSON for a structured payload, else str()."""
    dump = getattr(value, 'model_dump', None)

    if dump is None:
        return str(value)

    try:
        return json.dumps(dump(mode='json', exclude_none=True), default=str)
    except (TypeError, ValueError):
        return str(value)
