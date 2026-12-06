# MCP client for the CLI agent

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-05-17-45

## End State

`dandy` connects to MCP servers declared in an ~~`MCP_SOURCES`~~ `MCP_SERVERS` setting: after the model
calls `activate_mcp_server` for a configured server, that server's tools appear in the
next round's request `tools` array under `<server>_<tool>` names, a call to one round-trips
through the server and comes back as a tool result, its prompts load through
`mcp_get_prompt`, and its resources list and read through `mcp_list_resources` /
`mcp_read_resource` — all proven by a hermetic suite that runs under both pytest and
`unittest discover` with no network and no API keys, alongside an over-real-stdio-subprocess
test and an over-local-Streamable-HTTP test, with `just lint-imports`, `just lint`,
`just docs-tests`, and the full suite green.

## Observable Concern

The `mcp` SDK is asyncio/anyio while every line of Dandy (and the blessed TUI that owns the
terminal) is synchronous — the assumption most likely to be wrong is that a single private
event-loop thread plus `run_coroutine_threadsafe(...).result()` gives correct teardown and
honours `stop_signal` mid-call without ever letting a second thread touch the terminal or an
abandoned server process linger.

## Current State

- Verified tool-loop seam: `dandy/application/tool/service.py:84-96` rebuilds each round's
  tool array from `user_tools + skill_service.active_tools()`, gated on
  `skill_service.active_tools_version` (a monotonic counter), and passes
  `tools=round_tools if (tools is not None or has_skill_tools) else None`. Results are
  truncated (`truncate_output`) and a `ToolResult`'s image/audio paths are appended as a
  follow-up user message (`_append_pending_media`).
- Verified `SkillService` (`dandy/application/skill/service.py`) is the proven shape for
  "registry that grows the tool array mid-conversation": `register`, `system_prompt_section`,
  `active_tools`, `active_tools_version`, `all_tool_names`, `activate`, `activated_names`,
  `restore_activated`, `reset`. `SkillService._has_unloaded_skills()` **reads
  `skill.prompt`**, which is why MCP prompts cannot be modelled as lazily-fetching skills.
- Verified `BaseTool` (`dandy/domain/tool/tool.py`) derives its wire schema from the `handle`
  signature only (no `inputSchema` injection point), and `SkillMethodTool`
  (`dandy/application/skill/tools.py`) shows the pattern for a tool instance built from a
  runtime callable; `tool_error` (`.../tools/tool_errors.py`) is the "return the error text,
  re-raise `RunStoppedError`" decorator.
- Verified the long-lived-external-resource pattern to copy: `browser_session`
  (`.../tools/browser/session.py`) — module singleton, lazy start, lock, `close()`,
  `atexit.register`, plus `CliAgent.close()` → `clear()` and the `.dandy/` artifact sweep in
  `dandy/interfaces/cli/project_maintenance.py` (`ARTIFACT_MAX_AGE_DAYS`).
- Verified settings surface: `dandy/shared/settings/default_settings.py` holds the settings
  (`TEST_COMMANDS`, `BROWSER_PATH`, `CLI_CONFIG`), and the JSON fallback
  (`dandy/shared/settings/json_load.py::_normalize_json_settings_keys`) upper-cases **every**
  top-level key *and* `LLM_CONFIGS`/`CLI_CONFIG` sub-keys — it would mangle a Claude-style
  `{"command": "npx", "args": [...]}` entry, so `MCP_SOURCES` needs an explicit exemption.
- Verified CLI surfaces to touch: `CLI_COMMANDS` registry (`dandy/interfaces/cli/commands.py`
  — `/m` is a free short), `DandyCli.__init__` (`dandy/interfaces/cli/cli.py:56-75`),
  `CliAgent.__init__`/`close`/`clear` (`dandy/application/agent/cli/cli_agent.py:39-66,176-185`),
  banner lines in `dandy/interfaces/cli/tui/banner.py`, session snapshot
  `AgentSession.activated_skills` (`dandy/application/agent/intel.py:41-53`) restored through
  `SkillService.restore_activated` (`dandy/application/agent/agent.py:477-483`).
- Verified import-linter contracts forbid infrastructure → application and application →
  interfaces edges; the documented seams are service/mixin composition, so the SDK adapter
  belongs in `dandy/infrastructure/mcp/` and the registry/tools in `dandy/application/mcp/`.
