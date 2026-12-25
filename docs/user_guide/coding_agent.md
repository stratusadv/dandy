# The Coding Agent

**Domain concept:** the [Coding Agent bounded context](../domain_model/contexts.md#5-the-coding-agent-own-context)
— turns, session state, and a project-aware toolset built *on* the core
tool-calling loop.

**Lives in:** `dandy/application/agent/` (the generic `Agent` base class,
`SessionStore`, `DandySession`, turn attachments, and the universal toolset in
`intelligence/tools/`) and `dandy/application/coding/` (`CodingAgent`,
`CodingBot`, `InitBot`, `SessionNamingBot`, `AGENTS.md` folding, and
environment snapshots).

## What it is

`CodingAgent` (`dandy/application/coding/coding_agent.py`) is Dandy's reusable
coding-agent runtime — the same foundation that powers
[Dandy IDE](../getting_started/dandy_ide.md) and can be embedded directly in
any Python host:

```python
from pathlib import Path
from dandy import CancellationToken, project_context_scope
from dandy.application.coding.coding_agent import CodingAgent

with project_context_scope(Path('/path/to/project')):
    agent = CodingAgent(
        project_base_path='/path/to/project',
        cancellation_token=CancellationToken(),
    )
    try:
        result = agent.turn('Find and fix the failing auth test')
        print(result.text)
    finally:
        agent.close()
```

```text
your message
  │
  ▼
CodingAgent.turn            (dandy/application/coding/coding_agent.py)
  │  1. compact the persistent history if it approaches CONTEXT_SIZE
  │  2. run the core tool-calling loop:
  │       bot.llm.tools.prompt_to_intel(
  │           ..., tools=self.tools,
  │           message_history=self.history,
  │           replace_message_history=True,
  │           max_tool_iterations=self.max_tool_rounds)  # unlimited by default
  ▼
the agent's final answer (DefaultIntel)
```

`CodingAgent` subclasses [Agent](agent.md): turn execution, context-window
compaction, guard chains, and session save/load all come from the base class.
Each turn reuses the persistent `MessageHistory` (`replace_message_history=True`)
so conversation state accumulates cleanly across turns.

## Model routing (`AGENT_CONFIG`)

Coding bots resolve their LLM config name through `get_agent_llm_config()` and
`has_agent_llm_config()` against `AGENT_CONFIG` (defaulting to `'DEFAULT'`):

- `CodingBot` and `InitBot` use `AGENT_CONFIG['CODING']`.
- `SessionNamingBot` uses `AGENT_CONFIG['SIMPLE']`.
- `VISION_TOOLS` (`view_image`) and `AUDIO_TOOLS` (`listen_audio`) are included
  automatically when `AGENT_CONFIG['VISION']` / `AGENT_CONFIG['AUDIO']` resolve
  to an `LLM_CONFIGS` entry with a non-empty `MODEL`.

See [Configuration](../getting_started/configuration.md) for the full settings
format.

## Project instructions (`AGENTS.md`)

When the project root contains an `AGENTS.md` file, its content is folded into
the `CodingBot` system prompt as a **Project Instructions** section
(`read_agents_md` + `agents_md_section` in `dandy/application/coding/agents_md.py`).
Calling `agent.reload_agents_md()` re-reads the file and rebuilds the system
message only when its content actually changed, keeping provider prompt-cache
prefixes intact across unchanged turns.

`agent.run_init_pass()` runs a fresh `InitBot` conversation that inspects the
repository and writes or refreshes `AGENTS.md` (inlining the current file when
one exists), then calls `reload_agents_md()` so subsequent turns pick up the
updated instructions immediately.

## The toolset

`AGENT_TOOLS` (`dandy/application/agent/intelligence/tools/`) equips the agent
with a project-aware toolset:

- **File tools** — `list_directory`, `find_files`, `read_file` (single path,
  batched `file_paths`, or `count_lines`), `write_file`, `edit_file` (with
  near-miss hints and `.py`/`.json` syntax validation), `delete_file`,
  `create_directory`, `search_and_replace` (repo-wide replacement, dry-run by
  default), and `search_files` (`rg`-accelerated with Python fallback,
  `include` glob, `case_sensitive`, `context_lines`, `count`, `files_only`, and
  `invert` modes).
- **Commands** — `run_command` (head+tail output truncation and
  `background: true` jobs managed via `job_output` / `kill_job`), `git_status`,
  `git_diff`, `git_log`, and `git_show`.
- **Tests** — `run_tests` runs project test/lint/docs presets, auto-discovering
  from `TEST_COMMANDS`, `justfile`, `pytest`, or `npm test` and surfacing
  failing test IDs up front.
- **Clock** — `get_time` (local date/time or any named IANA timezone).
- **Web & browser** — `CodingAgent` adds `WEB_TOOLS` (`web_fetch`, plain-HTTP
  content extraction with HTML chrome removed) and `BROWSER_TOOLS` (see
  [The Browser Tool](browser_tool.md)).
- **Questions** — when an `ask_user` callback is passed to `CodingAgent`,
  `QuestionTool` lets the model pause and ask the host for clarification.
  Without `ask_user`, the tool is omitted so autonomous runs never block.
- **MCP servers** — when `MCP_SERVERS` is configured, four control tools
  (`activate_mcp_server`, `mcp_get_prompt`, `mcp_list_resources`,
  `mcp_read_resource`) join the tool array; each server connects only when
  activated (see [MCP Servers](mcp.md)).

Independent read-only tool calls requested in the same model turn run
concurrently on a thread pool while mutating and system-affecting calls run
sequentially in declared order. Every path resolves against
`project_context_scope` / `session.project_base_path`, and every `handle()`
returns a string (or `ToolResult`) without raising so the model can always
react to failures.

## Skills

Hosts can load prompt-only [skills](skill.md) from `SKILL.md` directories via
`load_project_skills(project_root)` (`dandy/application/skill/loader.py`):

| Source | Scope |
|---|---|
| `~/.config/dandy/skills/` | Global: every project on your machine |
| `<project>/.dandy/skills/` | Project: this project only (overrides global on name collision) |

Each skill is a folder holding a `SKILL.md` with YAML frontmatter:

```markdown
---
name: deploy
description: Deploy the app. Use when the user asks to ship or release.
---
Always deploy with `just deploy`, never push tags by hand.
```

Only `name` and `description` enter the system prompt; the full instructions
load on demand when the model calls `activate_skill`. Malformed files are
reported as issue strings and skipped without crashing the host.

## Context management & sessions

`CodingAgent` resolves its context window from its bot's `CONTEXT_SIZE`
(defaulting to `65536`) and compacts history down to 70% before requests
approach the limit ([Options and Context](options_and_context.md)).

Conversation state persists through the base [Agent](agent.md) methods
`save_session()` / `load_session()` and `SessionStore.for_project(path)`
(`<project>/.dandy/agent/sessions/<name>.json`). Before saving, incomplete
trailing tool rounds are quarantined into `interrupted_round`; on the next
turn, `CodingAgent._prepare_message()` summarizes any quarantined round so the
model knows prior work may be partial instead of blindly repeating it.

For concurrent or multi-project hosts, bind each run with
`project_context_scope(project_root)` and `cancellation_scope(token)` so
project paths and stop signals remain isolated across threads.
