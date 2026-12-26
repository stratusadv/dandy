# Options and Context

**Domain concepts:** [LLM Config](../domain_model/glossary.md#glossary), options, and the
[MessageHistory](../domain_model/glossary.md#glossary) aggregate's context invariant.

## `LlmOptions`

Per-call sampling knobs, set on the bot's LLM service. `LlmOptions` mirrors the
[OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create)
request parameters, so any option the endpoint accepts can be set here or declared
per-config in settings under an entry's `OPTIONS` key:

```python
bot.llm.options.temperature = 0.1
bot.llm.options.top_p = 0.9
bot.llm.options.frequency_penalty = 0.2
bot.llm.options.presence_penalty = 0.0
bot.llm.options.max_completion_tokens = 13107
bot.llm.options.seed = 42
```

Supported fields: `frequency_penalty`, `logit_bias`, `logprobs`,
`max_completion_tokens`, `max_tokens`, `n`, `presence_penalty`,
`reasoning_effort`, `response_format`, `seed`, `service_tier`, `stop`,
`temperature`, `top_logprobs`, `top_p`. `LlmOptions` is a pydantic model with
`extra='allow'`, so any other option the endpoint understands is forwarded as-is.
Non-None values are range-checked (temperature 0–2, penalties –2 to 2,
`top_p` 0–1, and positive minimums for `max_completion_tokens` / `max_tokens` /
`n`) and a violation raises `LlmUsageError`.

### `max_completion_tokens`

Declared per config in `OPTIONS` (or set on `bot.llm.options`). When omitted the
request simply does not send it — it is no longer derived from `CONTEXT_SIZE`, so
the model's own output budget applies. To cap output at a share of the window,
set it explicitly (the previous default was `CONTEXT_SIZE * 0.20`).

### `prompt_retry_count`

`prompt_retry_count` is **not** an OpenAI option — it is Dandy's validation-retry
budget. It is declared per config as a top-level `PROMPT_RETRY_COUNT` key (default
`2`), not inside `OPTIONS`:

```python
LLM_CONFIGS = {
    'DEFAULT': {
        ...,
        'PROMPT_RETRY_COUNT': 3,
    }
}
```

### `prompt_cache_key`

`PROMPT_CACHE_KEY` names the prompt-cache partition a provider should keep this
config's entries in — it is the request's `prompt_cache_key`, not a Dandy-side
switch. It is declared per config as a top-level key (non-`DEFAULT` configs
inherit it from `DEFAULT` the way they inherit `CONTEXT_SIZE`), and it is **sent
only when set**, so a default install sends nothing and no endpoint receives a
field it might reject. The value must be stable across the requests that are
meant to share a cache: `prompt_cache_key(project_base_path, config_name='')`
(`from dandy import prompt_cache_key`) digests the project path into a short,
repeating value. See [Prompt Caching](prompt_caching.md).

## `CONTEXT_SIZE`

Declared per LLM config in settings (non-`DEFAULT` configs inherit it from
`DEFAULT`):

```python
LLM_CONFIGS = {
    'DEFAULT': {
        ...
        'CONTEXT_SIZE': 65536,
    }
}
```

`CONTEXT_SIZE` is the single source of truth for the agent's history compaction:

| Constant | Share of the window | Used for |
|---|---|---|
| `COMPACTION_TRIGGER_RATIO = 0.80` | 80% | the threshold at which a history is compacted before a call |
| `COMPACTION_TARGET_RATIO = 0.70` | 70% | what long histories are compacted down to before a call |
| `COMPACTION_MAX_TARGET_TOKENS = 262144` | 256k cap | upper cap on the post-compaction target when 70% of `CONTEXT_SIZE` exceeds 256k (the trigger scales proportionally above the cap to ~292k) |

Token counts come from a dependency-free character-class heuristic
(`dandy/domain/tokens/estimate.py`) fitted to BPE tokenizer output, run through a
calibration scale fitted against real API prompt-token counts, with per-message
overhead for roles, tool-call framing, images (by `detail`), and audio base64.
`MessageHistory.estimated_token_count` adds a per-request overhead on top — the
framing the per-message sum never sees, chiefly the tool function definitions sent
alongside the messages — so the history's count approximates the input tokens the
provider actually bills, and the compaction budgets below are expressed in those
calibrated units.

## Compaction

Long sessions are kept inside the window by summarizing the older history rather
than only dropping it. Compaction is called automatically:

- before every coding-agent turn (with the real incoming prompt subtracted from
  the target), and
- before every tool round by the tool-calling loop.

When the history crosses the trigger, `summarize_and_compact_history`
(application, `dandy/application/agent/compaction.py`) keeps three parts verbatim:
the system slot (which carries the project `AGENTS.md` and the skills section), the
opening exchange (the original request), and the newest rounds up to
`COMPACTION_RECENT_TAIL_TOKENS` (16384). Everything between is handed to a fast
`CompactionBot`, which returns a compact structured summary (goal, key decisions,
files touched, commands run and their outcomes, errors and fixes, pending tasks,
current work, next step); that summary replaces the middle as a single `user`
message. The kept tail is cut at a round boundary so the result stays valid on the
wire. If there is nothing to summarize, or the summarizer fails, the drop-only
`compact_message_history` (domain, `dandy/domain/message/compaction.py`) runs
instead: it keeps the system slot and opening exchange and drops oldest tool-use
rounds first, then oldest plain exchanges, never leaving a `tool` result without
its assistant tool-call. Compaction reports progress through the agent's
`progress_callback` with a `kind='compaction'` beat ("Compacting my thoughts into a
more manageable size").

Tool results are capped at 20,000 characters (`OUTPUT_CHARACTER_LIMIT`) before they enter the conversation — the
built-in `read_file`, `list_directory`, and `search_files` tools cap their own output the same way — so
a single oversized result can never overflow the window or be dropped whole. If the
conversation still cannot fit the window after compaction, the coding agent raises
`AgentExternalError` (instead of an opaque provider 400); clear the
conversation and retry with a shorter message.

Without any `CONTEXT_SIZE`, compaction falls back to the `DEFAULT_CONTEXT_WINDOW` (a 65536-token window constant) —
the system still works, it just cannot prove the fit. If you want a bounded output,
declare `max_completion_tokens` in the config's `OPTIONS`.

## Changing the config mid-conversation

Each bot instance owns its resolved `LlmConfig`, and it can be swapped or tweaked
mid-conversation without re-instantiating the bot:

```python
# switch to another LLM_CONFIGS entry (all of its settings apply)
bot.llm.set_config('THINKING')

# switch and override individual fields at the same time
bot.llm.set_config('DEFAULT', model='gpt-5-mini', temperature=0.2, context_size=120000)

# assign a fully prepared LlmConfig
from dandy import LlmConfig

bot.llm.config = LlmConfig('THINKING')
```

Overrides accept the identity fields `model`, `host`, `port`, `api_key`,
`context_size`, `prompt_retry_count`, and `prompt_cache_key`, plus any
`LlmOptions` field (`temperature`, `top_p`, `max_completion_tokens`, ...). Unknown
names, wrong types, and out-of-range option values raise `LlmUsageError`.

The switch keeps the in-flight conversation intact: the next request goes to the
new endpoint and model with the same history. Tool-loop rounds and agents pick
the config up live — an agent re-resolves its `CONTEXT_SIZE` window at the start
of every turn, so a switch moves the compaction budget immediately.

A `LlmConfig` also exposes its identity fields directly, so a config can be
tweaked in place and every change reaches the next request:

```python
config = bot.llm.config

config.model = 'gpt-5-mini'
config.host = 'https://my-gateway.example'
config.port = 8443
config.api_key = 'sk-...'
config.context_size = 120000
```

Per-instance changes survive `bot.reset()`: a reset re-applies the options of
the instance's *current* config (including any overrides set through
`set_config`) and clears the conversation. Each bot instance is independent —
changing one bot's config never affects another.