- **Probed** (not remembered): `mcp==2.3.0` installs on 3.11 in this repo's uv setup; pulls
  `anyio`, `httpx2`, `jsonschema`, `mcp-types`, `opentelemetry-api`, `pyjwt`,
  `sse-starlette`, `starlette`, `uvicorn`, `python-multipart`, `truststore` (18 packages,
  8 downloads) and requires `pydantic>=2.12` (repo has 2.14.2 — compatible).
- **Probed**: `from mcp import Client` + `mcp.client.stdio.StdioServerParameters`;
  `Client(...)` is an async context manager with `list_tools/list_prompts/list_resources/
  get_prompt/read_resource/call_tool`, `server_info`, `server_capabilities`, `instructions`;
  mode `'auto'` probes `server/discover` and falls back to the legacy `initialize`
  handshake. `Tool` fields are snake-cased (`input_schema`, `output_schema`, `annotations`
  with `read_only_hint`/`destructive_hint`/`open_world_hint`); `CallToolResult` has
  `content` / `structured_content` / `is_error`; resources return
  `TextResourceContents` or `BlobResourceContents`.
- **Probed**: `mcp.client.sse.sse_client` and `mcp.client.streamable_http.streamable_http_client`
  exist and `Transport` is a plain async-context-manager protocol, so any transport can be
  handed to `Client(transport)`; `streamable_http_client(url, http_client=...)` and
  `sse_client(url, headers=...)` accept custom headers (via
  `mcp.shared._httpx_utils.create_mcp_http_client(headers=...)`), which is how per-server
  auth headers get through.
- **Probed**: the SDK's `stdio_client` env is `get_default_environment() | server.env` — a
  **small allow-list** of inherited vars, so any var a server needs must be passed explicitly.
- **Probed**: blocking a sync `unittest.TestCase` on `run_coroutine_threadsafe(coro, loop)`
  from a private loop thread works, and `Client(in_process_server)` works inside
  `asyncio.run()` under `unittest` on 3.11 — so hermetic tests need no subprocess and no port.
- House style the change will follow: one class per file, service/mixin pairs,
  `intelligence/` test fixture dirs, `tests/` mirroring the layer layout, tool groups
  exported as `*_TOOLS` lists, `@tool_error` on every `handle`, `LlmUsageError`-style
  subsystem exceptions, no narrating comments, `tests/consts.py:@live_llm_test` gating.

## Plan

1. **Declare the dependency and the settings surface**
   - Add `mcp` to `dependencies` in `pyproject.toml` with a floor (`mcp>=2.3.0`) and a
     two-line note recording why the runtime dep grew (protocol + transports + the 3.11
     floor it respects); add `MCP_SOURCES: dict[str, dict] = {}` and
     `MCP_STARTUP_TIMEOUT_SECONDS: int = 30` to `dandy/shared/settings/default_settings.py`
     in the alphabetical-with-neighbours style, and mirror them in `tests/dandy_settings.py`
     (empty dict, so the suite stays hermetic).
   - Exempt `MCP_SOURCES` from key upper-casing in `json_load.py::_normalize_json_settings_keys`
     (entry keys are server names, sub-keys are the wire-shape `command`/`args`/`url`), and add
     `{env:NAME}` expansion for stdio `env` values and remote `headers` so `dandy.json` users
     can carry tokens without committing them.
   - Done when `uv sync --all-extras` resolves and a `dandy.json` round-trip test shows an
     `mcpServers`-shaped `MCP_SOURCES` entry arriving in the settings namespace byte-for-byte
     with its `{env:NAME}` values substituted.

