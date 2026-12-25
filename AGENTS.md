# AGENTS.md

Guidance for working in the **Dandy** repository (v3.0.0) — a two-package Python monorepo combining the **Dandy** AI framework (`core/dandy/`) and the **Dandy IDE** desktop application & MCP server (`ide/dandy_ide/`).

> This document is the **single source of truth** for agent rules across the entire repository (both `core/` and `ide/`). `ide/AGENTS.md` was merged here so core and IDE rules stay unified and never drift.

## Quick orientation

- **Monorepo (`uv` workspace, 2 packages)**:
  - `core/` (PyPI: `dandy` | `import dandy`): pure AI framework + shared coding-agent runtime (`dandy.application.coding.CodingAgent`, bots, prompts, structured intel, tools, skills, MCP, recording, caching). Runtime dependencies stay small (`pydantic>=2.12.3`, `requests>=2.32.3`, `typing-extensions>=4.16.0`, `python-dotenv>=1.0.0`, optional `mcp>=2.3.0`). **No `pygame-ce`, no `moderngl`, no bundled IDE fonts.**
  - `ide/` (PyPI: `dandy-ide` | `import dandy_ide`): hands-first desktop GUI (`pygame-ce`, `moderngl`) + local headless MCP server (`mcp>=2.3,<3`, bundled fonts/icons/defaults). Owns the `dandy-ide` console script (`dandy-ide [project]` for the GUI, `dandy-ide mcp` for the headless MCP server).
- **Runtime**: Python >= 3.11 (classifiers cover 3.11–3.14; CI hermetic matrix tests 3.11–3.14); `.python-version` pins 3.13 for local tooling. No `.venv` is committed — create one with `just setup` (or `just venv`).
- **Unified paths & env loading** (`core/dandy/shared/paths.py::DandyPaths` and `core/dandy/shared/env.py::load_dandy_env`):
  - **Project-local** (`<project>/.dandy/`): `.env`, `dandy.json`, `skills/`, `agent/sessions/`, `attachments/`, `browser/`, `logs/`, `ide/` (`workspace.db` in SQLite WAL mode, optional per-project `icons/`).
  - **User-global** (`~/.config/dandy/` or `%APPDATA%/dandy/`): `.env` (shared LLM credentials read by core and IDE), `dandy.json`, `skills/`, `ide/` (`settings.json`, `theme.json`, `keymap.json`, `icons/`, `recent_projects.json`, `last_project`).
  - **Ephemeral cache** (`~/.cache/dandy/` or `~/Library/Caches/dandy/` on macOS, `%LOCALAPPDATA%/dandy/` on Windows): `cache/` (LLM SQLite cache), `dandy-ide.log`, `dandy-ide.lock`, `snapshots/`.
  - **Env precedence (highest → lowest)**: process `os.environ` → `<project>/.dandy/.env` → `<project>/{dandy,development,dev,}.env` → `~/.config/dandy/.env` → `<project>/.dandy/dandy.json` → `~/.config/dandy/dandy.json`.
- **Extras & tooling**: `dandy[mcp]` installs `mcp>=2.3.0`; `dandy[ide]` installs `dandy-ide`. The `development` extra in `core/pyproject.toml` installs `mcp>=2.3.0`, `ruff`, `pytest`/`pytest-cov`/`pytest-xdist`, `ty`, `import-linter`, `build`/`twine`/`setuptools`/`wheel`, `Faker`, `hypothesis`. `codespell` is configured in root `pyproject.toml` and enforced by `.github/workflows/codespell.yml`.

## Essential commands

Environment:

```bash
just setup           # uv sync --all-packages --all-extras
just venv            # uv venv --clear .venv + uv sync --all-packages --all-extras --upgrade
just venv-upgrade    # re-sync dependencies
```

Tests:

```bash
just test-all        # test-core + smoke + test-ide
just test-core       # cd core && AI_API_KEY=placeholder uv run pytest -n auto
just test-ide        # cd ide && uv run pytest (pass `-n auto` for faster local runs)
just smoke           # headless pygame-ce IDE smoke test (`SDL_VIDEODRIVER=dummy`); prints `smoke ok`
just test-coverage   # core pytest with >=90% coverage gate
```

Lint / format / architecture / spelling:

```bash
just lint            # ruff check + ruff format --check (core/ + ide/dandy_ide/), core & ide lint-imports, IDE purity check
just lint-imports    # import-linter DDD contracts for both core/ (4 contracts) and ide/ (4 contracts)
uv run ruff check core/ ide/dandy_ide/
uv run ruff format core/ ide/dandy_ide/
uv run ty            # advisory type checking (ty.toml; warn-only, never a CI gate)
uvx codespell .      # spelling check (config in pyproject.toml; CI enforces via codespell.yml)
```

IDE, visual verification, docs & packaging:

```bash
just ide             # uv run dandy-ide [project]
just install-ide     # install/update the system-wide dandy-ide tool from ./ide and ./core
just mcp             # uv run dandy-ide mcp (headless stdio MCP server)
just visual          # render all VisualScenario PNGs to ide/screenshots/matrix/ + check layout invariants (--only <name>...)
just icons           # render all SVG icons to ide/screenshots/icons_sheet.png (--only <name/category>...)
just docs            # mkdocs serve (hot reload)
just docs-tests      # mkdocs build --strict (CI gate — broken docs fail CI)
just build           # uv build --all-packages --out-dir dist/
uv run twine check dist/*
```

