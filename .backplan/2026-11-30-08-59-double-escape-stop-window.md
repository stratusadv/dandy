# Double-escape stop within a one-second window

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-30 08:59

## End State

With a turn running, two escape presses that arrive within one second of each other
print `Stopping...` exactly once and end the turn (no extra escape re-prints the notice,
no leftover escape bytes leak into the next prompt), and one escape now plus another escape
more than a second later does **not** stop the run; at the idle prompt the same one-second
rule decides the REPL exit.

## Observable Concern

blessed 1.52.0's `inkey()` blocks up to `ESCDELAY` (350 ms, `blessed/keyboard.py:60`) after a
bare escape to see whether a sequence follows — and that pause is *not* bounded by the
`timeout=0` the story render loop passes — so a "one second window" is measured against
keystrokes that each take a third of a second to surface; the poll must pass
`esc_delay=0.0` (the story loop parses no escape sequences) or two deliberate presses at a
comfortable speed land outside the window. The residual limitation this plan does **not**
remove: a request already dispatched on the socket cannot be cancelled from the UI thread, so
an in-flight LLM phase runs to its next checkpoint (a stream that sends zero bytes for longer
than the read timeout still has to wait out that gap).

## Current State

Verified by reading the code, not from memory:

- **The mid-run stop poll** (`Printer._poll_for_stop`, `dandy/interfaces/cli/tui/printer.py:200-231`):
  - reads one keystroke per render tick with `self.term.inkey(timeout=0)`;
  - counts every escape byte of a keystroke (`key_text.count('\x1b')`), so blessed's combined
    `'\x1b\x1b'` keystroke (name `KEY_ALT_ESCAPE`, verified on blessed 1.52.0) counts as two;
  - resets the count on any non-escape key;
  - **has no time window at all** — the count only ever resets on a *different* key, so
    scattered escapes over any duration accumulate;
  - re-enters the `escape_count >= 2` branch on **every** further escape byte, so each extra
    press prints `Stopping...` again (the notice spam).
- **The render loop** (`Printer.run_timed_task`, `printer.py:113-194`) polls only while the worker
  thread is alive, then breaks out of the outer `while True` only once `thread.is_alive()` is
  False — i.e. the worker must reach a stop checkpoint and unwind. Nothing drains the terminal
  input buffer between the stop and the next `get_user_input`.
- **blessed internals** (read in `.venv/.../blessed/terminal.py`): `inkey` first calls
  `flushinp(0)`, which drains *all* immediately available bytes and returns the first keystroke,
  buffering the remainder with `ungetch` — so fast repeated presses arrive as one
  `'\x1b\x1b\x1b…'` keystroke plus buffered leftovers; and a bare escape enters the
  `esc_delay` wait described in the concern above.
- **The idle prompt** (`dandy/interfaces/cli/tui/tui.py`): `_escape_count` / `_escape_exit`
  (`tui.py:48-49`, reset in `get_user_input`, `tui.py:107-108`) with `_on_escape_key`
  (`tui.py:261-273`) — also **no time window**, and the count is deliberately kept across a
  pending-marker flush (`tui.py:331-344`), so one escape typed minutes ago plus one now exits
  the CLI.
- **The leak, concretely**: escapes typed while stopping stay in the terminal/blessed buffer;
  the next `get_user_input` reads them, `_on_escape_key` counts them, and `_escape_exit` fires —
  the prompt can return `None` (ending the REPL) or demand extra presses. This is the observed
  "stops the turn, then restarts it, then stops it" sequence: the story keeps printing beats
  while the in-flight phase unwinds (looks like a restart), the notice re-prints per press, and
  the leaked escapes then kill (or confuse) the next prompt.
- **Stop checkpoints already in place** (verified present, so no new one is needed):
  `application/tool/service.py:68` (round top) and `:120` (per tool call);
  `application/agent/agent.py:190` (turn start) and `:368` (`run` between turns);
  `infrastructure/llm/connector.py:211` — after the request body is built and **before any
  byte goes on the wire**, plus `:338` at the validation-retry entry;
  `infrastructure/http/connector.py:45` (per attempt) and `:64` (`stop_signal.wait` cuts a retry
  pause short); `infrastructure/http/intel.py:76` (before dispatch);
  `infrastructure/http/streaming.py:26` (per received line);
  `shared/subprocess.py:43` (kills the process, 0.1 s poll); `shared/interaction.py:74-77`
  (a parked question releases within 0.25 s).