2. **Infrastructure adapter over the SDK** — `dandy/infrastructure/mcp/`
   - `exceptions.py`: `McpError(DandyExternalError)`, `McpUsageError(DandyUsageError)`,
     `McpConnectionError(McpError)` (naming after `BrowserConnectionError`).
   - ~~`config.py`: `McpServerConfig` — parses one `MCP_SOURCES` entry into a validated
      shape~~ → `dandy/domain/mcp/config.py` (deviation 2): parses one `MCP_SERVERS` entry
      into a validated
     shape (`command`/`args`/`env`/`cwd` for stdio, `url`/`transport: 'http'|'sse'`/`headers`
     for remote, plus `description`, `active`, `disabled`, `timeout_seconds`), returning
     issues rather than raising, and builds the SDK's `StdioServerParameters` / transport.
   - `hub.py`: `McpHub` — one private event-loop thread (started lazily under an
     `RLock`, exactly as `BrowserSession` guards itself), one `Client` connection per
     server name, `connect(name)`, `capabilities(name)`, `call(name, method, ...)`
     returning a *plain dict/text* (the SDK's pydantic results never escape the
     infrastructure layer), `_shutdown` on close, `atexit.register(mcp_hub.close)`.
     Every `call` blocks with `run_coroutine_threadsafe(...).result(timeout)` on
     `stop_signal.wait(...)` polls so a double-escape aborts the turn like every other
     tool, and a failed connect closes and forgets the connection (never a half-open
     client, and a stdio child is always terminated).
   - Done when `tests/infrastructure/mcp/` proves connect/list/call/close over the
     in-process fixture server *and* over a real stdio subprocess (`intelligence/
     mcp_fixture_server.py`, no network), plus timeout, `stop_signal` abort, and
     bad-config issue reporting.

3. **Name policy in the domain** — `dandy/domain/tool/naming.py`
   - `sanitize_tool_name` (letters/digits/`_`/`-` survive, everything else collapses to `_`,
     collapse runs, trim edges) and `qualified_tool_name(server, tool)` →
     `<server>_<tool>`, both pure; used by the service and asserted by tests, so the
     provider-name constraint and the collision rules live in one domain file instead of
     scattered string work.
   - Done when `tests/domain/tool/test_naming.py` pins sanitization, qualification, and
     duplicate-name detection, and `domain` still imports only `shared`.

4. **The MCP tools** — `dandy/application/mcp/tools.py`
   - `McpTool`: a `BaseTool` instance built from one server `Tool`, `name` =
     `qualified_tool_name`, `description` from the server text, `handle(**kwargs)` forwarding
     to `hub.call(...)`; its parameter schema comes from the server's `input_schema`, not a
     Python signature, so it overrides `get_parameters_intel_class`/`to_function_dict` at the
     one seam `BaseTool` already caches on (`_handle_signature_intel_class`) using
     `IntelFactory` on the server schema; `@tool_error`, `RunStoppedError` re-raised.
   - Result flattening: text blocks joined, non-text blocks named, `structured_content`
     JSON-appended, `is_error` returned as the error text so the model can self-correct; an
     image/audio content block is written under `<project>/.dandy/mcp/resources/` and returned
     in a `ToolResult` so the existing media path shows it to the model.
   - Beat metadata mapped from the server's annotations: `read_only_hint` →
     `can_mutate_state=False`, `destructive_hint` → `is_dangerous=True`, every MCP tool
     `can_affect_system=True`; `action_label = 'Calling <Server>'`, `action_output` naming the call.
   - Plus `activate_mcp_server` (connect + deliver instructions/tools/prompts/resources as the
     tool result), `mcp_get_prompt`, `mcp_list_resources`, `mcp_read_resource` (blob resources
     saved to `.dandy/mcp/resources/`, image/audio mime types returned as `ToolResult` media),
     and `MCP_CONTROL_TOOLS` exported beside them.
   - Done when `tests/application/mcp/test_tools.py` shows schema passthrough, argument
     validation feeding back on bad input, `is_error` handling, media extraction, and beat flags.

5. **`McpService` — the registry that mirrors `SkillService`** — `dandy/application/mcp/`
   - `service.py`/`mixin.py` (`McpService(BaseService['…McpServiceMixin'])`, attached to
     `LlmService` beside `SkillServiceMixin`): `register(sources)`, `server_summaries()`,
     `system_prompt_section()` (one instruction paragraph plus a `- name: description` line per
     configured server, no tool schemas inlined), `active_tools()`,
     `active_tools_version`, `all_tool_names()`, `activate(name)`, `restore_activated(names)`,
     `reset()`, `close()`.
   - Lazy per server: nothing connects until `activate(name)` or `connect(name)`; a server
     whose entry sets `active: true` connects eagerly when the service registers it.
     Activation lists the server once, caches its `McpTool` set, and reports servers that
     failed to connect back to the model as a polite tool result (with the reason) instead of
     raising — same deterrence as `SkillService.activate` for an unknown name.
   - MCP **prompts** deliberately do *not* become `BaseSkill`s: `SkillService._has_unloaded_skills`
     reads `skill.prompt`, so a lazily-fetching prompt skill would force a network fetch for
     every prompt at registration. Prompts are listed in the MCP system-prompt section (name +
     description + argument names) and their text is fetched on demand by `mcp_get_prompt`.
   - Done when `tests/application/mcp/test_service.py` proves the version counter bumps on
     activation, activation is one-way per conversation and re-armed by `reset()`, and a dead
     server yields text, not an exception.

