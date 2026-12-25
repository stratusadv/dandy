# Dandy IDE

A hands-first AI software-crafting IDE built with [pygame-ce](https://pyga.me/) and [ModernGL](https://moderngl.readthedocs.io/), powered by the **Dandy** AI framework (`core/dandy/`) and structured with strict inward-pointing Domain-Driven Design.

## Architecture

Layers live under `dandy_ide/`, with dependencies enforced continuously by `import-linter`:

- `shared/` — runtime Dandy settings builder (`build_runtime_settings` injected via `dandy.configure_settings`); imports nothing from outer IDE layers.
- `domain/` — pure Python core, no `pygame`: workspace state, sliding panels, explorer (`tree`, `viewer`, `editor`, `git_changes`, `git_diff_parser`, `search`, `image_preview`), discover chats, specifications/plans/tasks/deviations, markdown AST, command palette, settings schema, theme palettes, keymap chords, and complete `typing.Protocol` ports (`repositories.py`, `ports/`).
- `application/` — pure Python use-case services (`IdeService` facade, `WorkspaceService`, `ExplorerService`, `DiscoverService`, `PlanningService`, `ConsoleService`, `PaletteService`, `CodeService`, `GitWorkflowService`, `KeymapService`).
- `infrastructure/` — adapters: `SqliteStateRepository` (WAL SQLite at `<project>/.dandy/ide/workspace.db`), `FileDocumentRepository`, `FileImageRepository`, `GitCodeRepository`, `DiskFileTreeRepository`, `ProcStatsRepository`, `GitStatusWorker`, `GitActionWorker`, `SentinelWorker`, `JsonSettingsRepository`, `JsonThemeRepository`, `JsonKeymapRepository`, `DefaultConnectionMonitor`, `EnvLlmConfigRepository`, `WorkspaceRenderer` + GPU/CRT/ambient shader effects, `visual_matrix/` headless visual verifier, and `intelligence/` (Dandy agents, bots, tools, usage monitor).
- `presentation/` — inbound adapters: `launcher.py` (`dandy-ide` & `dandy-ide mcp`), `WorkspaceApp` (pygame-ce event/render loop + `DisplaySyncController` + `render_fingerprint`), `composition.py` (DI wiring), `mcp_server.py` (local headless MCP server), `smoke.py`, and `input_routing/`.

## Install & Run

From the repository root (monorepo `uv` workspace):

```bash
just setup       # uv sync --all-packages --all-extras
just ide         # uv run dandy-ide [project]
just mcp         # uv run dandy-ide mcp (headless stdio MCP server)
```

Or install the `dandy-ide` package and launch directly from any project directory:

```bash
dandy-ide .
```

`dandy-ide` detaches into a standalone process by default (logging to `~/.cache/dandy/dandy-ide.log`). Pass `-f` / `--foreground` (or set `DANDY_IDE_FOREGROUND=1`) to stay attached to your terminal.

### Configure an LLM endpoint

Point Dandy IDE at any OpenAI-compatible endpoint via environment variables, `<project>/.dandy/.env`, `~/.config/dandy/.env`, or `~/.config/dandy/dandy.json` (or edit credentials in-app from the top-bar LLM Connection dropdown):

```env
AI_API_HOST=https://api.example.com
AI_API_PORT=443
AI_API_KEY=your-api-key
LLM_DEFAULT_MODEL=your-default-model
LLM_THINKING_MODEL=your-thinking-model
```

## Workspace & Panels

Four sliding panels guide work from exploration to autonomous execution (`Explore → Discover → Spec → Plan`):

- **Explore** — project file tree, syntax-highlighted viewer & Quick Edit (`e`), image preview, repo-wide search, and full Git Changes & History workflow (staging, hunk staging, AI commit drafting, branch switcher, sync).
- **Discover** — read-only AI codebase exploration chats with clickable `ide://` deep-links and opt-in workspace drafting (`create_spec`, `create_plan`, `update_spec`, `manage_plan`).
- **Spec** — create Quick or Full specifications with AI Zero State discovery, clarifying questions, completion criteria, Back Planning, and non-editing criteria validation.
- **Plan** — ordered plans and tasks executed by the Dandy coding agent with live steering, task pre-scouting, Sentinel verification, git checkpoints, and deviation acknowledgement.

Additional UI surfaces include the `24px` top bar (project switcher, git branch & sync dropdown, LLM connection inspector/editor, settings, system pressure & token telemetry), collapsible bottom Agent Console (`` ` ``), Command Palette (`Ctrl+P`), and customizable themes, fonts, keybindings, and GPU shader effects.

### Unified Configuration & State Paths

- **Project-local (`<project>/.dandy/`)**: `.env`, `dandy.json`, `skills/`, `agent/sessions/`, `ide/workspace.db` (SQLite WAL), optional per-project `ide/icons/`.
- **User-global (`~/.config/dandy/` or `%APPDATA%/dandy/`)**: `.env`, `dandy.json`, `skills/`, `ide/settings.json`, `ide/theme.json`, `ide/keymap.json`, `ide/icons/`, `ide/recent_projects.json`, `ide/last_project`.
- **Ephemeral cache (`~/.cache/dandy/` or platform equivalent)**: `cache/` (LLM SQLite cache), `dandy-ide.log`, `dandy-ide.lock`, `snapshots/`.

## Testing & Verification

From the repository root:

```bash
just test-ide    # cd ide && uv run pytest (add -n auto for parallel runs)
just smoke       # headless pygame-ce one-frame smoke test
just visual      # render visual verification PNGs + check layout invariants
just icons       # render Dark/Light SVG icon contact sheet
just lint        # ruff check + format + 8 import-linter DDD contracts
```

## Headless MCP Server

Dandy IDE exposes its full workspace, explorer, planning, git, icon, and screenshot surfaces over a local MCP server (no display needed):

```bash
dandy-ide mcp [--project /path/to/repo] [--transport stdio|streamable-http]
```

Example MCP client config:

```json
{
  "mcpServers": {
    "dandy-ide": {
      "command": "dandy-ide",
      "args": ["mcp"]
    }
  }
}
```
