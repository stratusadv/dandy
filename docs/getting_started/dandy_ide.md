# Dandy IDE

**Dandy IDE** (`dandy-ide`) is Dandy's hands-first desktop GUI and headless MCP
server, built directly on the core `dandy` framework and its
[Coding Agent](../user_guide/coding_agent.md) runtime.

## Install

Install it as an isolated desktop tool with [uv](https://docs.astral.sh/uv/):

```bash
uv tool install dandy-ide
```

Or install it alongside the core library via the `ide` extra:

```bash
pip install "dandy[ide]"
```

Verify the install:

```bash
dandy-ide --version
```

## Launch

```bash
dandy-ide                  # open the current or last-used project
dandy-ide /path/to/project # open a specific project directory
dandy-ide -f               # stay attached to the terminal (foreground mode)
dandy-ide mcp              # run the headless local MCP server over stdio
```

By default, `dandy-ide` detaches cleanly from the terminal, acquires a
single-instance lock, and logs to `~/.cache/dandy/dandy-ide.log`.

## Configure

Dandy IDE shares the same credentials, skills, and settings paths as `dandy`
core (`DandyPaths` / `load_dandy_env`):

- **User-global** (`~/.config/dandy/` or `%APPDATA%/dandy/`):
  - `.env` — shared LLM credentials (`AI_API_HOST`, `AI_API_KEY`, `LLM_DEFAULT_MODEL`, `LLM_THINKING_MODEL`, `LLM_VISION_MODEL`, `LLM_AUDIO_MODEL`)
  - `dandy.json` — optional global JSON configuration
  - `skills/` — global prompt-only `SKILL.md` skills
  - `ide/` — IDE preferences (`settings.json`, `theme.json`, `keymap.json`, `recent_projects.json`, custom `icons/`)
- **Project-local** (`<project>/.dandy/`):
  - `.env` and `dandy.json` — optional project-scoped overrides
  - `skills/` — project-scoped `SKILL.md` skills (override global skills of the same name)
  - `agent/sessions/` — saved coding-agent sessions
  - `ide/workspace.db` — SQLite WAL workspace store (chats, specs, plans, tasks, deviations)
- **Ephemeral cache** (`~/.cache/dandy/`):
  - `cache/` — SQLite LLM cache
  - `dandy-ide.log` and `dandy-ide.lock`
  - `snapshots/` — isolated read-only Sentinel verification snapshots

You can also configure endpoints, models, skills, and MCP servers directly from
the top bar's **LLM Connection** dropdown inside the IDE.

## The three-panel workflow

Dandy IDE organizes software crafting into three sliding panels:

1. **Explore** — lazy file tree with git status coloring, syntax-highlighted
   code viewer and inline Quick Edit, Changes staging/diff/commit workflow,
   Commit History viewer, and raster/SVG image preview.
2. **Chat** — read-only agentic workspace chat (`IdeChatAgent`) with live
   workspace state inspection, clickable `ide://` deep-links, and tools to
   draft specs, plans, and actions.
3. **Build** — specification authoring and autonomous delivery with
   **Auto | Quick | Full** AI triage, Zero State reconnaissance, interactive
   clarifying Questions, Crucible Tensions, Completion Criteria, post-completion
   Criteria Validation, ordered execution Plans & Tasks, Git checkpoint capture
   and 2-step rollback, autonomous coding (`IdeCodingAgent`) with live Steering
   and safe `Halt` / `Resume`, background Scout pre-briefing, and isolated
   Sentinel verification checks.

## Headless MCP server

Run `dandy-ide mcp` to expose the IDE's workspace operations (Explorer, Git,
Specs, Plans, Tasks, Chats, Deviations, Command Palette, Agent Console, and
headless screenshots) over stdio to external MCP clients.