6. **The one tool-loop seam**
   - `ToolService.prompt_to_intel` merges two dynamic sources per round
     (`skill_tools + mcp_tools`, re-cached when *either* version counter moves) and
     `_validate_no_tool_name_collision` also rejects a user tool whose name collides with an
     MCP-generated name or with `MCP_CONTROL_TOOLS` — the array still only ever grows, and an
     agent with neither skills nor MCP servers is unchanged.
   - **Structural decision to flag before building**: the loop currently knows exactly one
     dynamic source. This step generalizes that to a second sibling source rather than
     special-casing MCP, matching the `active_tools()`/`active_tools_version` duck-type already
     in use; if the re-derivation shows a cleaner shared port (a `DynamicToolSource` protocol
     both services satisfy), that is the deviation to record.
   - Done when a per-round wire test (the `deepcopy` `side_effect` pattern from
     `tests/application/skill/test_tool_loop.py`) shows the MCP tool absent in round 1, present
     from the round after `activate_mcp_server` runs, and still present in later rounds.

7. **CLI wiring**
   - `CliAgent.__init__` reads `MCP_SOURCES` (via a shared
     `get_mcp_sources()` helper in `dandy/shared/settings/load.py`), registers the service on
     the bot, appends `system_prompt_section()` through the existing
     `LlmService.append_system_prompt`, and adds `MCP_CONTROL_TOOLS` to its tool list;
     `close()` closes the hub next to `browser_session.close()`, so `clear()`/`/new` reap
     servers. `AgentSession` gains `activated_mcp_servers`, saved by `save_session` and restored
     through `restore_activated` after the bot reset (the `activated_skills` path verbatim).
   - `/mcp` (short `/m`, one-shot `--mcp`/`-m`) in `CLI_COMMANDS`: bare prints each configured
     server with `configured / connected / failed (<reason>)`, `/mcp <name>` activates one and
     prints its tool/prompt/resource counts; `dandy -m <name> [request]` follows the
     `sessions`-style argument rule. `coding_guidelines_prompt` gets one line telling the model
     MCP servers must be activated before their tools exist.
   - `mcp_banner_line(service)` in `tui/banner.py` rides the welcome banner beside the skills
     line, in the `skills_banner_line` style: nothing prints when `MCP_SERVERS` is empty (the
     line is omitted, not shown as "none"), otherwise
     `2 configured (docs, sentry) - activate with /mcp or ask me to use them`, with
     `· 1 connected` appended when any server connected before the banner is drawn (an
     `active: true` entry, or one `/mcp <name>` activated in a resumed turn). The banner reads
     the registry, so a server that never connected is reported as configured — not as an
     error — and its failure reason surfaces only from `/mcp`. The `Config` line keeps its
     existing shape; MCP never changes it.
   - `.dandy/mcp/` joins the `project_maintenance.py` sweep so downloaded resource blobs and
     media blocks age out like attachments and screenshots.
   - Done when `tests/interfaces/cli/test_cli_mcp.py` (with `MCP_SOURCES` patched in
     `dandy.interfaces.cli.cli`) covers the command dispatch and one-shot form, the banner line,
     `/new` closing connections, and a save/resume round-trip that keeps activated servers.

8. **The end-to-end suite**
   - `tests/application/mcp/test_agent_mcp.py`: an `McpHub` bound to the in-process fixture
     server drives a real `Agent.turn` through a mocked `HttpConnector.request_to_response` —
     round 1's body carries `activate_mcp_server` and no MCP tool, round 2's body carries
     `docs__read_note`, the loop executes it against the live server, and the final answer
     reflects the server's text. Plus the real-stdio-subprocess and over-local-HTTP variants of
     step 2's transports run in the same suite under both runners.
   - Done when `just test` and
     `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings python -m unittest discover -v -t . ./tests`
     both pass them.

