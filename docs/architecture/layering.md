# Layering and Dependency Rules

The physical architecture: four top-level packages under `core/dandy/`, a shared kernel
plus three layers, with the dependency rules enforced by import-linter contracts in CI
(and four additional contracts for the companion `ide/dandy_ide/` package).

## The layout

```text
dandy/
├── shared/            # shared kernel
├── domain/            # domain layer (pure)
├── application/       # application layer (use cases)
├── infrastructure/    # infrastructure layer (adapters)
└── __init__.py        # composition root (the public API)
```

## The dependency graph

The same layout as a graph: solid arrows are the standing rules in the table below, the
dotted arrow is the frozen set of [documented seams](#documented-seams).

```mermaid
flowchart TB
    You["Your code / Dandy IDE (imports dandy)"]
    LLM["OpenAI-compatible LLM endpoint"]
    FS["Filesystem"]
    DB["SQLite cache database"]

    subgraph Dandy["the dandy package"]
        Root["__init__.py — composition root (the public API)"]
        Application["application/ — Bot, LLM / tool / decision / skill / MCP services, Agent, CodingAgent"]
        Domain["domain/ — Intel, Prompt, Message, BaseTool, BaseSkill, Guard"]
        Infra["infrastructure/ — LlmConnector, HTTP, file, cache, recorder, futures, McpHub"]
        Kernel["shared/ — shared kernel (service / connector ABCs, settings, paths, cancellation, context)"]

        Root --> Application
        Root --> Domain
        Root --> Infra
        Root --> Kernel

        Application --> Domain
        Application --> Kernel
        Application -. "documented seams" .-> Infra
        Infra --> Domain
        Infra --> Kernel
        Domain --> Kernel
    end

    You --> Root
    Infra --> LLM
    Infra --> FS
    Infra --> DB
```

The kernel's `files/` package primitives are also used by the domain's prompt builder when a
prompt embeds file or directory contents; everything else that touches a network, disk,
or thread lives in `infrastructure/`.

### `dandy/shared/` — shared kernel

The bottom of the graph. Imports **nothing** from any layer.

- `service/` — `BaseService` / `BaseServiceMixin` / `BaseConnector` ABCs (the service
  pattern, below).
- `settings/` — `DandySettings` singleton, the `dandy.json` fallback loader,
  `get_agent_llm_config` / `has_agent_llm_config`.
- `files/` (package), `media.py` — filesystem primitives; base64 media detection.
- `subprocess.py` — the `run_subprocess` command-execution primitive that
  `BaseTool.run_subprocess` delegates to (lives here, not in the domain, so the
  domain layer itself stays I/O-free).
- `hashing.py` — `HashMixin`, the two-level state hashing (`shallow_hash` /
  `deep_hash`) that framework state classes and the cache-key system use.
- `exceptions.py` — the `DandyError` hierarchy; `utils.py`, `singleton.py`, `typing/`,
  `debug.py`, `constants.py`.

### `dandy/domain/` — domain

Pure value objects and policy. Imports only `shared`. No adapters, no endpoints, no
threads.

- `intel/` — `BaseIntel`, `BaseListIntel`, `IntelFactory`, `IntelService`.
- `tool/` — `BaseTool`, the tool-descriptor machinery, and the tool-call value objects.
- `guard/` — the guard framework (`Guard`, `GuardChain`, events and verdicts,
  `default_guards`), the loop's shipped guards (`RepeatGuard`,
  `ContextPressureGuard`), which break degenerate repeat loops and keep the
  conversation inside the context window, and the turn-level hooks
  (`on_turn_start` / `on_turn_end`) the agent fans out at the turn boundaries.
- `prompt/` — `Prompt` + snippets (LLM-agnostic).
- `tokens/` — dependency-free token estimation.
- `message/` — `Message` / `MessageHistory`, plus the compaction policy
  (`compact_message_history` / `drop_incomplete_tool_round`) in `compaction.py`.
- `request/` — `LlmRequestBody` + `LlmOptions`, LLM exceptions, and the pure-string
  prompt templates.
