# Keep the rendered request prefix stable so providers can reuse the KV cache

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-05-20-21

## Goal (as confirmed by the user)

Make the way Dandy sends messages to an LLM API *consistently shaped* so provider-side
prompt/KV caching keeps hitting — audited, documented as an invariant, and with the
concrete instability sources fixed. Scope: **OpenAI-compatible chat completions only**
(`prompt_cache_key`, append-only history, stable tool array). Cache effectiveness stays an
internal concern — **no usage/`cached_tokens` observability**, hermetic structural tests are
the proof.

## End State

A new hermetic test module (`tests/infrastructure/llm/test_connector_prefix_stability.py`)
passes, pinning that consecutive rounds of one conversation send a byte-identical `tools`
array and a message list that is an exact extension of the previous one; the skill/MCP
tool array can only ever grow (never shrink) mid-conversation; `PROMPT_CACHE_KEY` in an
`LLM_CONFIGS` entry reaches the wire body; and `docs/user_guide/prompt_caching.md` states
the invariant and the sanctioned exceptions.

## Observable Concern

The append-only tool-array fix deliberately keeps serving a tool a registry has stopped
offering (`activate_skill` once every skill is loaded) because removing it would change the
rendered prefix, and if that kept-alive tool turns out to be more confusing or costly to
the model than the cache it protects, the change is a bad trade.

## Current State

Verified facts (read/ran, not remembered):

- **How the prefix is built.** One `LlmRequestBody` (`dandy/domain/request/request.py`) is
  reused per connector and mutated per round; `sync_request_body_with_config` copies
  `model` + options, `apply_request_options` (`dandy/infrastructure/llm/connector/request.py`)
  sets `tools`/`tool_choice`/`response_format` and appends the prompt/media. Wire bytes come
  from `LlmRequestBody.model_dump()` → `HttpRequestIntel.json_data`.
- **Rendered order is tools → system → messages.** OpenAI documents cache-affecting
  settings (`model`, `tools`, `parallel_tool_calls`, `text.format`, `reasoning.effort`,
  verbosity) and says "changes to tools were added, removed, or reordered" is a full
  `tools_changed` cache miss; vLLM hashes KV blocks over the *rendered prompt* (block-hash
  of parent hash + tokens), so any change before a point invalidates everything after it.
  A change in the tool array therefore re-prices the entire conversation, not just the tail.
- **The tool array can shrink — a real bug.** `SkillService.active_tools()`
  (`dandy/application/skill/service.py`) includes `activate_skill` only while
  `_has_unloaded_skills()` is true, so once the last skill is loaded the entry disappears.
  Probe (this repo, real code): round 1 `['activate_skill']` → after both skills load `[]`.
  `ToolService.prompt_to_intel` (`dandy/application/tool/service.py:100-108`) rebuilds
  `round_tools` from `user_tools` + the fresh source list, so the removal reaches the wire.
  AGENTS.md already claims "monotonic growth — provider-safe": the intent is documented,
  the implementation does not enforce it.
- **What is already stable** (measured, byte-equal across two fresh processes): the 21-tool
  CLI array (~4.8k est. tokens), a message history's wire dump, and the CodingBot system
  prompt (~35k est. tokens / 137 603 chars in this repo — the single biggest reason to
  care about caching here). `dandy/domain/prompt/` has randomising snippets
  (`random_choice`, `unordered_random_list`, `array_random_order`) but nothing in the CLI
  prompt path uses them; `uuid` appears exactly once (`generate_tool_call_id`, only when a
  provider sent no id, and it is stored once and replayed).
- **No per-request volatile values**: no timestamps or request ids in the system prompt or
  early messages; `environment_section()` is captured once at `CodingBot` construction and
  only recomputed by `reload_agents_md` (the `/init` pass) — a sanctioned, rare rewrite of
  `history.messages[0]` (`dandy/application/agent/cli/cli_agent.py:145-159`).
- **Diligence already merges into the leading system message** idempotently
  (`BaseDiligence._prepend_system_instruction`) — no second system message, no churn.
- **Retry scaffolding is append-then-rollback** (`connector/retry.py::mark_retry_history` /
  `roll_back_retry_history`) — failed attempts do not linger in the prefix.
- **No cache headers exist** — `HttpRequestIntel.generate_headers()` only ever derives the
  Authorization header, so there is nothing varying there to fix.
- **`prompt_cache_key` is nowhere in `dandy/`** (grep: zero hits). `LlmOptions` is
  `extra='allow'`, so an option placed in a config's `OPTIONS` already rides through
  `generate_request_body`/`sync_request_body_with_config`, but a *first-class* config key
  is cleaner and is what the docs will recommend; vLLM's `ChatCompletionRequest` is
  `extra='allow'` (unknown fields tolerated), and `prompt_cache_key`/`prompt_cache_retention`
  are Chat Completions parameters on OpenAI.
- **Compaction is a sanctioned prefix reset**: `summarize_and_compact_history` replaces the
  middle of the conversation, so everything from the first rewritten message on is
  re-priced. It keeps the system slot + opening exchange + newest tail
  (`dandy/domain/message/compaction.py`), so the *cheapest* part survives. This is a
  documented cost, not a bug.
- Conventions this change follows: pytest+`unittest.TestCase`, no fixtures/conftest, fakes
  under `tests/<layer>/<module>/intelligence/`, patch at the
  `dandy.infrastructure.http.connector.HttpConnector.request_to_response` boundary,
  per-round request bodies snapshotted with `deepcopy` (the connector mutates one shared
  body), no narrating comments, `just lint-imports` gates layer edges.