- **After changing either `pyproject.toml`** (entry points, packages, deps), run `just setup` so editable workspace installs and console scripts stay in sync.
- **CI jobs (`.github/workflows/run_tests.yml`)**:
  - `hermetic` (matrix Python 3.11–3.14, `AI_API_KEY=placeholder`): runs `python -m unittest discover -v -t core ./core/tests` followed by `cd core && python -m pytest tests -q -n auto --cov=dandy --cov-config=pyproject.toml --cov-report=term --cov-fail-under=90`.
  - `ide` (Python 3.13): runs `python -m dandy_ide.presentation.smoke` and `cd ide && python -m pytest -q`.
  - `architecture`: runs `lint-imports` on both `core/` and `ide/`, IDE layer-purity grep, `ruff check core/ ide/dandy_ide/`, and `ruff format --check core/ ide/dandy_ide/`.
  - `package-build`: builds both `core` and `ide` wheels/sdists and runs `twine check dist/*`.
  - `documentation-testing`: runs `PYTHONPATH=core DANDY_SETTINGS_MODULE=tests.dandy_settings python -m mkdocs build --strict`.
  - `live-llm` / `optional-testing`: run with real LLM secrets (`AI_API_HOST`, `AI_API_KEY`, `DANDY_SETTINGS_MODULE`, `LLM_*_MODEL`, `OPENAI_*`); `optional-testing` sets `TESTING_NINES=1` on `workflow_dispatch`.
- **Mandatory IDE verification gates**:
  - Always run `just smoke` alongside `just test-ide` after any IDE change.
  - Every new or modified IDE UI surface, panel state, form, overlay, visual cue, theme role, or layout change **must** add or update a `VisualScenario` in `ide/dandy_ide/infrastructure/visual_matrix/scenarios.py` (covering real states: empty/locked, active/editing, populated, error/warning, Light/Dark contrast, compact/HiDPI when geometry changes), run `just visual` (or `--only <scenario>`), and **visually inspect the generated PNG(s)** in `ide/screenshots/matrix/`.
  - Whenever adding or editing any SVG icon, run `just icons` and **visually inspect `ide/screenshots/icons_sheet.png`** (optical centering, stroke weight, Dark/Light 16px & 24px legibility), then verify in context via `just visual`.

## DDD layering & enforced contracts

Both packages follow strict inward-pointing DDD layers, enforced continuously by `import-linter` (`just lint-imports` and CI):

### `core/dandy/` (4 contracts in `core/pyproject.toml`)

| Package | Layer | Role |
|---|---|---|
| `core/dandy/shared/` | shared kernel | Service/mixin/connector ABCs (`service/`, `connector/`), `exceptions.py`, `cancellation.py` (`CancellationToken`, `cancellation_scope`), `context.py` (`ProjectContext`, `project_context_scope`), `singleton.py`, `hashing.py`, `prompt_cache.py`, `typing/`, `utils.py`, `paths.py` (`DandyPaths`), `env.py` (`load_dandy_env`), `settings/` (`DandySettings`, `configure_settings`, JSON fallback), `files/`, `media.py`, `subprocess.py`, `jobs.py`, `debug.py`, `constants.py` |
| `core/dandy/domain/` | domain | Pure value objects & policy: `intel/` (`BaseIntel`, `IntelFactory`, `IntelService`), `tool/` (`BaseTool`, tool-call intel, `naming.py`, `DynamicToolSource`), `skill/` (`BaseSkill`), `mcp/` (`McpServerConfig`, server-answer Intels), `guard/` (`Guard`, `GuardChain`, repeat & context-pressure guards), `prompt/` (`Prompt` + `snippet/`), `tokens/` (dependency-free token estimation), `message/` (`Message`, `MessageHistory`, `compact_message_history`), `request/` (`LlmOptions`, `LlmRequestBody`, exceptions), `decision/` |
| `core/dandy/application/` | application | Use cases: `bot/` (`Bot`), `llm/` (`LlmService`, `LlmServiceMixin`), `decision/` (`Decision`, `DecisionService`), `tool/` (`ToolService`), `skill/` (`SkillService`, `load_project_skills`), `mcp/` (`McpService`, control tools, resource storage), `diligence/`, `agent/` (`Agent`, `SessionStore`, `DandySession`, `attachments/`, universal `AGENT_TOOLS`), `coding/` (`CodingAgent`, `agents_md.py`, `environment.py`, `CodingBot`, `InitBot`, `SessionNamingBot`, coding prompts) |
| `core/dandy/infrastructure/` | infrastructure | Adapters: `llm/` (`LlmConnector`, `LlmConfig`, `usage.py`), `http/` (`HttpConnector`, `streaming.py`, `timeout.py`), `file/` (`FileService`), `cache/` (`MemoryCache`, `SqliteCache`), `recorder/` (`Recorder`, `add_listener`, renderers, flight buffer, `*_events.py`), `mcp/` (`McpHub` event-loop thread over the `mcp` SDK), `future/` (`DaemonThreadPool`, `AsyncFuture`, `shutdown_futures`) |