- `decision/` — the decision's intel and exceptions.

### `dandy/application/` — application

Use cases: orchestration of domain objects against the outside world.

- `bot/` — `Bot`.
- `llm/` — `LlmService` + `LlmServiceMixin`.
- `tool/` — `ToolService` (the tool-calling loop).
- `decision/` — `Decision` + `DecisionService`.
- `diligence/` — diligence handlers.
- `agent/` — the base `Agent` (turns, runs, session save/load), the universal agent
  toolset (`intelligence/tools/`), `SessionStore` (named conversation files under
  `.dandy/agent/sessions/`), `DandySession`, and turn attachments.
- `coding/` — `CodingAgent` (child of `Agent`), `AGENTS.md` folding, environment
  snapshots, and `CodingBot` / `InitBot` / `SessionNamingBot`.

### `dandy/infrastructure/` — infrastructure

Adapters: everything that touches a network, disk, or thread.

- `llm/` — `LlmConnector`, `LlmConfig`.
- `http/` — `HttpConnector` (retries, SSE streaming).
- `file/` — `FileService` + `FileServiceMixin`.
- `cache/` — `MemoryCache`, `SqliteCache`, decorators, key hashing.
- `recorder/` — `Recorder`, renderers, flight buffer, `*_events.py` builders.
- `mcp/` — `McpHub` event-loop thread over the optional `mcp` SDK.
- `future/` — `DaemonThreadPool`, `AsyncFuture`.

## The rules

| Layer | May import | May NOT import |
|---|---|---|
| `domain` | `shared` | application, infrastructure |
| `shared` | — | everything |
| `application` | `domain`, `shared` | infrastructure* |
| `infrastructure` | `domain`, `shared` | application* |

\* except the documented seams below.

The root `dandy/__init__.py` is the **composition root**: the single module permitted to
touch every layer. It is a thin re-export of the public API — that is its only job.

## Documented seams

The [service pattern](service_pattern.md) composes adapters into use cases at attribute
access, which means `application` must name some `infrastructure` classes. Rather than
banning composition outright, the contracts **freeze the exact set of composition
points**: each permitted cross-layer import is an individual, exact
`source.module -> imported.module` edge in the contract's `ignore_imports`. The full set
today:

- **application → infrastructure (23 edges):** `Bot` composing the file/http mixins,
  futures, and the recorder wrapper; `LlmService`, `Decision`, `ToolService` reaching
  `LlmConnector`, `LlmConfig`, futures, and the recorder `*_events` builders;
  `McpService` wiring to `McpHub`; five diligence modules annotating `LlmConnector`
  (type-checking only).
- **infrastructure → application (3 edges):** type-checking-only annotations where event
  builders and the connector reference the objects they record or diligence
  (`bot_events` → `Bot`, `decision_events` → `Decision`, `LlmConnector` →
  `DiligenceHandler`).

!!! warning

    A new cross-layer import fails `just lint-imports` — and CI — until either the design
    is fixed (move the symbol to a shared layer, or depend through an existing port) or
    its exact edge is added to the right contract with a reason. The contracts are
    transitive: ignoring an entry edge and ignoring a seam edge are different decisions,
    and each is listed deliberately.

## Where do I put new code?

| You are adding... | It goes in... |
|---|---|
| A value object, schema, or prompt text | `domain/` |
| A use case, orchestrator, or bot behavior | `application/` |
| Anything touching HTTP, disk, a DB, or threads | `infrastructure/` |
| A utility that three or more layers need | `shared/` — the last resort, not the first |
| Desktop IDE UI or MCP server entry points | `ide/dandy_ide/` (own 4-contract DDD hierarchy) |

If that table does not answer where something goes, the design is not ready. That is the
point of the exercise.

## Verifying

```bash
just lint-imports
```

Eight contracts across the workspace (four in `core/pyproject.toml`, four in
`ide/pyproject.toml`), all expected to report KEPT. CI runs the same check.