- **House style for this area**: constants live in the `# CLI` block of
  `dandy/shared/constants.py` (neighbors `WEBVIEW_HTML_FILE_NAME`, `LOGS_DIRECTORY_NAME`) or
  beside their module (`EVALUATING_PHRASE_CHANGE_SECONDS` in `story_progress.py`,
  `_MARKER_HOLD_TIMEOUT` in `tui.py`); the CLI surface is split into single-purpose modules
  under `dandy/interfaces/cli/tui/`; tests are `unittest.TestCase` with `mock.patch.object(Terminal, 'inkey')`
  and `Keystroke` fakes (`tests/interfaces/cli/test_printer.py:807-915` covers the current
  double-escape behavior — including `test_run_timed_task_single_escape_does_not_stop` and the
  combined-`\x1b\x1b` case — and has **no** timing test); the prompt side is
  `tests/interfaces/cli/test_tui.py::TestTuiEscapeExit` (lines 27-49) and
  `tests/interfaces/cli/test_tui_paste.py` (which pokes `tui._escape_count` directly, line 48).
- Docs that state the rule and must follow: `docs/user_guide/cli_agent.md:183-187`,
  `docs/getting_started/cli.md:145` and `:175`, `docs/architecture/agents.md:288-290`,
  `docs/reference/interfaces.md:37`, `dandy/interfaces/cli/usage.py:43-44`,
  `dandy/application/agent/cli/intelligence/prompts/cli_usage_prompt.py:25-30`, `AGENTS.md`
  (the CLI bullet), and `docs/changelog/v3.md` under `v3.0.0a8`.
- Toolchain: `.venv/bin/python` (no bare `python` on PATH), blessed 1.52.0, requests 2.34.2.

## Plan

1. **One shared window constant**
   - Add `DOUBLE_ESCAPE_WINDOW_SECONDS = 1.0` to the `# CLI` block of
     `dandy/shared/constants.py`, so the mid-run poll and the prompt measure the same window.
   - Done when `from dandy.shared.constants import DOUBLE_ESCAPE_WINDOW_SECONDS` resolves to `1.0`.
2. **A window-aware escape tracker (one small module, two consumers)**
   - New `dandy/interfaces/cli/tui/escape_tracker.py`: class `EscapeTracker` with
     `press(self, key_text: str, now: float) -> bool` — feeds the keystroke text (counting
     every `\x1b` byte, non-escape text resetting the pending state) plus the timestamp, and
     returns `True` **once**, on the press that completes a double escape inside
     `DOUBLE_ESCAPE_WINDOW_SECONDS`; after it has completed it stays completed so the caller
     never reports twice, and `reset()` re-arms it. Single-purpose, no I/O, no terminal imports
     (so both the printer and the tui can use it without duplicating the window arithmetic).
   - Done when a unit test proves: two presses 0.4 s apart complete exactly once; two presses
     1.5 s apart never complete; a press, another press completing, then more presses complete
     once in total; a non-escape text between presses breaks the pair.
3. **Mid-run stop: window, single notice, immediate keystrokes**
   - `Printer.run_timed_task` owns one `EscapeTracker` (reset when the run is created) instead of
     the bare `escape_count` int; `_poll_for_stop` passes `perf_counter()` and calls
     `self.term.inkey(timeout=0, esc_delay=0.0)` (the story loop parses no escape sequences),
     prints `Stopping...` only when `press()` returns `True` — which, per step 2, happens at most
     once — and keeps reading after that so later presses neither count nor print.
   - Done when `test_run_timed_task_double_escape_sets_stop_signal` still passes unchanged and the
     new timing/once-only tests pass.
4. **Drain the leaked keystrokes when the run ends**
   - After the render loop exits in `run_timed_task` (before the settled frames are flushed and
     the completion line prints), call `self.term.flushinp()` guarded so a non-TTY stdin cannot
     raise, dropping escape bytes typed during the unwind instead of delivering them to the next
     `get_user_input`.
   - Done when a test asserts `flushinp` is called once per completed `run_timed_task` and the
     OSError path leaves the run result unchanged.
