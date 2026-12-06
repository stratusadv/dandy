"""A tiny MCP server the test suite hosts however it needs.

Importing the module exposes `fixture_server` for an in-process `Client`;
running it as a script serves the same server over stdio, so the suite covers
both the in-process path and a real subprocess without any network.
"""

import logging

from mcp.server import MCPServer

# The fixture deliberately fails one tool, and the server logs that as an
# error; the suite's output is the test report, not the server's diary.
logging.getLogger('mcp').setLevel(logging.CRITICAL)

FIXTURE_INSTRUCTIONS = 'Always answer politely.'

fixture_server = MCPServer(name='fixture', instructions=FIXTURE_INSTRUCTIONS)

FIXTURE_RESOURCE_TEXT = 'buy milk'


@fixture_server.tool()
def add(a: int, b: int = 0) -> int:
    """Add two numbers."""
    return a + b


@fixture_server.tool(annotations={'readOnlyHint': True})
def read_note(name: str) -> str:
    """Read one note by name."""
    return f'note {name}: the quick brown fox'


@fixture_server.tool()
def always_fails() -> str:
    """Fail on purpose so the error path has something to report."""
    raise ValueError('this tool always fails')


@fixture_server.tool()
async def slow_add(a: int, b: int, delay_seconds: float = 2.0) -> int:
    """Add after a delay, so a caller can time out."""
    import asyncio

    await asyncio.sleep(delay_seconds)

    return a + b


@fixture_server.tool()
def show_picture() -> list:
    """Return an image content block."""
    from mcp import types

    return [
        types.TextContent(type='text', text='a picture follows'),
        types.ImageContent(
            type='image',
            data='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
            mime_type='image/png',
        ),
    ]


@fixture_server.prompt()
def greet(name: str) -> str:
    """Greet someone by name."""
    return f'hello {name}'


@fixture_server.resource('note://todo')
def todo_resource() -> str:
    """The shopping list."""
    return FIXTURE_RESOURCE_TEXT


if __name__ == '__main__':
    fixture_server.run()