9. **Docs**
   - `docs/user_guide/mcp.md` (the `MCP_SOURCES` shape for stdio and remote, activation
     semantics, `active`/`disabled`, `{env:NAME}`, the tool-name rule, and the trust/prompt-injection
     warning); a member list for the new symbols in `docs/reference/*.md`; a `docs/changelog/v3.md`
     entry; `-h` usage picks `/mcp` up from the registry automatically.
   - Done when `just docs-tests` (strict mkdocs build) passes.

10. **Close the loop** — run the completion test below and quote its real output; set
    `Status: Executed`. No commit unless directly instructed.

## Completion Test

```bash
cd /home/nathanj/PycharmProjects/dandy
uv sync --all-extras                                             # mcp resolves into .venv
just lint-imports                                                # six contracts, still KEPT
just lint                                                        # ruff check + format --check
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m pytest tests/infrastructure/mcp tests/application/mcp \
  tests/domain/tool/test_naming.py tests/application/agent/intelligence/tools \
  tests/interfaces/cli/test_cli_mcp.py tests/shared/settings -q
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m pytest . -n auto -q                        # whole suite, hermetic
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=test-key \
  .venv/bin/python -m unittest discover -t . ./tests            # serial unittest runner
just docs-tests
```

Smoke (needs the real creds in `development.env`; reported honestly if skipped, never
claimed as a pass unseen):

```bash
just mcp-smoke   # scripts/mcp-smoke.sh — deviation 7 replaced the raw pipe below
```

~~~bash
# superseded by `just mcp-smoke` (deviation 7); kept as the original intent:
mkdir -p /tmp/mcp-smoke && cd /tmp/mcp-smoke && git init -q
cp /home/nathanj/PycharmProjects/dandy/tests/infrastructure/mcp/intelligence/mcp_fixture_server.py .
cat > dandy_settings.py <<'PY'
from tests.dandy_settings import *  # same LLM_CONFIGS/CLI_CONFIG as the test settings
MCP_SOURCES = {'fixture': {'command': 'python', 'args': ['mcp_fixture_server.py'],
                           'description': 'A fixture server with one tool, one prompt, one resource',
                           'active': True}}
PY
PYTHONPATH=/home/nathanj/PycharmProjects/dandy printf '/mcp\r\nread the fixture resource and tell me its text, then call the fixture tool with 20 and 22\r\n/quit\r\n' \
  | PYTHONPATH=/home/nathanj/PycharmProjects/dandy /home/nathanj/PycharmProjects/dandy/.venv/bin/python \
    /home/nathanj/PycharmProjects/dandy/dandy/interfaces/cli/main.py
~~~

Expected in the smoke output: the `fixture` server reported ~~connected~~ by `/mcp` (see
deviation 8: `configured, not activated` before activation), a story beat
whose label is the activation and then the tool call, the answer quoting `buy milk`, the number
`42`, and no `fixture` process left alive afterwards (`pgrep -f mcp_fixture_server.py` empty).

### Observed results (2026-12-06)

- `just lint-imports` — `Contracts: 6 kept, 0 broken.` (23 + 6 documented ignored imports)
- `just lint` — `All checks passed!` and `670 files already formatted`
- targeted pytest (`tests/infrastructure/mcp tests/application/mcp tests/domain/mcp
  tests/domain/tool/test_naming.py tests/application/agent/intelligence/tools
  tests/interfaces/cli/test_cli_mcp.py tests/shared/settings tests/shared/typing/test_schema.py`)
  — **441 passed, 41 subtests passed**
- `pytest . -n auto -q` — **1937 passed, 110 skipped, 151 subtests passed** (coverage gate:
  `Total coverage: 93.23%`, required 90%)
- `python -m unittest discover -t . ./tests` — **Ran 1966 tests — OK (skipped=29)**
- `just docs-tests` — `Documentation built in 4.41 seconds` (strict, no warnings)
- `uvx codespell .` — clean
- `just mcp-smoke` — `MCP SMOKE OK: server activated over stdio, resource text and tool
  result answered, no server process left, session recorded the activation` (`session
  records activated_mcp_servers: ['fixture']`; the live turn printed the `Using MCP Server` /
  `Reading MCP Resource` / `Calling fixture` beats and answered `buy milk` and `42`)