## Plan

1. **Pin the invariants with failing tests first**
   - New `tests/infrastructure/llm/test_connector_prefix_stability.py`: (a) two rounds of a
     tool loop send a byte-identical `tools` array and the round-2 `messages` list starts
     with every round-1 message verbatim; (b) a mid-loop skill activation only *appends* to
     the array (this assertion fails today); (c) the system message bytes are identical
     across rounds and across two fresh bot instances; (d) a stored tool call replays
     byte-identically. Reuse `tool_call_response` / `content_response` /
     `make_fake_request_to_response` from `tests/application/skill/test_tool_loop.py`
     (promote the shared helpers only if importing them is awkward).
   - Done when the new module runs and the shrink assertion fails for the known reason.
2. **Make the loop's tool array append-only**
   - `ToolService.prompt_to_intel`: keep an `offered_dynamic_tools` list in first-seen
     order; when a source's version moves, merge the fresh `active_tools()` into it by
     appending names never seen before, and wire `round_tools` from
     `user_tools + offered_dynamic_tools`. Growth stays append-only for every
     `DynamicToolSource` (skills, MCP, future ones) at the one place that builds the array.
   - Update `tests/application/skill/test_tool_loop.py` where it asserts `activate_skill`
     disappears from the second round (that pinned the old, cache-hostile behavior); the
     registry-level tests stay as-is (the registry still reports what it *wants* to expose).
   - Done when step 1's module passes and the skill/MCP/tool suites pass.
3. **First-class `PROMPT_CACHE_KEY`**
   - `LlmRequestBody.prompt_cache_key: str | None = None` (explicit field, omitted from the
     dump while unset); `LlmConfig` reads the `PROMPT_CACHE_KEY` settings value (inheritance
     from `DEFAULT` like `CONTEXT_SIZE`), `generate_request_body` sets it after options so
     the config key wins over an `OPTIONS` entry, `sync_request_body_with_config` copies it
     onto the body each request, `hash_state` includes it, and `set_config` accepts it as an
     identity override. Default stays `None` (nothing sent) so no endpoint receives a field
     it may reject.
   - Done when `tests/infrastructure/llm/config/test_config.py` proves absent-by-default,
     present-when-configured, and stable-across-`reset()`.
4. **A deterministic key the user can opt into**
   - `prompt_cache_key(project_base_path, config_name)` helper next to the CLI's other
     project-derived helpers, returning `dandy-cli-<sha256(path)[:16]>` (stable across
     processes, resumes, and restarts; never secret, never per-request), documented as the
     recommended `PROMPT_CACHE_KEY` value rather than applied silently.
   - Done when a test shows the value is identical for the same project in two instances
     and differs for a different project.
5. **Document the invariant**
   - `docs/user_guide/prompt_caching.md` (+ `mkdocs.yml` nav): the rendered order
     (tools → system → messages), the append-only rules, the sanctioned exceptions
     (compaction, `/init` system rewrite, an intentional `set_config` swap), why a tool-array
     change costs the whole conversation, and `prompt_cache_key`/`prompt_cache_retention`
     guidance for OpenAI-compatible endpoints. Cross-link from `options_and_context.md`.
   - AGENTS.md: correct the tool-loop bullet to state append-only offering, and record the
     prefix-stability rules where the connector/tool-loop behavior lives.
   - Done when `just docs-tests` (strict mkdocs build) passes.
6. **Close the loop**
   - Run the completion test and quote its real output.
   - Done when the checks below are green on their actual output.

## Completion Test

```bash
cd /home/nathanj/PycharmProjects/dandy
.venv/bin/python -m pytest tests/infrastructure/llm/test_connector_prefix_stability.py -q
.venv/bin/python -m pytest tests -q -n auto          # full hermetic suite (CI's coverage job)
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/lint-imports
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m mkdocs build --strict
```

Passing means: the prefix-stability module passes (byte-identical tools array, exact
message-prefix growth, no shrink on activation), the whole hermetic suite passes, style and
architecture contracts are clean, and the strict docs build succeeds with the new page
linked.

## Deviations

1. Step 4 landed in the shared kernel instead of next to the CLI's project helpers
    - What: `prompt_cache_key` lives at `dandy/shared/prompt_cache.py` and is re-exported from the `dandy` root (`from dandy import prompt_cache_key`), not under `dandy/application/agent/cli/`.
    - Why: settings (`LLM_CONFIGS.PROMPT_CACHE_KEY`) are the documented place the value is used, and `dandy/shared/settings/` already depends on `dandy.shared`; putting the helper in the CLI's application slice would have made library users and the settings docs reach into a CLI module for a value any project's settings file writes. The CLI does not set the key silently — it stays an opt-in settings value, as planned.
2. Step 2's test placement moved from the skill suite to the infrastructure suite
    - What: the append-only assertions live in `tests/infrastructure/llm/test_connector_prefix_stability.py` (with shared response/recorder helpers in `tests/infrastructure/llm/intelligence/request_recorder.py`); `tests/application/skill/test_tool_loop.py` was corrected in place rather than rewritten around new helpers.
    - Why: the invariant is about what reaches the wire for any `DynamicToolSource`, which the skill suite is too narrow to state, and the plan itself named the infrastructure module as the completion test's subject.
