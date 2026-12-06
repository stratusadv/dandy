import re

_TOOL_NAME_SAFE_PATTERN = re.compile(r'[^A-Za-z0-9_-]+')
_TOOL_NAME_EDGE_PATTERN = re.compile(r'^[_-]+|[_-]+$')

TOOL_NAME_SEPARATOR = '_'


def sanitize_tool_name(name: str) -> str:
    """A tool name a provider will accept, built from an arbitrary name.

    Providers constrain function names to letters, digits, hyphen, and
    underscore, so every other character run collapses to one underscore and
    edges are trimmed. An empty result stays empty so callers can report the
    name as unusable rather than inventing one.
    """
    sanitized = _TOOL_NAME_SAFE_PATTERN.sub('_', name or '')
    return _TOOL_NAME_EDGE_PATTERN.sub('', sanitized)


def qualified_tool_name(server_name: str, tool_name: str) -> str:
    """The provider-facing name for one server's tool: ``<server>_<tool>``.

    Server and tool names come from third-party servers, so both halves are
    sanitized before they are joined: a server exposing ``resolve.library/id``
    under ``context 7`` becomes ``context_7_resolve_library_id``.
    """
    return f'{sanitize_tool_name(server_name)}{TOOL_NAME_SEPARATOR}{sanitize_tool_name(tool_name)}'
