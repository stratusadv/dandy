# Recorder prompt-cache usage

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-05-21-35

## Goal (assumed, flagged)

Stated in the preceding turn and accepted by the user's "ok lets wire it": parse the
`usage` block the provider already returns and surface per-request prompt-cache hit
information (`prompt_tokens_details.cached_tokens`, and vLLM's `created_cache_tokens`)
in the recorder's LLM response event, so cache hit rates are observable on a vLLM
(or any usage-reporting) endpoint. Scope stays recorder-only: no public API surface,
no CLI status line, no cache-affecting behavior change.

## End State

A hermetic test drives a mocked completion whose body carries
`usage.prompt_tokens_details.cached_tokens` (and `created_cache_tokens`) through the
connector, and the recorded LLM `Response` event carries a 'Prompt Cache' attribute
summarizing cached/created/written tokens; a body with no usage or no cache details
records no such attribute and nothing raises. `docs/user_guide/prompt_caching.md`
gains the monitoring section that today explicitly says Dandy cannot measure hits.

## Observable Concern

Providers disagree on the `usage` shape (OpenAI reports `cached_tokens` without
`created_cache_tokens`, vLLM reports both, many gateways strip `usage` or report it
zeroed on streams) — so the extractor must be strictly best-effort: any missing,
null, or non-numeric piece degrades to "no attribute" (or a partial line), never an
exception inside the response path.

## Current State

- `dandy/infrastructure/llm/connector/core.py::_http_request_to_response_str` already
  holds the whole parsed body (`response_intel.json_data`); it keeps only
  `choices[0].message` bits (`response_str`, `tool_calls`, `finish_reason`) and drops
  the body's sibling `usage` key today. Nothing in `dandy/` reads `usage` at all
  (grep: only `streaming.py`'s `_ENVELOPE_KEYS` forwards it).
- `dandy/infrastructure/http/streaming.py::assemble_streamed_completion_body` already
  preserves the last chunk's `usage` into the reassembled body (pinned by
  `tests/infrastructure/http/test_streaming.py`), so streamed requests deliver usage
  to the same place non-streamed ones do.
- `request_to_intel` records `recorder_add_llm_response_event(message_content=..., event_id=...)`
  (`dandy/infrastructure/recorder/llm_events.py`) for *every* wire reply, including
  tool-call rounds and retries — the natural single attach point.
- `Event.attributes` is an open list of `EventAttribute(key, value)` (`events.py`), so
  a new optional attribute needs no schema change; `Recorder.should_capture()` gating
  already covers every builder.
- vLLM `main` reports `usage.prompt_tokens_details.{cached_tokens, created_cache_tokens}`
  (verified this session against `vllm/entrypoints/serve/engine/protocol.py`).
- House style: pure parsing helpers live beside their concern (`response.py` holds
  `first_choice`/`parse_tool_calls`); connector tests mock
  `HttpConnector.request_to_response` with `HttpResponseIntel(status_code=200,
  json_data=...)` (`tests/infrastructure/llm/test_connector.py`,
  `tests/infrastructure/llm/intelligence/request_recorder.py`).

## Plan

1. **Pure usage reader**
   - New `dandy/infrastructure/llm/usage.py` (module-per-concern, next to `config.py`/
     `fenced_json.py`): `prompt_cache_summary(json_data: dict | list | None) -> str | None`
     reads `usage` → `prompt_tokens_details` best-effort and returns one line like
     `'cached 8192 of 10240 prompt tokens (wrote 2048)'`, or `None` when there is no
     numeric cache signal. Never raises on malformed shapes.
   - Done when: unit tests cover full usage, OpenAI shape (no `created_cache_tokens`),
     missing usage, null/non-numeric details, and zero-cached (must still print — a
     zero is the measurement, not an absence).
2. **Connector capture + recorder attribute**
   - `_http_request_to_response_str` stashes the summary on the connector;
     `request_to_intel` passes it to `recorder_add_llm_response_event`, which gains an
     optional `cache_summary: str | None = None` and appends an `EventAttribute(key='Prompt Cache', value=...)`
     only when set.
   - Done when: a connector test with usage in the mocked body asserts the Response
     event carries the line; a body without usage asserts it carries none.
3. **Hermetic coverage**
   - `tests/infrastructure/llm/test_usage.py` (helper) plus a connector-level test in
     `tests/infrastructure/llm/` driving one text round and one tool round (hit rate
     must be visible per round, the CLI's actual use), and the gating test extended so
     the new parameter keeps `Recorder.should_capture()` gating intact.
   - Done when: the new tests pass under both pytest and `unittest discover`.
4. **Docs and changelog**
   - `docs/user_guide/prompt_caching.md`: replace the "Dandy does not surface cache
     metrics" caveat with the Monitoring section (what the recorder line means, that
     vLLM reports `created_cache_tokens` and OpenAI does not, that gateways may strip
     usage); one changelog entry under Unreleased; one AGENTS.md sentence in the
     prompt-cache section naming the recorder attribute and its test file.
   - Done when: `mkdocs build --strict` passes.
5. **Gates**
   - `pytest tests -q -n auto`, `lint-imports`, `ruff check`/`format`, `codespell`.
   - Done when: all green.

## Completion Test

```
.venv/bin/python -m pytest tests/infrastructure/llm/test_usage.py tests/infrastructure/llm -q
```
— passes, including the two new connector tests asserting the 'Prompt Cache' attribute
value on the recorded Response event (exact expected string asserted, and asserted
absent for a usage-less body); plus the repo gates (`just test` equivalent,
`lint-imports`, ruff, `mkdocs build --strict`, codespell) green.

## Deviations
none yet
