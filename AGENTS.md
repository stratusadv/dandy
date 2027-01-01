# AGENTS.md

Operational guidance for working in the **Dandy** monorepo (v3.0.0): **Dandy** AI framework (`core/dandy/`) and **Dandy IDE** desktop app & MCP server (`ide/dandy_ide/`).

> Single agent-rules entry point for both `core/` and `ide/`. Structural and code-quality standards live in **`HYGIENE.md`** — read it before creating, splitting, renaming, or refactoring modules.

## Code hygiene (`HYGIENE.md` — binding)

`HYGIENE.md` is the canonical rulebook for all production code in `core/dandy/` and `ide/dandy_ide/`. Non-negotiables:

- **Ratchet rule**: New code complies from day one. When modifying a legacy hotspot (oversized file, branch-heavy function, drifted filename, or split feature family), extract/relocate/rename the slice you touch or scope a dedicated cleanup pass — never make it worse.
- **Single home per capability family**: Group related modules (effects/shaders, git adapters, workers, config stores, display) into one package. Under the **rule of 3**, promote to a subpackage and move all existing siblings in the same change — no half-migrations leaving older siblings at a layer root. When sibling files share a filename prefix and related functionality (`<topic>_a.py`, `<topic>_b.py`), turn them into a `<topic>/` folder package (`<topic>/a.py`, `<topic>/b.py`) and drop the redundant prefix.
- **Cohesion, size & branching**: One reason to change per module; **no god-class exemption** for facades/apps/renderers (`IdeService`, `WorkspaceApp`, `PlanningService`, `Painter`). Tripwires: **> ~500 lines** = concern audit, **> ~800 lines** = split (including large scenario/data registries), **functions > ~80–100 lines or > ~12–15 branches** = decompose using helpers or dispatch tables over `if`/`elif` ladders. Never add new package-wide complexity ignores in `ruff.toml`.
- **Naming**: Filenames must match current responsibility — rename drifted files (and align single-class modules with their primary class) in the same change; no catch-all names (`utils.py`, `helpers.py`, `common.py`, `misc.py`). Verbose identifiers are binding for everything outliving one line (no idiom whitelist; `args`/`kwargs`, wire-mandated fields, pydantic keywords, and PEP 484 TypeVars exempt).
- **Comments, types & exceptions**: Ban narration/section-header comments; surviving `#` comments must cite an evidence class (`measured`, `verified-live`, `provider-documented`, `upstream-bug`, `Dynamic seam:`, `Declared ... boundary`; settings/constants registries exempt). Annotate all signatures and non-obvious attributes (`Any` only at documented `# Dynamic seam:` boundaries; `ty` stays advisory). Extend the four-way `DandyError` tree with branch suffixes (`Configuration`/`Usage`/`External`/`Flow`); broad `except Exception` is legal only at declared boundaries.
- **Review tiers**: **Minor** (local, no ripple), **Major** (ripples into callers/imports/tests), **Critical** (public `core/dandy` API, `import-linter` contracts, or wire/persisted schemas).

## Repo orientation

- **Workspace (`uv`, 2 packages, Python >= 3.11; `.python-version` = 3.13)**:
  - `core/` (`dandy` | `import dandy`): pure AI framework + `CodingAgent`. Keep runtime deps minimal (`pydantic`, `requests`, `typing-extensions`, `python-dotenv`, optional `mcp`). **Never depend on `ide/`, `pygame-ce`, `moderngl`, or IDE fonts.**
  - `ide/` (`dandy-ide` | `import dandy_ide`): desktop GUI (`pygame-ce`, `moderngl`) + local headless MCP server (`dandy-ide [project]`, `dandy-ide mcp`).
- **Unified paths (`core/dandy/shared/paths.py::DandyPaths`)**:
  - Project-local: `<project>/.dandy/` (`.env`, `dandy.json`, `skills/`, `agent/sessions/`, `attachments/`, `browser/`, `logs/`, `ide/workspace.db`, optional `ide/icons/`).
  - User-global: `~/.config/dandy/` (or `%APPDATA%/dandy/`) — shared `.env`, `dandy.json`, `skills/`, `ide/` (`settings.json`, `theme.json`, `keymap.json`, `icons/`, `recent_projects.json`, `last_project`).
  - Cache: `~/.cache/dandy/` (`cache/`, logs, lock, snapshots).
  - Env precedence (high → low): `os.environ` → `<project>/.dandy/.env` → `<project>/{dandy,development,dev,}.env` → `~/.config/dandy/.env` → `<project>/.dandy/dandy.json` → `~/.config/dandy/dandy.json`.