- `core/dandy/__init__.py` is the **composition root** (thin re-export of the public API and `Dandy` namespace class; no logic).
- **Documented seams** (`ignore_imports` in `core/pyproject.toml`): `application → infrastructure` only for the service/mixin wiring (`Bot` → file/http mixins + `bot_events` + futures; `LlmService`/`Decision`/`ToolService` → `LlmConnector`, `LlmConfig`, futures, recorder event builders; diligence → `LlmConnector`; `application.mcp.service` → `infrastructure.mcp.hub`); `infrastructure → application` only for `TYPE_CHECKING` annotations (`bot_events` → `Bot`, `decision_events` → `Decision`, `LlmConnector` → `DiligenceHandler`).

### `ide/dandy_ide/` (4 contracts in `ide/pyproject.toml`)

| Package | Layer | Role |
|---|---|---|
| `ide/dandy_ide/shared/` | shared kernel | `dandy_settings.py` (`build_runtime_settings` injected into `dandy.shared.settings.configure_settings`) — imports nothing from outer IDE layers |
| `ide/dandy_ide/domain/` | domain | Pure Python, **no `pygame`**, no outer layers: `workspace`, `animation`, `console`, `events`, `project`, `agent`, `exceptions` (re-exports unified `dandy.shared.exceptions`), `repositories` (`typing.Protocol` ports), `serialization`, `settings_schema`, plus `discover/`, `explorer/` (`git_diff_parser.py`, `git_changes.py`, `editor.py`, `tree.py`, `viewer.py`, `search.py`, `image_preview.py`), `highlight/`, `keymap/`, `icons/`, `markdown/`, `palette/`, `planning/`, `ports/`, `settings/`, `theme/` |
| `ide/dandy_ide/application/` | application | Pure Python, **no `pygame`**, no `infrastructure`/`presentation`: `ide_service` (facade), `workspace_service`, `explorer_service`, `discover_service`, `discover_workspace_bridge`, `planning_service`, `console_service`, `palette_service`, `code_service`, `git_workflow_service`, `keymap_service` |
| `ide/dandy_ide/infrastructure/` | infrastructure | Adapters (never imports `presentation`): `sqlite_state/` (WAL SQLite store), `file_repository`, `image_repository`, `git_code_repository`, `file_tree`, `system_stats`, `background_worker`, `git_action_worker`, `sentinel_worker`, `workspace_snapshot`, `project_checks`, `noop_runners`, `json_settings`, `json_theme`, `json_keymap`, `atomic_io`, `key_input`, `display_scale`, `display_refresh`, `scale`, `fonts`, `assets`, `sound`, `crt_effect`, `screen_effects`, `rain_effect`, `retro_neon`, `ui_shaders`, `ambient_effects/` (`desk_moths.py`, `caustics.py`, `koi_pond.py`), `gpu_presenter`, `screenshot`, `visual_matrix/` (`models.py`, `fixtures.py`, `scenarios.py`, `invariants.py`, `runner.py`, `__main__.py`), `cli_target`, `connection_monitor`, `llm_config_store`, `project_context`, `skill_discovery`, `state_paths`, `icons/`, `system_theme/`, `intelligence/` (`bootstrap`, `intel/`, `prompts/`, `tools/`, `bots/`, `agents/`, `agent_runner`, `bot_runner`, `bot_extractors`, `activity`, `usage`), `workspace_renderer/` (`markdown.py`, `markdown_measure.py`, `widgets.py`, `frame.py`, per-surface layout & draw modules) |
| `ide/dandy_ide/presentation/` | presentation | `launcher.py` (CLI entry point `dandy-ide` + `dandy-ide mcp`, detached spawning, instance lock), `workspace_app.py` (pygame event/render loop), `display_sync.py`, `render_fingerprint.py`, `composition.py` (DI wiring), `mcp_server.py` (local MCP server), `smoke.py` (headless one-frame check), `copy_routing.py`, `scrollbar_drag.py`, `markdown_block_cache.py`, `input_routing/` (`commands.py`, `panel_keys.py`, `overlays.py`, `text_entry.py`, per-surface click routers) |

- **Monorepo boundary rule**: `ide/` depends on `core/`; `core/` **never** depends on `ide/`.
- Adding a genuinely new cross-layer import requires adding its exact `source.module -> imported.module` edge to the relevant `ignore_imports` in `pyproject.toml` with justification; otherwise move the symbol inward or depend through a port.

## Core framework (`core/dandy/`)

### Environment, settings & runtime primitives