## Deviations

1. **The setting is named `MCP_SERVERS`, not `MCP_SOURCES`**
    - What: Every reference in this plan (`MCP_SOURCES`) is `MCP_SERVERS` in the code,
      settings files, docs, and tests.
    - Why: the entries are servers, not sources, and `sources` collides in meaning with the
      tool loop's `DynamicToolSource` port (deviation 5) that the same work introduced.
2. **`McpServerConfig`/`parse_mcp_server_config` live in `dandy/domain/mcp/config.py`, not
   `dandy/infrastructure/mcp/config.py`** (step 2)
    - What: the domain gained `mcp/config.py`, `mcp/intel.py`, and `mcp/prompts.py`; the
      infrastructure package kept only `exceptions.py`, `transport.py`, `hub.py`,
      `translate.py`.
    - Why: entry validation is pure policy (returns an issue string, never raises, never
      touches the SDK), and the system-message section is prompt policy — both belong in the
      domain so the registry can use them without an infrastructure import.
3. **The registry registers from settings inside `LlmService.__post_init__` (via
   `McpServiceMixin` + `get_mcp_servers()`), not from `CliAgent.__init__`** (step 7)
    - What: `MCP_SERVERS` reaches every `Bot` automatically; `CliAgent.register_mcp_servers`
      only surfaces `service.issues` for the CLI to print.
    - Why: MCP servers are a property of the LLM service (like `LLM_CONFIGS`), so a library
      `Bot`/`Agent` gets the same behaviour the CLI has instead of CLI-only wiring.
4. **Four control tools, exposed together while servers are configured** (step 4/5)
    - What: `activate_mcp_server`, `mcp_get_prompt`, `mcp_list_resources`, and
      `mcp_read_resource` are all wired from the first round (`MCP_CONTROL_TOOLS`), and they
      drop off once `close()` leaves the registry empty.
    - Why: prompts and resources have no schema worth hiding, and the model cannot read a
      resource it has no tool for; gating them behind activation would cost a wasted round
      per capability.
5. **The tool-loop seam became a named port, as step 6 anticipated**
    - What: `DynamicToolSource` (`dandy/domain/tool/dynamic.py`) —
      `active_tools`/`active_tools_version`/`all_tool_names` — and `ToolService` takes
      `dynamic_sources` instead of a second hardcoded sibling.
    - Why: the plan flagged this as the deviation to record if the re-derivation showed a
      cleaner shared port; it did, and the protocol documents the one rule both sources must
      honour (never block on outside work when polled between rounds).
6. **`mcpServers` is aliased to `MCP_SERVERS` in the JSON fallback** (step 1)
    - What: `_SETTINGS_KEY_ALIASES` in `dandy/shared/settings/json_load.py` maps the
      upper-cased `MCPSERVERS` back to `MCP_SERVERS`.
    - Why: the ecosystem's own config files spell the key `mcpServers`, and the generic
      upper-casing rule turns that into an attribute no one reads; the alias lets a block be
      copied in as written.
7. **The live smoke is a just recipe, `just mcp-smoke` → `scripts/mcp-smoke.sh`**
   (completion test)
    - What: the ad-hoc `printf | python main.py` pipe became a scripted driver (patching
      `Tui.get_user_input`, as `scripts/repl-smoke.sh` already does) plus assertions on the
      output, the surviving process list, and the saved session's `activated_mcp_servers`.
    - Why: the raw pipe depends on how the terminal echoes `
` and cannot assert anything;
      the repo's existing smoke script already proved the patched-input approach.
8. **`/mcp` before activation reports `configured, not activated` rather than `connected`**
   (smoke expectation)
    - What: the bare `/mcp` line was relaxed to accept either state; the smoke still requires
      the resource text, the `42`, the activation beats, and no surviving server process.
    - Why: the plan's own step 7 says the registry reports a server as configured and that
      connections happen on activation — an `active: false` entry cannot read "connected"
      before the model activates it. The script keeps `active: false` (deliberate: it is the
      path the plan calls the whole design), so `/mcp` correctly reports it unactivated.