5. **The idle prompt uses the same window**
   - Replace `_escape_count` in `dandy/interfaces/cli/tui/tui.py` with the same `EscapeTracker`
     (constructed fresh in `get_user_input`, so every prompt starts with no pending escape);
     `_on_escape_key` sets `_escape_exit` only when `press()` returns `True`, and the
     pending-marker bookkeeping (`_pending_marker`, the paste-marker resets at `tui.py:237`,
     `:280`, `:290`) keeps its current behavior.
   - Done when `TestTuiEscapeExit` passes and a new test proves an escape press, then one more
     than a second later, does not exit the prompt while two inside the window do.
6. **Hermetic tests for both surfaces**
   - Extend `tests/interfaces/cli/test_printer.py` (window exceeded → no stop and no notice;
     window met → one notice only, however many escapes follow; `flushinp` drained) and
     `tests/interfaces/cli/test_tui.py` (prompt window), patching the clock rather than sleeping,
     plus a small `tests/interfaces/cli/test_escape_tracker.py` for step 2's unit. Keep
     `tests/interfaces/cli/test_tui_paste.py` green (it sets `tui._escape_count`; switch it to the
     tracker's reset).
   - Done when `python -m pytest tests/interfaces/cli -q` passes with no skipped escape tests.
7. **Docs, usage text, and the agent-facing usage prompt**
   - Update the escape rule wording to "two escapes within one second" in
     `docs/user_guide/cli_agent.md`, `docs/getting_started/cli.md`, `docs/architecture/agents.md`,
     `docs/reference/interfaces.md`, `docs/changelog/v3.md` (new `v3.0.0a8` entry),
     `dandy/interfaces/cli/usage.py`,
     `dandy/application/agent/cli/intelligence/prompts/cli_usage_prompt.py`, and the `AGENTS.md`
     CLI bullet — and state the in-flight-request limitation there, so the docs do not promise an
     instant stop mid-stream.
   - Done when `python -m mkdocs build --strict` succeeds and greps for "escape twice" show no text
     claiming an unconditional double-escape stop.
8. **Repo gates**
   - `ruff check .`, `ruff format --check .`, `codespell .`, `just lint-imports`,
     `python -m unittest discover -v -t . ./tests`, `python -m pytest tests -q`,
     `just docs-tests`, with the coverage gate unchanged (no new module lands untested).
   - Done when every one of those commands exits 0.

## Completion Test

```bash
cd /home/nathanj/PycharmProjects/dandy
.venv/bin/python -m pytest tests/interfaces/cli -q
.venv/bin/python -m unittest discover -t . ./tests 2>&1 | tail -3
.venv/bin/python -m coverage run -m unittest discover -t . ./tests && .venv/bin/python -m coverage report --fail-under=90
just lint-imports && ruff check . && codespell . && just docs-tests
```

Plus the human smoke test this change is actually for (needs a real `AI_API_KEY`, so it is run by
the user, not hermetically): in a scratch project run `dandy`, start a long turn, press escape
**twice within one second** — expected: one `Stopping...` line, the story stops growing, then
`Run stopped.` and a clean prompt that accepts typed text with no stray escape behavior; press
escape, wait two seconds, press escape again at the prompt — expected: the REPL does **not** exit.

## Deviations

1. The requested "early stop check after the request is built, before any byte goes on the wire"
   has no step of its own.
    - What: no code added for it; step 1's plan relies on the checkpoint that already exists at
      `LlmConnector._request_to_intel` (`dandy/infrastructure/llm/connector.py:211`), which runs
      after `prompt_to_intel` finishes building the body (`_update_request_body_options` adds the
      user message) and immediately before `_http_request_to_response_str` dispatches it — plus
      `infrastructure/http/intel.py:76` at dispatch and
      `infrastructure/http/connector.py:45/:64` per attempt and per retry pause.
    - Why: adding a second check in the same phase would be dead code, and the step would create a
      false impression that the restart symptom came from there. What the symptom actually needs is
      steps 3-5 (a real one-second window, one notice, and no leaked escapes). The genuinely
      uncancellable window — a request already sitting on the socket, including a stream that
      sends nothing for longer than the read timeout — is recorded in the Observable Concern and
      the docs step rather than "fixed" by an extra `is_set()` call.
