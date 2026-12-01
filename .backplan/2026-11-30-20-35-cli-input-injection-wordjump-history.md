# CLI input: mid-turn injection, word jumps, persistent history

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-30-20-35

Approval note: the user confirmed this exact scope in chat ("yes" to
"implement the gaps (mid-turn injection, word-jump keys, persistent history)")
before the doc was written; the doc records that sign-off.

## End State

The three v3.0.0a9 gaps are closed and checked off in TODOS.md: a plain message
typed while a turn runs is injected into the running conversation (the model
sees it on its next round), the zone input line supports ctrl/alt word jumps
plus ctrl+W/U/K, and submitted inputs survive a CLI restart via
`<project>/.dandy/input_history.json` — all proven by the hermetic suite.

## Observable Concern

An injected user message must land only after a completed tool round (never
between an assistant `tool_calls` declaration and its `tool` results), or
strict OpenAI-compatible endpoints 400 the whole request; and an inbox item
posted while the model's final answer is already in flight must fall back to
the next-turn queue instead of being silently lost.

## Current State

- Mid-turn submits are queued, not injected: `DandyCli._queue_request`
  (dandy/interfaces/cli/cli.py:97) appends to `request_queue`;
  `_drain_request_queue` (cli.py:571) runs them as later turns.
  `Printer._run_in_zone` (printer.py:200-210) calls `zone.badge_queued()` then
  `on_submit(text)` for every mid-turn enter.
- `ToolService.prompt_to_intel` (dandy/application/tool/service.py:67-140) loops
  rounds; `self.obj.messages` is the live conversation (compaction and guards
  already mutate it mid-loop). Tool results are appended per call inside the
  round's `for tool_call in intel` loop.
- Shared thread-safe singleton precedent: `question_gate` /
  `dandy/shared/interaction.py`, `stop_signal` / `dandy/shared/cancellation.py`.
- `KeyRouter._dispatch` (input_keys.py:127) handles arrows, Home/End (ctrl+A/E),
  backspace, delete, up/down history, tab. No word movement exists in
  `InputBuffer` (blocks: one per typed char, one per paste; cursor is a block
  boundary). blessed resolves `\x1b[1;5D/C` as KEY_CTRL_LEFT/RIGHT,
  `\x1b[1;3D/C` as KEY_ALT_LEFT/RIGHT, ESC+b/f as KEY_ALT_B/F, and ctrl+W/U/K
  as KEY_CTRL_W/U/K (`\x17 \x15 \x0b`, is_sequence False — today they would be
  inserted as raw control chars).
- `InputHistory` (input_history.py) is in-memory only, owned by `ActiveZone`
  (active_zone.py:91); the plain Tui fallback path has no history and stays
  untouched. `Tui` is a module-level singleton built at import.
- Atomic-write precedent: `SessionStore.save` (session_store.py:51-57) —
  `write_to_file` to `.tmp` then `Path.replace`, from `dandy/shared/files.py`.
- Tests: `tests/interfaces/cli/test_input_buffer.py`, `test_input_history.py`,
  `test_active_zone.py` (FakeKey + TestKeyRouterEditing), `test_mid_turn_queue.py`
  (mocked agent.turn — leftover inbox items still run as the next turn there),
  `tests/application/tool/test_service.py` (mocked HttpConnector side_effect
  lists), `tests/shared/test_interaction.py`.
- House style: no comments unless asked, single quotes, 100-col, unittest
  TestCase, full-path dandy imports, layer contracts via import-linter.

## Plan

1. ContextInbox shared primitive
   - Add `ContextInbox` (lock-guarded `post`, `drain`, `clear`) and the
     `context_inbox` singleton to `dandy/shared/interaction.py`, mirroring
     `question_gate`.
   - Done when `tests/shared/test_interaction.py` covers post/drain/clear and
     passes.
2. Tool loop consumes the inbox at round boundaries
   - In `ToolService.prompt_to_intel`, after a round's tool results are all
     appended, drain `context_inbox` and append each text as a `user` message
     to `self.obj.messages` (verbose line per injection). Never mid-round.
   - Done when a hermetic test posts mid-loop and the next request body carries
     the user message after the tool results, in order.
3. CLI wiring: inject plain text, queue commands, never lose leftovers
   - `_queue_request`: `/commands` keep the queue + badge; plain text posts to
     `context_inbox` and prints a one-line notice. The badge call moves from
     `Printer._run_in_zone` into the CLI callback. `_drain_request_queue`
     first moves any unconsumed inbox items into `request_queue`.
   - Done when `test_mid_turn_queue.py` covers: leftover fallback (existing
     test), a queued command mid-turn, and the injection notice.
4. InputBuffer word operations
   - `move_word_left`, `move_word_right`, `delete_word_left`, `kill_to_start`,
     `kill_to_end`; a paste block is one atomic word unit.
   - Done when `test_input_buffer.py` covers each, including paste-block
     boundaries, and passes.
5. KeyRouter bindings
   - ctrl+left/right (names + raw CSI), alt+left/right, alt+b/f (names + raw
     ESC-prefixed text), ctrl+W/U/K.
   - Done when `TestKeyRouterEditing` covers every binding and passes.
6. Persistent input history
   - `InputHistory.attach_storage(path)`: best-effort load on attach,
     best-effort atomic save on push (SessionStore pattern), capped at 500
     entries. `DandyCli.__init__` attaches
     `<project>/.dandy/input_history.json`.
   - Done when `test_input_history.py` proves a reload round trip, the cap,
     and that a broken file never raises.
7. Docs and todos
   - Update AGENTS.md (queue→injection wording, word keys, persistent
     history), docs/user_guide/cli_agent.md + docs/changelog/v3.md, check off
     both v3.0.0a9 items in TODOS.md.
   - Done when `just docs-tests` passes and the boxes are checked.

## Completion Test

```bash
just test            # full hermetic suite, including the new cases
just lint-imports    # layer contracts
ruff check . && ruff format --check .
just docs-tests      # strict docs build
```

Observed output is quoted in the final report.

Observed (2026-11-30, after the final refactor):

- `just test` → `1319 passed, 81 skipped in 190.22s`
- `just lint-imports` → `Contracts: 6 kept, 0 broken.`
- `ruff check .` → `All checks passed!`
- `ruff format --check .` → `498 files already formatted`
- `just docs-tests` → `Documentation built in 4.50 seconds` (strict, no warnings)
- `uvx codespell <touched files>` → no findings

## Deviations

1. Step 3 drain design changed from "append inbox leftovers to the queue" to
   "every mid-turn submission keeps its queue slot; the drain skips entries
   the turn already consumed".
    - What: `_queue_request` now queues every submission (commands and plain
      text) in typed order and additionally posts plain text to the inbox;
      `_drain_request_queue` drains the inbox into a leftovers list and skips
      queue entries missing from it.
    - Why: the end-to-end test proved the append design reorders history: a
      `/q` typed after an unconsumed follow-up ran first and ended the REPL
      before the follow-up could run. Typed order must be run order.