1. **Settings resolution**: importing `dandy` instantiates `DandySettings` (`core/dandy/shared/settings/settings.py`), which imports the module named by `DANDY_SETTINGS_MODULE` (default `dandy_settings`) and falls back to `core/dandy/shared/settings/default_settings.py`.
2. **Programmatic configuration**: hosts (such as Dandy IDE) call `configure_settings(mapping, source_name=...)` (`core/dandy/shared/settings/settings.py`, exported from `dandy`) to inject runtime settings explicitly without mutating `sys.path` or `sys.modules`.
3. **JSON fallback**: when no usable `dandy_settings` module is found (or `LLM_CONFIGS.DEFAULT` lacks required `HOST`/`PORT`/`API_KEY`/`MODEL`), `DandySettings.load_user_settings` falls back to `<project>/.dandy/dandy.json`, then `~/.config/dandy/dandy.json` (`core/dandy/shared/settings/json_load.py`). Top-level and config keys are upper-cased; `OPTIONS` sub-keys stay lowercase (`LlmOptions` field names); `MCP_SERVERS` (`mcpServers` alias) preserves original casing.
4. **`LLM_CONFIGS`**: a `DEFAULT` entry is required (`core/dandy/infrastructure/llm/config.py`). Other configs inherit missing `HOST`/`PORT`/`API_KEY`/`CONTEXT_SIZE`/`PROMPT_CACHE_KEY` from `DEFAULT`.
5. **Scoped cancellation & project context**:
   - `CancellationToken` & `cancellation_scope(token)` (`core/dandy/shared/cancellation.py`, exported from `dandy`) provide per-run cooperative cancellation using `ContextVar` (isolated across concurrent threads/runs, propagated into `DaemonThreadPool` futures).
   - `ProjectContext` & `project_context_scope(project_root)` (`core/dandy/shared/context.py`, exported from `dandy`) scope `project_base_path` per run/thread so multi-project hosts never race on global session state.
   - `DaemonThreadPool` & `shutdown_futures(timeout_seconds=...)` (`core/dandy/infrastructure/future/`) ensure background worker threads never hang interpreter exit.
6. **Token estimation & compaction**: `core/dandy/domain/tokens/estimate.py` estimates tokens without external tokenizer deps (`TOKEN_COUNT_CALIBRATION_SCALE = 1.055`, `TOKEN_COUNT_REQUEST_OVERHEAD = 2633`). `Agent.turn` resolves `CONTEXT_SIZE` (default `DEFAULT_CONTEXT_WINDOW = 65536`) and compacts via `summarize_and_compact_history` (`core/dandy/application/agent/compaction.py`) to `0.70` of the window (`COMPACTION_TARGET_RATIO`), preserving the system slot, opening exchange, and recent tail (`COMPACTION_RECENT_TAIL_TOKENS = 16384`), falling back to drop-only `compact_message_history` if summarization fails. Tool results are capped at 20,000 characters (`OUTPUT_CHARACTER_LIMIT`).
7. **`DEBUG` mode**: in `core/tests/dandy_settings.py`, `DEBUG = True` imports `dandy.shared.debug` to print stack traces on warnings.

### Architecture & data flow