## Commands & mandatory gates

```bash
just setup           # uv sync --all-packages --all-extras (re-run after editing either pyproject.toml)
just test-all        # test-core + smoke + test-ide
just test-core       # cd core && AI_API_KEY=placeholder uv run pytest -n auto
just test-ide        # cd ide && uv run pytest (-n auto locally)
just smoke           # headless pygame-ce IDE smoke test (SDL_VIDEODRIVER=dummy)
just test-coverage   # core pytest with >=90% coverage gate
just lint            # ruff check + format --check, core & ide lint-imports, IDE purity check
just lint-imports    # import-linter DDD contracts (4 core + 4 ide)
uv run ty            # advisory type check (warn-only, not a CI gate)
uvx codespell .      # spelling check (CI enforced)
just visual          # render VisualScenario PNGs + layout invariants (--only <name>...)
just icons           # render SVG icons sheet to ide/screenshots/icons_sheet.png (--only <name>...)
just docs-tests      # mkdocs build --strict (CI gate)
just build           # build both packages to dist/ (verify with `uv run twine check dist/*`)
```

- **After any IDE change**: run `just smoke` alongside `just test-ide`.
- **After any IDE UI/layout/theme/panel/overlay change**: add or update a `VisualScenario` in `ide/dandy_ide/infrastructure/visual_matrix/scenarios.py` (covering real states, Light/Dark, and compact/HiDPI when geometry changes), run `just visual` (or `--only <scenario>`), and **visually inspect the generated PNG(s)** in `ide/screenshots/matrix/`.
- **After any SVG icon change**: run `just icons`, visually inspect `ide/screenshots/icons_sheet.png` (16px & 24px, Dark & Light), then verify in context via `just visual`.
- **After adding/renaming public `core/` symbols**: update `docs/user_guide/`, `docs/reference/*.md`, and `docs/changelog/v3.md`, and run `just docs-tests`.
- **Git**: never commit unless explicitly instructed by the user.

## DDD layering & imports

Strict inward-pointing DDD layers enforced by `import-linter` (`just lint-imports` and CI):

- **`core/dandy/`**: `shared` (kernel, settings, paths, exceptions, cancellation/context) ← `domain` (intel, tool, skill, mcp, guard, prompt, tokens, message, request, decision) ← `application` (bot, llm, decision, tool, skill, mcp, diligence, agent, coding) ← `infrastructure` (llm, http, file, cache, recorder, mcp, future). `core/dandy/__init__.py` is a thin composition root only.
- **`ide/dandy_ide/`**: `shared` (settings bridge) ← `domain` (**pure Python, no `pygame`**, models + `typing.Protocol` ports in `repositories.py`) ← `application` (**pure Python, no `pygame`**, services & `IdeService` facade) ← `infrastructure` (adapters, SQLite WAL state, workers, effects, renderer, `intelligence/`, `visual_matrix/`) ← `presentation` (launcher, `WorkspaceApp`, DI `composition.py`, `input_routing/`, `mcp_server.py`, `smoke.py`).
- **Cross-layer rules**: `ide/` depends on `core/`; `core/` never depends on `ide/`. Any genuine new cross-layer edge needs an explicit `source.module -> imported.module` entry in `ignore_imports` (`core/pyproject.toml` or `ide/pyproject.toml`) with justification — otherwise move inward or depend via a port.
- **Import rules**: absolute paths only; stdlib → third-party → package. Inside `core/dandy/` and `core/tests/`, **never** import from the `dandy` root (`from dandy import X` causes circular imports); import the defining module directly. Inside any package, import peers by full module path (never via own `__init__.py`). Layer roots in `ide/dandy_ide/` stay empty namespaces.

## Core framework (`core/dandy/`) rules & gotchas

- **Settings**: `DANDY_SETTINGS_MODULE` → programmatic `configure_settings(...)` (used by IDE) → JSON fallback (`<project>/.dandy/dandy.json`, then `~/.config/dandy/dandy.json`). `LLM_CONFIGS['DEFAULT']` is required; other configs inherit missing host/port/key/context/cache-key fields from `DEFAULT`.
- **Concurrency & scoping**: Use `CancellationToken`/`cancellation_scope`, `ProjectContext`/`project_context_scope`, and `DaemonThreadPool` (`shutdown_futures`) so multi-project runs stay isolated and worker threads never hang exit.
- **Prompt-cache stability**: Providers cache byte-exact prefixes in order **tools → system → messages**. Keep system prompts deterministic (no timestamps/randomness) and `ToolService._offer_dynamic_tools` append-only (never drop offered tools mid-conversation).
- **Provider compatibility**: OpenAI/vLLM endpoints reject multiple or non-leading system messages (preserve single leading system message) and reject strict `response_format` alongside non-strict `tools` (`ToolService` clears `response_format` when tools are present).
- **Sharp gotchas**:
  - `MessageHistory` is falsy when empty (`__len__` without `__bool__`) — always check `if message_history is not None:`.
  - Never override `__getattribute__` in `Bot` subclasses (`Bot.__init_subclass__` wraps `process`); call `super().__post_init__()` first if defining `__post_init__`.
  - `DecisionService.reset()` is intentionally a no-op; `Decision.process()` requires string keys.
  - `generate_cache_key` detects services structurally via `recorder_event_id` so `infrastructure/cache/` never imports `application/bot/`.
- **Core testing**: All tests must be `unittest.TestCase` classes (no pytest-only fixtures — CI runs both `unittest discover` and `pytest -n auto`). Keep fakes under `core/tests/<layer>/<module>/intelligence/`. Keep tests hermetic (`@live_llm_test` skips on placeholder keys): patch `dandy.infrastructure.http.connector.HttpConnector.request_to_response` and patch retry backoff base to `0`. Never reintroduce the documented "LLM freeze" prompt in `core/tests/application/bot/test_bot.py`.

## Dandy IDE (`ide/dandy_ide/`) rules & gotchas

- **DI & persistence**: Ports are `typing.Protocol` classes in `domain/repositories.py`; real adapters wire in `presentation/composition.py`. Per-project state uses WAL SQLite at `<project>/.dandy/ide/workspace.db`; user prefs live in `~/.config/dandy/ide/`; shipped defaults/fonts/icons live in `ide/dandy_ide/assets/`.
- **Keymap convention**: **`Alt`** = navigation/view controls; **`Ctrl`** = mutating/global actions (unless OS convention dictates otherwise). `infrastructure/key_input.py:chord_of` is the sole pygame key bridge; keep `keymap.defaults.json` aligned with `domain/keymap/`.
- **Theme, scale & icons**:
  - Always read colors via `theme.color(role)`, `theme.panel(id)`, `theme.status(value)` — never hardcode hexes; keep equal role coverage across all palettes.
  - Derive pixel sizes from `workspace_renderer/metrics.py`, `Painter.scaled_pixels`, `load_font(size, scale)`, and shared `layout(size, ide)` (single geometry source for drawing, hit-testing, and `visual_matrix/invariants.py`). Keep vertical rhythm consistent across `COMPACT`/`INFO`/`FULL`.
  - SVG icons (`assets/icons/{ui,panels,files}/` + `icons.json`): `viewBox="0 0 24 24"`, ~2–3px inset, `stroke-width` 1.75–1.95, round caps/joins, `currentColor` + `var(--<theme_role>, #fallback)`. Render via `Painter.icon(...)` — never raw `pygame.draw.*` icon primitives.
- **MCP server (`mcp` 2.3.x, not v1)**:
  - Use `from mcp.server.mcpserver import MCPServer` and `from mcp.server.mcpserver.utilities.types import Image`; test in-process via `async with Client(build_server(...)) as client:`.
  - Result attributes are snake_case (`result.is_error`, `result.structured_content`; fall back to `json.loads(result.content[0].text)`). Mixed image+text returns must return a `list` with `structured_output=False`.
  - **stdout purity**: `PYGAME_HIDE_SUPPORT_PROMPT=1` must stay before any pygame import in `mcp_server.py`; never print to stdout on MCP paths. Confine file/git/screenshot paths to resolved project root (`resolve()` + `is_relative_to(root)`).
- **IDE testing**:
  - `ide/tests/` is **not a package** (no `__init__.py`) — never import across test modules; define fakes locally and keep filenames unique.
  - GUI tests construct `WorkspaceApp(fps=0, service=...)`, post `pygame.event.Event(...)` + `app.run_frame(dt)` (never `WorkspaceApp.run()`), and call `pygame.quit()` in teardown.
  - **Never cache `pygame.font.Font` across `pygame.quit()`** (`upstream-bug`: corrupts SDL_ttf by the 3rd init/quit cycle); cache glyph surfaces (`Painter.glyphs`) instead.
  - Git tests use real temp repos in `tmp_path` (`git init -q -b main`); async MCP tests set `pytestmark = pytest.mark.anyio`.
