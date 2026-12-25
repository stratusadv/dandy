# Prompt Caching

**Domain concept:** [Request body](../domain_model/glossary.md#glossary) — the one JSON
document a turn renders, whose leading part the provider is allowed to reuse.

**Lives in:** `dandy/domain/request/`, `dandy/infrastructure/llm/`,
`dandy/application/tool/`.

Providers that serve a prompt from cache reuse the key-value state they computed for an
**unchanged prefix** of the rendered request. Done well, this is the cheapest speed-up an
agent has: an agentic turn re-sends the whole conversation on every round, so what a cache
decides is whether round twelve re-reads 40,000 tokens or 200. Dandy's job is to keep that
prefix byte-stable, and this page states what it guarantees and where it deliberately
breaks.

```python
from dandy import prompt_cache_key

LLM_CONFIGS = {
    'DEFAULT': {
        'HOST': 'https://api.example',
        'API_KEY': '...',
        'MODEL': 'some-model',
        'PROMPT_CACHE_KEY': prompt_cache_key('/home/dev/my-project'),
    }
}
```

## What the provider actually matches

An OpenAI-compatible chat-completions request renders in a fixed order, and every provider
that caches matches it exactly:

1. **the tool array** — names, descriptions, parameter schemas, in the order sent;
2. **the system message**;
3. **the conversation** — every message, tool call, and tool result, in order.

The match is a prefix match, so a single changed byte at position *N* invalidates
everything behind *N*. That has a sharp consequence worth sitting with: **the tool array is
in front of the entire conversation.** Churn it once and the cached system prompt and all
cached history are worthless — the most expensive kind of miss there is. (OpenAI's cache
diagnostics name exactly this: `tools_changed`. vLLM hashes each KV block over its parent
block's hash plus its own tokens, so an early change propagates the same way.)

Reusing a prefix also requires the request to be steered to the entry that holds it: the
model must be the same, and on providers that shard their cache by key (`prompt_cache_key`,
`prompt_cache_retention` on OpenAI; `cache_salt` on vLLM) the key must match too.

## The invariant Dandy keeps

| Guarantee | Where it holds |
|---|---|
| The system message is rendered once per conversation and is not re-derived per request. | `LlmConnector` builds it at construction; `apply_request_options` only prepends when the history has no system message. |
| Earlier messages are never rewritten. A round appends the assistant tool-call message and the `role='tool'` results, and nothing else. | `MessageHistory.append` in the connector and the tool loop. |
| The tool array of a conversation only ever **grows**, and only by appending. | `ToolService._offer_dynamic_tools`. |
| Tool calls are canonicalized **once**, when stored, and replayed unchanged after that. | `canonical_tool_calls` at the conversation boundary. |
| Nothing in the prompt path is random or clock-derived — no timestamps, request ids, or shuffled lists in the system prompt or the leading messages. | The coding prompt builders. |
| Sampling options come from the config and are copied identically each request, so the settings behind the cache don't drift. | `sync_request_body_with_config`. |
| Failed-request scaffolding is rolled back rather than left in the prefix. | `mark_retry_history` / `roll_back_retry_history`. |

`PROMPT_CACHE_KEY` is a first-class config key (inherited from `DEFAULT` the way
`CONTEXT_SIZE` is) and reaches the request body as `prompt_cache_key`. It is **off by
default** — nothing is sent unless you set it — because a key that varies is worse than no
key, and not every compatible endpoint accepts the field.

```python
from dandy import prompt_cache_key
```

`prompt_cache_key(project_base_path, config_name='')` digests the project path into a
short, stable value (`dandy-2f3a…`): identical across turns, sessions, resumes, and
restarts, different per project, and carrying no path or username into the request body.
That is the value to configure; inventing a per-request or per-process key defeats the
cache instead of using it.

### Append-only tools, in practice

Skill and MCP tools join the array mid-conversation, when the model loads a skill or
activates a server. The loop keeps the list of names it has already offered and appends new
ones, so an entry never disappears — including `activate_skill`, which keeps being offered
after the last skill is loaded. That is deliberate: dropping it would save the model from
one useless tool and cost the cached prefix for the whole conversation behind it. The
conversation already believes those tools exist, so continuing to offer them is also the
honest choice; registries are free to report what they *want* to expose
(`active_tools()`) without that being what the wire carries.

## The sanctioned breaks

These change the prefix on purpose. They are not bugs to fix; they are costs to be aware
of when reading a slow turn.

- **Compaction** replaces the middle of the conversation with one summary message, so
  everything from the first rewritten message onward is re-read. The system slot, the
  opening exchange, and the newest tail survive verbatim
  (`dandy/domain/message/compaction.py`) — the cheap part of the prompt is the part that
  keeps its cache. Compare total input cost when weighing compaction against a fresh
  session: fewer input tokens can still win even at a lower hit rate.
- **`run_init_pass()` / `reload_agents_md()`** rewrites the system message in place when
  `AGENTS.md` changes, which invalidates everything behind it. Rare, and clearly worth it.
- **`bot.llm.set_config(...)`** / assigning `bot.llm.config` swaps the model or endpoint
  while keeping the history; the new target has its own cache, so the first turn there is
  cold. Pass `prompt_cache_key` as an override when two configs should share an entry.
- A **diligence** handler merges its instruction into the existing leading system message
  (idempotently) rather than adding a second one, which strict endpoints reject anyway.

## Keeping it that way

The behavior above is pinned hermetically, so a refactor that reintroduces churn fails
loudly rather than silently costing every user a cache:

- `tests/infrastructure/llm/test_connector_prefix_stability.py` — the `tools` array is
  byte-identical across rounds of one conversation, round *N+1*'s messages begin with every
  message round *N* sent, the system text does not move, and an activation only ever
  appends to the array.
- `tests/infrastructure/llm/config/test_config.py` — the key is absent by default, present
  when configured, inherited from `DEFAULT`, and stable across `reset()`.
- `tests/shared/test_prompt_cache.py` — the derived key repeats per project, differs per
  project and config, and never leaks the path.

If you change the connector, the tool loop's array, or the coding prompt builders, run that
first module and expect it to complain about anything that moves an early byte.

## Watching it work

Providers report what the cache actually did in the response's `usage` block, and the
connector reads it: every recorded LLM **Response** event carries a `Prompt Cache`
attribute when the body reported cache activity, rendered by
`prompt_cache_summary` (`dandy/infrastructure/llm/usage.py`) in a shape like:

```
cache read 8192 prompt tokens of 10240, wrote 2048 new cache tokens
```

Within a recording (or a flight dump) this shows per request — in a tool loop,
together with the request event's estimated input tokens, it shows the hit rate climbing
round by round as the stable prefix grows, or flat at zero telling you something is
invalidating. The reading is provider-dependent, and absence of the attribute is normal:

- **vLLM** reports both `cached_tokens` (the read) and `created_cache_tokens` (the write)
  under `prompt_tokens_details`, so both halves of the line appear.
- **OpenAI** reports `cached_tokens` only; the write half is omitted because the provider
  does not count it in the response.
- Gateways and providers that strip `usage` (or zero it on streams) record no attribute —
  the recorder never guesses, and no request ever fails over a missing or malformed
  `usage` block.

Pinned hermetically by `tests/infrastructure/llm/test_usage.py` and
`tests/infrastructure/llm/test_connector_usage.py`.

## Related

- [Options and Context](options_and_context.md) — `LlmOptions`, `CONTEXT_SIZE`, and where
  config keys are declared.
- [Caching](caching.md) — Dandy's own memoization (`MemoryCache` / `SqliteCache`), which
  avoids the request entirely instead of speeding it up.
- [Tool Calling](tool_calling.md) — the loop that re-sends the conversation each round.
