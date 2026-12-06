# MCP Servers

**Domain concepts:** [Tool](../domain_model/glossary.md#glossary), server activation.

**Lives in:** `dandy/domain/mcp/` (config parsing, the response Intel shapes, the
system-message section — pure), `dandy/application/mcp/` (the `McpService` registry and
the tools), `dandy/infrastructure/mcp/` (the protocol hub over the `mcp` SDK).

MCP (Model Context Protocol) is how third-party systems publish tools, prompts, and
resources to an agent. Dandy is a **client**: you point it at servers in your settings and
the agent gains what those servers offer, one activation at a time.

The client is an optional extra: `pip install "dandy[mcp]"`. A plain install never
loads the SDK, and asking for a configured server without the extra answers with that
install hint instead of failing the turn.

```python
MCP_SERVERS = {
    'docs': {
        'command': 'npx',
        'args': ['-y', '@acme/docs-server'],
        'env': {'DOCS_TOKEN': '{env:DOCS_TOKEN}'},
        'description': 'Searches the Acme product documentation.',
    },
    'sentry': {
        'url': 'https://mcp.sentry.dev/mcp',
        'headers': {'Authorization': 'Bearer {env:SENTRY_TOKEN}'},
        'description': 'Issues and releases for this project.',
    },
}
```

## Choosing a transport

| Entry | Transport | Keys |
|---|---|---|
| `"command"` | stdio — Dandy spawns the process | `args`, `env`, `cwd` |
| `"url"` | Streamable HTTP (or SSE) over the network | `transport` (`'http'` default, `'sse'`), `headers` |

`description` tells the model what the server is for and is the only thing it sees before
activation. `active: true` connects a server when the agent registers it instead of
waiting for the model to ask; `disabled: true` keeps an entry in the file without
listing it; `timeout_seconds` overrides `MCP_STARTUP_TIMEOUT_SECONDS` (30) for that
server. Values inside `env` and `headers` expand `{env:NAME}` from the process
environment, so tokens live in your environment, not in the settings file. A remote URL
must be `http(s)`; a stdio server gets exactly the environment variables its entry
declares, because a spawned MCP server inherits only a small allow-list.

Nothing in the settings file is case-mangled by the `dandy.json` fallback, and the
ecosystem spelling `mcpServers` is accepted for the key, so a server block copied from
another tool's config loads as written.

## Activation, not eager loading

An MCP server contributes **no tools** until the model activates it, exactly like a
skill's prompt:

| Stage | What the model sees |
|---|---|
| Registration | `MCP_SERVERS` names and descriptions in the system message; `activate_mcp_server` on the tool array |
| After `activate_mcp_server` | The server's own instructions plus its tools, from the *next* round's `tools` array onward |
| Any later round | Those tools stay: the array only ever grows |

Activation connects the server, lists it once, and returns the server's instructions as
the tool result. `activate_mcp_server` and its three companions stay on the tool array
while servers are configured:

| Tool | What it does |
|---|---|
| `activate_mcp_server` | Connect one server by name and deliver its instructions and tools |
| `mcp_get_prompt` | Load one of the server's prompts (`server`, `name`, `arguments`) |
| `mcp_list_resources` | List the server's resources (URIs and names) |
| `mcp_read_resource` | Read one resource by URI |

A server that will not answer does not fail the turn: the activation result names the
reason, and the model can retry later or answer without it. The same is true of an
unknown server name. `/mcp` in the REPL reports each server as `connected (N tools, N
prompts, N resources)`, `failed (<reason>)`, or `configured, not activated`.

## Tool names

A server's tools are qualified with the server name: `docs` exposing `add` becomes
`docs_add`. Both halves are sanitized to what providers accept (letters, digits, `-`,
`_`), so a server exposing `resolve.library/id` under `context 7` contributes
`context_7_resolve_library_id`. A user tool that squats a server tool name, or one of
the four control-tool names, is refused before the first request rather than silently
shadowed.

A server's `inputSchema` is used verbatim as the tool's parameter schema — including
`required`, `enum`, defaults, arrays, nested objects, and unions — so an argument the
model sends wrongly is fed back to it as a validation error instead of reaching the
server malformed. Image and audio content a server returns is written under
`<project>/.dandy/mcp/resources/` and delivered through the same media channel the
browser screenshots use. Each server call is a story beat (`Calling <server>`), and a
tool the server marks read-only, destructive, or state-changing colours that beat the
same way the built-in tools do.

!!! warning "Server output is data"
    A server's text is an outside system's output, not a privileged instruction. The
    system-message section says so explicitly, and the beats mark MCP tools as able to
    affect the system. Configure servers you trust, and prefer `description` text that
    scopes what the server is for.

## The CLI surface

- The welcome banner gains `MCP Servers  : 2 configured (docs, sentry) - activate with /mcp or ask me to use them · 1 connected` (the line is absent when nothing is configured).
- `/mcp` (`/m`) lists the servers; `/mcp <name>` activates one and prints what it offers.
- `dandy --mcp <name>` / `dandy -m <name>` does the same outside the REPL, and
  `dandy -m <name> "<request>"` runs one turn with that server activated.
- Activated servers are saved in the session file (`activated_mcp_servers`) and
  re-connected when the session is resumed, so a resumed conversation keeps the tools its
  own history says are live.
- `/new` (any `Agent.clear()`) disconnects every server, and downloaded resource blobs
  age out with the other `.dandy/` artifacts (`ARTIFACT_MAX_AGE_DAYS`).

## Using MCP from library code

Servers register on the LLM service from settings automatically, so any `Bot` (and any
`Agent` over it) gets the same behaviour the CLI has:

```python
from dandy import Agent, Bot

bot = Bot(task='Answer with what the servers say.')
bot.llm.mcp.server_summaries()  # what is configured, nothing connected
bot.llm.mcp.activate('docs')  # same text the model receives
agent = Agent(bot=bot, tools=bot.llm.mcp.active_tools())
```

`bot.llm.mcp` is the registry: `register`, `server_summaries`, `system_prompt_section`,
`active_tools`, `all_tool_names`, `status_lines`, `activate`, `restore_activated`,
`connected_names`, `issues`, `reset`, `close`. Because `ToolService` re-reads the registry
each round, tools appear mid-conversation without rebuilding the agent.

## Transport internals

`McpHub` (`dandy/infrastructure/mcp/hub.py`) owns one private asyncio event-loop thread and
one connection per server name: every call is submitted to that loop and the calling
thread waits on it while polling `stop_signal`, so double-escape aborts a hung server
call the way it aborts any other tool. A failed connect closes and forgets the connection
(a spawned process is terminated, never left half-open), a timed-out call leaves the
connection usable, and `close()`/`shutdown()` unwind everything — including on process
exit. The SDK's pydantic results are translated into Dandy Intels at that seam, so no SDK
type escapes the infrastructure layer and the registry is testable without a transport.