- **Mixin/service pattern**: `BaseServiceMixin` lazily caches `_<Service>_instance` and validates `_required_attrs` in `__init_subclass__`; `BaseService` wraps `self.obj` with `recorder_event_id` and abstract `reset()`. `Bot` (`core/dandy/application/bot/bot.py`) composes `FileServiceMixin, LlmServiceMixin, HttpServiceMixin, IntelServiceMixin` (MRO order matters). `Bot.reset()` propagates through `llm`, `http`, `intel`, `file`; **`DecisionService.reset()` is deliberately a no-op** (`core/tests/application/bot/test_reset_chain.py`).
- **Public API (`core/dandy/__init__.py`)**: re-exports `Agent`, `Bot`, `Prompt`, `BaseIntel`, `BaseListIntel`, `BaseSkill`, `BaseTool`, `CancellationToken`, `Decision`, `DefaultIntel`, `HashMixin`, `LlmConfig`, `LlmOptions`, `MessageHistory`, `ProjectContext`, `Recorder`, `MemoryCache`, `SqliteCache`, `cache_to_memory`, `cache_to_sqlite`, `cancellation_scope`, `configure_settings`, `generate_cache_key`, `process_to_future`, `project_context_scope`, `prompt_cache_key`, `recorder_to_html_file`/`recorder_to_json_file`/`recorder_to_markdown_file`, `shutdown_futures`, exceptions `DandyError`/`DandyConfigurationError`/`DandyUsageError`/`DandyExternalError`/`DandyFlowError`, and the pure re-binding `Dandy` namespace class.
- **LLM flow**: `Bot.process` → `LlmService.prompt_to_intel` → `LlmConnector.prompt_to_intel` (`core/dandy/infrastructure/llm/connector/`) → `HttpConnector.request_to_response` (streamed SSE by default via `LLM_STREAM_RESPONSES = True` and `http/streaming.py`, connect/read timeout pair via `http/timeout.py`, exponential backoff via `CancellationToken`/`StopSignal.wait`, retries on 408/409/425/429/5xx/network errors; fails fast on other 4xx, with one self-healing `MessageHistory.canonicalize_tool_calls` retry on malformed stored tool calls). Empty completions retry `EMPTY_COMPLETION_RETRY_COUNT` (2) times; Pydantic validation failures retry `PROMPT_RETRY_COUNT` (default 2) times and roll back retry prompts on failure. `LlmConfig` targets OpenAI-compatible `v1/chat/completions`, supports mid-flight `bot.llm.set_config(...)` / `bot.llm.config = ...` without dropping `MessageHistory`, and tracks best-effort prompt cache usage in `connector.cache_summary`.
- **Prompt-cache prefix stability**: providers cache byte-exact prefixes in the order **tools → system message → messages**. Keep the system prompt deterministic (no timestamps or randomness in system/leading messages); keep `ToolService._offer_dynamic_tools` append-only (never drop a previously offered tool mid-conversation); use `PROMPT_CACHE_KEY` + `prompt_cache_key(project_base_path)` for stable routing. Pinned hermetically by `core/tests/infrastructure/llm/test_connector_prefix_stability.py`.
- **Tool calling & guards**: `BaseTool` (`core/dandy/domain/tool/tool.py`) derives OpenAI function schemas from the typed `handle(self, ...) -> str | BaseIntel` signature (prefer `Annotated[type, 'description']` for per-parameter docs) and provides `self.run_subprocess(...)`. `ToolService.prompt_to_intel` runs the execute-and-loop cycle (`max_tool_iterations=None` for unbounded agent turns), clears `response_format` when `tools` are present (strict `response_format` + non-strict tools 400 on OpenAI), emits `StoryBeat` progress callbacks, polls `DynamicToolSource` registries (`SkillService`, `McpService`), and runs `GuardChain` (`RepeatGuard` + `ContextPressureGuard` from `core/dandy/domain/guard/`).
- **Agent & CodingAgent**: `Agent` (`core/dandy/application/agent/agent.py`) owns a `Bot`, persistent `MessageHistory`, guards, and `save_session`/`load_session` (persisted via `SessionStore` under `<project>/.dandy/agent/sessions/`). `CodingAgent` (`core/dandy/application/coding/coding_agent.py`) extends `Agent` with `CodingBot`, `InitBot`, `SessionNamingBot`, `AGENT_TOOLS` + `BROWSER_TOOLS` + `WEB_TOOLS`, `AGENTS.md` folding/reloading (`agents_md.py`), and environment summary (`environment.py`).
- **Skills (`core/dandy/domain/skill/`, `core/dandy/application/skill/`)**: `BaseSkill` metadata (`name`, `description`) goes into the system prompt; skill instructions load on demand via `activate_skill`. `load_project_skills` loads `SKILL.md` files from `~/.config/dandy/skills/` then `<project>/.dandy/skills/` (project wins; malformed files become issue strings, never raising).
- **MCP client (`core/dandy/domain/mcp/`, `core/dandy/application/mcp/`, `core/dandy/infrastructure/mcp/`)**: `MCP_SERVERS` configures stdio/HTTP/SSE servers. `McpService` exposes name+description in the system prompt and connects servers on demand via `activate_mcp_server` (`McpHub` isolates the optional `mcp` SDK on a private asyncio thread).
- **Intel, Decision, Recorder, Cache, Futures**:
  - `BaseIntel.model_inc_ex_class_copy(include=..., exclude=...)` dynamically filters schemas; `DefaultIntel` falls back to raw text on `json_invalid` plain prose.
  - `Decision.process()` requires string keys in `keys_values` (`DecisionUsageError` otherwise).
  - `Recorder` (`core/dandy/infrastructure/recorder/recorder.py`) supports live observers via `Recorder.add_listener(callback)` / `remove_listener(callback)` (thread-safe, exception-isolated) and flight recording (`arm_flight_recording()` buffers newest 500 events for failure dumps). `Bot.__init_subclass__` wraps `process` via `__getattribute__` — **never override `__getattribute__` in `Bot` subclasses**.
  - `generate_cache_key` detects Dandy services structurally via `recorder_event_id` so `core/dandy/infrastructure/cache/` never imports `core/dandy/application/bot/`.

### Core testing conventions & gotchas

- All core tests are `unittest.TestCase` classes (no pytest-only fixtures/conftest) so both `pytest -n auto` and CI's `python -m unittest discover -v -t core ./core/tests` pass. Keep fakes under `core/tests/<layer>/<module>/intelligence/`.
- Hermetic by default: `core/tests/dandy_settings.py` provides placeholder configs; `@live_llm_test` and `@run_llm_configs()` skip when `AI_API_KEY` is unset or a placeholder (`placeholder`, `test-key`, `changeme`, `your-api-key`). Patch `dandy.infrastructure.http.connector.HttpConnector.request_to_response` for hermetic LLM tests, and patch retry backoff base to `0` so tests never sleep.
- **Strict OpenAI/vLLM endpoints reject multiple or non-leading system messages** — preserve `LlmConnector`'s single leading system message behavior and `BaseDiligence._prepend_system_instruction`.
- **`MessageHistory` is falsy when empty** (`__len__` without `__bool__`) — always check `if message_history is not None:`, never `if message_history:`.
- **`Bot` subclasses**: call `super().__post_init__()` first if defining `__post_init__`; override `process(...)` to accept custom args and call `self.llm.prompt_to_intel(...)`.
- **`tests/application/example_project/book/`** and **`tests/nines/`** are live-LLM / `optional-testing` suites. Never reintroduce the documented "LLM freeze" prompt in `core/tests/application/bot/test_bot.py`.

