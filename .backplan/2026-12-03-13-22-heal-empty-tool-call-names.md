# Heal assistant tool calls with empty function names

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-03-13-22
- Note: the user approved "implement the full fix with tests" before this doc
  was written (goal restated from their report, no separate sign-off asked).

## End State

A dandy conversation whose stored assistant tool call has an empty
`function.name` (or a missing `id`) no longer 400s forever on strict
endpoints: the call is stored wire-safe in the first place, and a session
already poisoned by sglang's `tool_calls[0]: 'function.name' is required`
rejection heals itself (history rewritten in place, request retried once),
proven by new hermetic tests plus the existing suite, lint, and the strict
docs build.

## Observable Concern

The user's saved session (message 396) carries a tool call with no name and
no id whose paired `tool` result was stored with `tool_call_id=None` — if we
only rewrite the name, the retried request can still be rejected for the
mismatched/dangling tool-result ids, so the repair must cover name, id, and
the dangling pairing in one pass.

## Current State

- Verified from the user's traceback/error body: sglang (via litellm) 400s
  the whole request over one stored assistant tool call with
  `'function.name': ''` (and the rejected call carries no `id` either).
- `dandy/infrastructure/http/streaming.py::_tool_call_to_body` emits
  `'name': ''.join(name_parts)` — a provider that streams no name fragment
  (or only empty ones) produces exactly this call shape.
- `dandy/infrastructure/llm/connector.py` stores the assistant message via
  `canonical_tool_calls` (`dandy/domain/tool/arguments.py`) which canonicalizes
  only `function.arguments`; name/id pass through raw.
- `_parse_tool_calls_to_intel` builds `ToolCallIntel(id=call.get('id'))` —
  `id=None` when the provider omits it — so the loop's `role='tool'` results
  are stored with `tool_call_id=None` (dropped by `exclude_none` on the wire).
- The self-heal `_heal_rejected_tool_calls` matches only
  `is_tool_arguments_rejection` phrases (the `function.arguments must be
  valid json` family), so the name-required rejection is not recognized and
  the poisoned session fails every later turn — the reported symptom.
- Existing coverage: `tests/domain/tool/test_arguments.py`,
  `tests/domain/message/test_tool_call_arguments.py`,
  `tests/infrastructure/llm/test_connector.py` (heal/retry tests with
  `TOOL_ARGUMENTS_REJECTION`).
- Docs touchpoints: AGENTS.md lines ~145-147 and ~186,
  `docs/changelog/v3.md` v3.0.0a10 Fixes, `docs/reference/domain.md`
  (MessageHistory member list; `dandy.domain.tool.arguments` unlisted).
- Working tree already has unrelated uncommitted changes (printer.py, docs,
  TODOS.md, AGENTS.md) — leave them intact.

## Plan

1. Wire-safe canonicalization in `dandy/domain/tool/arguments.py`
   - Canonicalize `function.name` (empty/blank -> `UNKNOWN_TOOL_NAME`
     placeholder) and `id` (missing/blank -> synthesized `call_<uuid4hex>`)
     alongside arguments inside `canonical_tool_calls`; rename
     `is_tool_arguments_rejection` to `is_tool_call_rejection` and add the
     sglang/litellm `'function.name' is required` rejection phrasings.
   - Done when: unit tests in `tests/domain/tool/test_arguments.py` pass for
     name repair, id synthesis, and the new rejection text (real error body).
2. History-level repair in `dandy/domain/message/message.py`
   - Rename `canonicalize_tool_call_arguments` to `canonicalize_tool_calls`
     on `Message` and `MessageHistory`; the history pass additionally gives
     `tool` results missing a `tool_call_id` an id claimed from the newest
     declaration so the repaired history stays paired.
   - Done when: `tests/domain/message/test_tool_call_arguments.py` passes
     including new name/id-repair and dangling-result-pairing cases.
3. Connector stores and parses canonical calls
   - `LlmConnector._request_to_intel` canonicalizes once, stores the
     canonical calls, and `_parse_tool_calls_to_intel` reads id/name from the
     canonical copy (arguments stay raw so the model is still told what it
     got wrong); `_heal_rejected_tool_calls` uses `is_tool_call_rejection` and
     the renamed history method so the name-required 400 heals and retries once.
   - Done when: `tests/infrastructure/llm/test_connector.py` passes including
     new tests: nameless/idless response stores wire-safe history and matching
     tool-result ids; poisoned-name history heals on rejection + retry.
4. Docs sync
   - AGENTS.md (LLM-flow heal bullet + tool-calling canonicalization
     sentence), `docs/changelog/v3.md` a10 Fixes entry,
     `docs/reference/domain.md` (`dandy.domain.tool.arguments` block +
     `canonicalize_tool_calls` members).
   - Done when: `just docs-tests` (mkdocs build --strict) passes.
5. Full verification
   - `ruff check`/`ruff format`, targeted tests, then `just test` and
     `just lint-imports`.
   - Done when: all green on real command output.

## Completion Test

```bash
python -m pytest tests/domain/tool/test_arguments.py \
  tests/domain/message/test_tool_call_arguments.py \
  tests/infrastructure/llm/test_connector.py -q
just test          # full hermetic suite
ruff check . && just lint-imports && just docs-tests
```

Plus a hermetic reproduction of the user's exact scenario: a saved-style
history whose assistant tool call has `'name': ''` and no `id` gets sent,
rejected with the real sglang body, repaired in place, and the retry
succeeds (asserted in the connector test).

## Deviations

none yet
