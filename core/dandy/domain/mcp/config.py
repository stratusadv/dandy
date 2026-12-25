from dataclasses import dataclass, field

MCP_TRANSPORT_STDIO = 'stdio'
MCP_TRANSPORT_HTTP = 'http'
MCP_TRANSPORT_SSE = 'sse'

_MCP_TRANSPORTS = (MCP_TRANSPORT_HTTP, MCP_TRANSPORT_SSE)


@dataclass(frozen=True)
class McpServerConfig:
    """One validated MCP server entry: either a stdio command or a remote URL.

    ``active`` connects the server when it is registered instead of waiting for
    activation; ``timeout_seconds`` of 0 means "use the settings default".
    """

    name: str
    transport: str
    command: str = ''
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str = ''
    url: str = ''
    headers: dict[str, str] = field(default_factory=dict)
    description: str = ''
    active: bool = False
    timeout_seconds: int = 0

    @property
    def is_stdio(self) -> bool:
        return self.transport == MCP_TRANSPORT_STDIO


def parse_mcp_server_config(name: str, entry: dict) -> tuple[McpServerConfig | None, str]:
    """One configured entry as a config, or the reason it is unusable.

    Nothing raises: a malformed entry is a configuration issue the caller
    reports (the same deterrence as the skill loader), because a typo in one
    server must not stop the others from loading.
    """
    if not name.strip():
        return None, 'empty server name'

    url = entry.get('url')
    command = entry.get('command')

    if isinstance(url, str) and url.strip():
        return _parse_remote_config(name, entry, url.strip())

    if isinstance(command, str) and command.strip():
        return _parse_stdio_config(name, entry, command.strip())

    if url is not None and not isinstance(url, str):
        return None, '"url" must be a string'

    if command is not None and not isinstance(command, str):
        return None, '"command" must be a string'

    return None, 'entry needs a "command" (stdio server) or a "url" (remote server)'


def _parse_common(entry: dict) -> tuple[str, int, list[str]]:
    description = entry.get('description') or ''
    timeout_value = entry.get('timeout_seconds', 0)
    timeout_seconds = timeout_value if isinstance(timeout_value, int) and timeout_value > 0 else 0

    return (
        description if isinstance(description, str) else '',
        timeout_seconds,
        [str(item) for item in entry.get('args', []) or []],
    )


def _parse_stdio_config(name: str, entry: dict, command: str) -> tuple[McpServerConfig | None, str]:
    if isinstance(entry.get('url'), str) and entry['url'].strip():
        return None, 'entry has both "command" and "url"; keep one'

    transport_value = entry.get('transport')

    if transport_value not in (None, '') and transport_value != MCP_TRANSPORT_STDIO:
        return None, f'stdio entry cannot use transport "{transport_value}"'

    env = _parse_string_map(entry.get('env'), 'env')

    if isinstance(env, str):
        return None, env

    cwd = entry.get('cwd')

    if cwd is not None and not isinstance(cwd, str):
        return None, '"cwd" must be a string'

    description, timeout_seconds, args = _parse_common(entry)

    return (
        McpServerConfig(
            name=name,
            transport=MCP_TRANSPORT_STDIO,
            command=command,
            args=args,
            env=env or {},
            cwd=cwd or '',
            description=description,
            active=_parse_active(entry.get('active')),
            timeout_seconds=timeout_seconds,
        ),
        '',
    )


def _parse_remote_config(name: str, entry: dict, url: str) -> tuple[McpServerConfig | None, str]:
    if isinstance(entry.get('command'), str) and entry['command'].strip():
        return None, 'entry has both "command" and "url"; keep one'

    if url.partition('://')[0] not in ('http', 'https'):
        return None, f'"url" must be an http(s) endpoint, got "{url}"'

    transport_value = entry.get('transport') or MCP_TRANSPORT_HTTP

    if transport_value not in _MCP_TRANSPORTS:
        return None, f'unknown transport "{transport_value}" (use "http" or "sse")'

    headers = _parse_string_map(entry.get('headers'), 'headers')

    if isinstance(headers, str):
        return None, headers

    description, timeout_seconds, _args = _parse_common(entry)

    return (
        McpServerConfig(
            name=name,
            transport=transport_value,
            url=url,
            headers=headers or {},
            description=description,
            active=_parse_active(entry.get('active')),
            timeout_seconds=timeout_seconds,
        ),
        '',
    )


def _parse_string_map(value: object, key: str) -> dict[str, str] | str:
    """The map as {str: str}, or the reason it is not one."""
    if value is None:
        return {}

    if not isinstance(value, dict):
        return f'"{key}" must be an object of string values'

    if any(not isinstance(item_name, str) for item_name in value):
        return f'"{key}" keys must be strings'

    return {item_name: str(item_value) for item_name, item_value in value.items()}


def _parse_active(value: object) -> bool:
    if isinstance(value, bool):
        return value

    if isinstance(value, str):
        return value.lower() in ('true', '1', 'yes')

    return bool(value)