## Dandy IDE (`ide/dandy_ide/`)

### Product architecture & subsystems

- **Four sliding panels (`Explore → Discover → Spec → Plan`)**:
  - `WorkspaceApp` (`ide/dandy_ide/presentation/workspace_app.py`) renders the 4 sliding panels (`Explore`, `Spec`, `Plan` support `FULL`/`INFO`/`COMPACT`; `Discover` uses `FULL`/`COMPACT`), `24px` top bar (project dropdown with 2-step Reset Workspace, clickable git branch & `↑N ↓M` sync dropdown, LLM connection indicator + dropdown, Settings icon, clickable system-pressure spinner), collapsible/resizable bottom Agent Console (`` ` `` alone, with `Halt`/`Resume`), Command Palette (`Ctrl+P`), focused panel perimeter outline, focused hotkey footer strip, and aligned `24px` side-panel status hint bars (`panel_footer.py`).
  - `IdeService` (`ide/dandy_ide/application/ide_service.py`) is the application facade composing `WorkspaceService`, `ExplorerService` (file tree with git colors, `Changes` diff/hunk/stage/commit mode, `History` mode, quick edit, image preview), `GitWorkflowService` (`GitActionWorker`, AI commit messages, `spec/<slug>` branches), `DiscoverService` (read-only agentic chat, 20-chat auto-archive, AI chat titles, agent-created Specs/Plans, clickable `ide://` links), `PlanningService` (`Auto | Quick | Full` triage, Zero State, Completion Criteria validation & follow-up plans, Plans with Promote/Demote, `Plan.checkpoint_sha`, 5s approval countdown, `Halt`/`Resume`, live steering, Tasks & Deviations), `ConsoleService`, `PaletteService`, `CodeService`, and `KeymapService`.
- **Persistence**:
  - Per-project workspace state lives in a **WAL-mode SQLite database** at `<project>/.dandy/ide/workspace.db` (`ide/dandy_ide/infrastructure/sqlite_state/`, wired in `presentation/composition.py:default_service()`, with automatic one-time import from any legacy `workspace.json`).
  - User-global preferences live at `~/.config/dandy/ide/` (`settings.json`, `theme.json`, `keymap.json`, `recent_projects.json`, `last_project`, optional `icons/` overrides). Shared LLM `.env` lives at `~/.config/dandy/.env`.
  - Shipped defaults live in package-data at `ide/dandy_ide/assets/defaults/` (`settings.schema.json`, `keymap.defaults.json`) resolved via `infrastructure/state_paths.py`.
  - `state_paths.migrate_legacy_ide_state()` non-destructively copies legacy `<project>/.dandy-ide/` and `~/.config/dandy-ide/` files on startup without overwriting existing v3 files.
- **Settings**: schema-driven nested JSON (`assets/defaults/settings.schema.json`, groups `appearance`, `typography`, `performance`, `app_controls`). `domain/settings_schema.py` resolves full path (`appearance.theme`), underscore-joined, or unique leaf match. `WorkspaceSettings` is the single source of truth; `IdeService.select_setting(path)` is the GUI entry point.
- **Keymap & modifier convention**:
  - `domain/keymap/` holds the `COMMANDS` registry (`global` and `field` scopes); `infrastructure/key_input.py:chord_of(event)` is the only pygame-aware bridge; `JsonKeymapRepository` overlays `~/.config/dandy/ide/keymap.json` onto bundled `keymap.defaults.json` (`ide/tests/infrastructure/test_json_keymap.py` asserts they match). Panel-specific key handlers live in `presentation/input_routing/panel_keys.py`.
  - **`Alt` = navigation/view controls** (`Alt+←/→` switch panels or step questions, `Alt+↑/↓` step specs in Plan, `Alt+H` toggle archived, `Alt+Enter` maximize).
  - **`Ctrl` = mutating/changing items & global actions** (`Ctrl+↑/↓` promote/demote, `Ctrl+Shift+A` archive/restore, `Ctrl+P` palette, `Ctrl+F`/`Ctrl+Shift+F`/`Ctrl+L` find/search/goto, `Ctrl+=`/`-`/`0` UI zoom, `Ctrl+A/C/X/V`). Follow this split for any new shortcut unless an OS convention dictates otherwise.
- **UI scale & fonts**: `infrastructure/display_scale.py` detects per-monitor fractional scale (`DANDY_UI_SCALE` → KDE `kscreen-doctor -j` → `GDK_SCALE*`/`QT_SCALE_FACTOR` → `xrdb -query`, clamped 1.0–2.0) and live-refreshes on display/window moves alongside refresh rate. Bundled Iosevka Nerd Font Mono (`ide/dandy_ide/assets/fonts/`) avoids pygame `match_font` selecting Heavy weight. Everything pixel-sized derives from `workspace_renderer/metrics.py`, `Painter.scaled_pixels`, and `load_font(size, scale)`. `layout(size, ide)` is the single geometry source shared by drawing, hit-testing, and `visual_matrix/invariants.py`.
- **Theme & visual consistency**:
  - `domain/theme/palette.py` defines semantic colour roles across all palettes (`ide/tests/domain/test_theme.py` asserts equal role coverage). Always read via `theme.color(role)`, `theme.panel(id)`, `theme.status(value)` — never hardcode palette hexes.
  - Keep vertical rhythm consistent across `COMPACT`/`INFO`/`FULL` (shared `EXPLORE_ROW_HEIGHT`/`EXPLORE_ROW_GAP`, uniform card/row heights so switching panels never shifts lists vertically). Reserve saturated colour for semantic meaning rather than decorative chrome.
- **SVG icons**:
  - Bundled SVGs live in `ide/dandy_ide/assets/icons/{ui,panels,files}/` with `icons.json` (roles, aliases, tokens, stroke tier `"outline"|"solo"`, optional `"normalize": false`). User/project overrides live in `~/.config/dandy/ide/icons/` and `<project>/.dandy/ide/icons/`.
  - House style: `viewBox="0 0 24 24"`, ~2–3px inset, `stroke-width="1.75"`–`"1.95"`, `stroke-linecap="round"`, `stroke-linejoin="round"`, optional subtle fill (`fill-opacity="0.14"`–`"0.22"`), `currentColor` + `var(--<theme_role>, #fallback)`. Render via `Painter.icon(...)` or `workspace_renderer/icons.py` (never raw `pygame.draw.*` icon primitives). `ide/tests/infrastructure/test_svg_icons.py` enforces role validity and non-empty rasterization.
- **GPU presentation, shaders & sound**: `infrastructure/gpu_presenter.py` renders via `moderngl` OpenGL textured quad with automatic CPU fallback (`CpuWindowPresenter`, `crt_effect.py`, `screen_effects.py`, `ambient_effects/`, `rain_effect.py`, `retro_neon.py`, `ui_shaders.py`). `infrastructure/sound.py` synthesizes 44.1 kHz micro-sounds from `FeedbackEvent` (safe under dummy SDL audio).
- **AI execution (`ide/dandy_ide/infrastructure/intelligence/`)**: follows Dandy's `intelligence/` convention (`intel/`, `prompts/`, `tools/`, `bots/`, `agents/` with `IdeCodingAgent`, `IdeDiscoverAgent`, `IdeScoutAgent`, `IdeValidatorAgent`), adapted by `DandyAgentRunner` (scoped `CancellationToken` + `ProjectContext`, safe stop draining, history sanitization, per-turn `reload_agents_md()`), `DandyBotRunner` + `bot_extractors.py`, `bootstrap.py` (`configure_settings` + `load_dandy_env`), and `usage.py` (`Recorder.add_listener()`).
- **DI & ports**: ports are `typing.Protocol` classes in `ide/dandy_ide/domain/repositories.py` (structural typing, no ABC inheritance). Services take ports; presentation defaults to real adapters in `ide/dandy_ide/presentation/composition.py`.

### MCP server gotchas (`mcp` 2.3.x, not v1)

Follow `ide/dandy_ide/presentation/mcp_server.py`, not training-data FastMCP v1 patterns:

- Server class: `from mcp.server.mcpserver import MCPServer`; images: `from mcp.server.mcpserver.utilities.types import Image` (`path=` or `data=`).
- In-process tests: `from mcp import Client`; `async with Client(build_server(...)) as client:` (no subprocess pipes).
- Result fields are **snake_case**: `result.is_error`, `result.structured_content`. Because `structured_content` may be `None` over real stdio, fall back to `json.loads(result.content[0].text)`.
- Mixed image + text returns: return a `list` (e.g. `[Image(path=...), 'text']`) **and** set `structured_output=False`.
- **stdout purity on stdio**: `PYGAME_HIDE_SUPPORT_PROMPT=1` is set at the top of `mcp_server.py` before any pygame import so pygame's banner never corrupts JSON-RPC. Never print to stdout in MCP server paths.
- Launch via `dandy-ide mcp` (`just mcp`); file/git/screenshot paths are confined to the resolved project root via `resolve()` + `is_relative_to(root)`.

### Headless pygame & IDE testing conventions

- `ide/tests/conftest.py` sets `SDL_VIDEODRIVER=dummy` and `SDL_AUDIODRIVER=dummy` before pygame loads and configures the `anyio_backend` fixture (`asyncio` only).
- **IDE tests are not a package** (no `__init__.py` under `ide/tests/`) — never import from another test module; define fakes locally and keep test filenames unique.
- GUI tests (`ide/tests/presentation/test_workspace_app.py`) construct `WorkspaceApp(fps=0, service=...)`, post `pygame.event.Event(...)` + `app.run_frame(dt)` (never `WorkspaceApp.run()`), and call `pygame.quit()` in teardown.
- **Never cache `pygame.font.Font` across `pygame.quit()`** (`upstream-bug`): dropped font finalizers after `TTF_Quit` corrupt SDL_ttf by the 3rd init/quit cycle. Load fonts per renderer and cache glyph surfaces (`Painter.glyphs`).
- Visual matrix tests (`ide/tests/infrastructure/test_visual_matrix.py`) parametrize over every `VisualScenario` in `ide/dandy_ide/infrastructure/visual_matrix/scenarios.py` and verify `check_layout_invariants` + non-blank PNG output.
- Git tests create real temporary repos in `tmp_path` (`git init -q -b main`) rather than mocking subprocess. Async MCP tests set `pytestmark = pytest.mark.anyio`.

## Unified design & hygiene rules

Binding for all production code in **both** `core/dandy/` and `ide/dandy_ide/` (full agreed rules in `HYGIENE.md`). Review tiers: **Minor** (local, no ripple), **Major** (ripples into callers/tests), **Critical** (touches public API, enforced contracts, or wire-visible tool/Intel/MCP schemas).

- **Ruff & formatting (`ruff.toml`)**: single quotes, 4-space indent, 100-char line length, `target-version = "py311"`, `select = ["ALL"]` with documented ignores and narrow `per-file-ignores`. `just lint` enforces `ruff check` and `ruff format --check` on **both** `core/` and `ide/dandy_ide/`.
- **Imports**: stdlib → third-party → package imports, absolute paths only. Inside `core/dandy/` and `core/tests/`, **never** import from the `dandy` package root (`from dandy import X`) — it causes circular imports because `core/dandy/__init__.py` eagerly imports every layer; import the defining module's full path instead (except `core/dandy/shared/settings/settings.py`'s lazy `default_settings` import). External consumers (including `ide/`) may import the public API from `dandy`.
- **Module size & sub-modules**: size itself is never a violation — **mixed concerns are, at any line count**. Review every module against one question: *"does this file have exactly one reason to change?"* When it fails, split into sibling modules or promote into a package with one module per concern (no junk-drawer names like `utils.py`/`helpers.py`/`common.py`/`misc.py`; tie-breaker: **when in doubt, split it out**). A single cohesive class stays in one file regardless of length (`MessageHistory`, `IdeService`, `PlanningService`, `WorkspaceApp`, `Painter`). Test files are exempt. Inside a package, members import peers by full module path (never through their own `__init__.py`), and layer roots in `ide/dandy_ide/` stay empty namespaces.
- **Naming**: PascalCase classes, snake_case functions/modules, UPPER_SNAKE constants (`ruff N` enforced). **Verbose names are binding for everything that outlives one line** (attributes, parameters, module constants, multi-line loop variables: `error_message`, not `msg`). There is no idiom whitelist (`fd`, `lo`/`hi`/`mid`, `idx`, `obj` get full names); Python-mandated `args`/`kwargs`, wire-mandated fields (`LlmOptions.n`, MCP tool params), pydantic keywords (`model_validate(obj=...)`), and PEP 484 TypeVars (`T`, `R`, `_P`) stay.
- **Comments (evidence gate)**: comments are banned for narration, section headers, restating names, or commented-out code — with three rules:
  1. Settings/constants-registry files are exempt (documenting knobs is their product: e.g. `default_settings.py`, `domain/settings/defaults.py`, `domain/keymap/`, `domain/theme/palette.py`, `domain/highlight/`).
  2. Every surviving `#` comment must cite its **evidence class** — `measured`, `verified-live`, `provider-documented`, `upstream-bug`, `Dynamic seam:`, or `Declared ... boundary` — and length is whatever the constraint requires. Any comment failing the evidence gate is narration and gets deleted.
  3. Tests inherit the same rule: constraint comments only; test names carry the steps.
  Ruff (`# noqa: RULE`) and type-checker directives (`# type: ignore`, `# ty:ignore`) are exempt. Keep docstrings where they carry meaning (e.g. `mkdocstrings` public API docs, `BaseSkill` tool method descriptions).
- **Type hints & `Any` gate**: annotate every function/method signature and non-obvious instance attribute using modern `X | Y` union syntax (`ruff ANN` is enforced). `Any` is permitted **only at genuine dynamic seams** (parsed JSON, cache-hashable values, provider/MCP payloads, heterogeneous widget maps), and every use carries a one-line `# Dynamic seam: ...` comment. Test files are ANN-exempt. `ty` remains advisory warn-only, never a CI gate.
- **Exception hierarchy**: unified four-way base tree in `core/dandy/shared/exceptions.py` (re-exported by `ide/dandy_ide/domain/exceptions.py`): `DandyError` → `DandyConfigurationError` / `DandyUsageError` / `DandyExternalError` / `DandyFlowError`. Subsystems extend these in `<subsystem>/exceptions.py`, and **every concrete exception carries its branch suffix** (`Usage`/`External`/`Configuration`/`Flow`). `DandyFlowError` stays a distinct non-fault branch for stop-control. Broad `except Exception` is legal **only at declared boundaries** (tool-error decorators, worker/polling thread boundaries, MCP/crash paths, explicitly best-effort fallback/teardown paths, and transaction rollback-and-rethrow) — each with an evidence-class comment. Internals catch the narrowest named exception and **never bare `DandyError`**.

## Documentation & workflow

- **Docs site (`docs/`, `mkdocs.yml`)**: DDD-first MkDocs Material + `mkdocstrings` (Sphinx docstring style). `just docs-tests` (`mkdocs build --strict`) is a CI gate — whenever adding or renaming public `core/` symbols, update the relevant `docs/user_guide/`, `docs/reference/*.md` member list, and `docs/changelog/v3.md`.
- **Git**: never commit changes unless explicitly instructed by the user.
