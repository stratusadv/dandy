# Stop CLI read timeouts

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-28-20-32

## End State

A CLI turn against `stratus.thinking` at `reasoning_effort: xhigh` survives a
multi-minute generation: the LLM request is streamed, so the HTTP read timeout
only has to cover the gap between streamed chunks, a bad host still fails in
about ten seconds, retries pause with a growing backoff that a double-escape
cuts short at once, and `pytest .`, `ruff check .`, `ruff format --check .`,
`lint-imports`, and `mkdocs build --strict` are all green with the new cases.

## Observable Concern

The reassembled streamed body must be byte-for-byte the shape the connector
already parses (`choices[0].message.content` plus `tool_calls` whose
`function.arguments` is one complete JSON string); a mis-merged argument
fragment or a reasoning delta leaking into `content` silently breaks every
tool call instead of failing loudly.

## Current State

- `dandy/infrastructure/http/intel.py:86` passes one scalar,
  `settings.HTTP_CONNECTION_TIMEOUT_SECONDS`, as requests' `timeout`, and that
  scalar is the *read* timeout: seconds to wait for the next byte.
- `dandy/shared/settings/default_settings.py:25` sets it to `60`, and
  `:24` sets `HTTP_CONNECTION_RETRY_COUNT = 4`.
- The LLM call is not streamed: `LlmConfig.generate_request_body()`
  (`dandy/infrastructure/llm/config.py:116`) hard-codes `stream=False`, and
  `LlmConnector._http_request_to_response_str`
  (`dandy/infrastructure/llm/connector.py:74-81`) reads
  `json_data['choices'][0]['message']`. So 60s must cover the whole generation,
  which an xhigh-effort reasoning pass on a 262k context routinely exceeds.
- The retry loop (`dandy/infrastructure/http/connector.py:21`) fires 5 attempts
  back to back with no pause, each one a fresh generation queued on an already
  busy server, and only retries `Timeout`, `ConnectionError`, and non-2xx.
- `StopSignal` (`dandy/shared/cancellation.py`) exposes only `is_set`/`set`/
  `clear` around a `threading.Event`, so there is no way to pause and still
  wake on a stop.
- `HttpRequestIntel` (`dandy/infrastructure/http/intel.py`) has no `stream`
  field; nothing in `dandy/` reads response `usage`/`prompt_tokens`, so a
  streamed response needs no usage handling.
- Scope decisions confirmed with the user: keep the `HttpConnectorError` message
  wording exactly as is (its `after 4 attempts` phrasing is asserted in
  `tests/infrastructure/http/test_http_connector.py:94,114,151`), leave
  `~/.config/dandy/dandy.json` untouched, and do include streaming. No per
  config timeout knob.
- House style to follow: settings live in `default_settings.py` with a `#`
  comment when non-obvious; thresholds live in `dandy/shared/constants.py`;
  tests are `unittest.TestCase` and override settings with
  `mock.patch.object(settings, 'NAME', new=value)`; the hermetic suite runs in
  about 4 seconds, so new tests must not really sleep.

## Plan

1. Stop-aware pause primitive
   - Add `StopSignal.wait(timeout_seconds)` to `dandy/shared/cancellation.py`,
     delegating to the inner `threading.Event.wait` so a pause returns the
     instant the signal is set, and cover it in `tests/shared/test_cancellation.py`.
   - Done when the new tests pass and the class docstring still describes the
     polling checkpoints.

2. Split connect and read timeouts
   - Add `HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS = 10` and raise
     `HTTP_CONNECTION_TIMEOUT_SECONDS` to `300` in `default_settings.py`
     (the latter keeps its name and becomes the documented read gap).
   - New `dandy/infrastructure/http/timeout.py::get_connection_timeout()` returns
     the requests value: `None` when the read timeout is `None` (today's
     no-timeout behavior), otherwise the `(connect, read)` pair, falling back to
     the read value when connect is unset. `to_http_response_intel` calls it.
   - Done when `tests/infrastructure/http/test_timeout.py` covers all three
     shapes and the request test asserts the pair reaches requests.

3. Backoff between retry attempts
   - Add `HTTP_CONNECTION_RETRY_BACKOFF_SECONDS = 2` (base, `0` disables) plus the
     cap constant `HTTP_RETRY_BACKOFF_MAX_SECONDS = 30` in
     `dandy/shared/constants.py`; the connector pauses
     `base * 2 ** (attempt - 1)` capped, through `stop_signal.wait`.
   - Widen the retried exceptions with `requests.exceptions.ChunkedEncodingError`,
     the shape a broken stream arrives as.
   - Done when a new test asserts the doubling schedule and that a set stop
     signal ends a pause at once, and the existing exhaustion tests keep their
     runtime by patching the base to `0` in the class `setUp`.

4. Stream the chat completion
   - New `dandy/infrastructure/http/streaming.py`: one function walks the raw
     SSE lines and returns the body the rest of the code already parses,
     concatenating content deltas, merging tool-call deltas by index
     (name once, argument fragments joined), and keeping the last
     finish reason, model, id, and usage.
   - It ignores keep-alives, comments, and the DONE marker, raises
     `HttpConnectorError` on an error payload or a stream with no chunks, and
     raises `RunStoppedError` when the stop signal is set between chunks.
   - `HttpRequestIntel` gains a `stream: bool = False` field; when set,
     `to_http_response_intel` asks requests for a streamed response, reuses the
     real status and reason, and stores the reassembled body in `json_data` with
     its JSON text in `text`, so nothing above the HTTP layer changes.
   - A `LLM_STREAM_RESPONSES: bool = True` setting in `default_settings.py`
     drives `LlmConfig.generate_request_body()` instead of the hard-coded
     False, and `LlmConnector` copies the body's flag onto the http request
     intel where it already assigns the json data, keeping the wire flag and
     the transport flag in step.
   - Done when streamed and non-streamed responses yield the identical
     assembled body for both a plain answer and a tool call.

5. Tests for the streaming path
   - `tests/infrastructure/http/test_streaming.py` feeds synthetic SSE lines:
     content fragments, one tool call split over chunks, two tool calls whose
     fragments interleave, keep-alive and comment lines, the DONE marker, an
     error payload, an empty stream, and a stop mid-stream.
   - `tests/infrastructure/http/test_http_intel.py` asserts the stream flag
     reaches requests and the assembled intel carries status, reason, and body.
   - `tests/infrastructure/llm/test_connector.py` and the config test assert the
     setting reaches both the request body and the http request intel.

6. Docs and the agent guide
   - Update the retry paragraph in `docs/introduction/why_dandy.md`, the settings
     notes in `docs/getting_started/cli.md`, and the HTTP section of
     `docs/reference/infrastructure.md` for the two new modules.
   - Add a changelog entry at the top of `docs/changelog/v3.md` and rewrite the
     HttpConnector bullet in the AGENTS.md LLM flow to state the streamed
     request, the timeout pair, and the backoff.
   - Done when `just docs-tests` builds clean under --strict.

## Completion Test

    .venv/bin/python -m pytest . -q
    .venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .
    just lint-imports
    just docs-tests
    .venv/bin/python ./dandy/interfaces/cli/main.py -n "Reply with exactly: pong"
    .venv/bin/python ./dandy/interfaces/cli/main.py -n "Use the run_command tool to run date, then tell me the time it printed."

The live pair is the smoke test: both turns finish with no `HttpConnector
request failed` line, and the second one shows a tool round, which proves the
tool-call fragments reassembled against the real provider.

### Observed (2026-11-28)

- `pytest . -q` (hermetic): `4 failed, 1095 passed, 110 skipped, 68 subtests
  passed in 26.50s`. The four failures are all `tests/interfaces/cli/test_tui.py`
  and come from the concurrent webview / question-color edits (deviation 4);
  `pytest tests/infrastructure tests/shared -q` is `259 passed, 10 skipped`.
- `ruff check` / `ruff format --check` on every file this plan touches:
  `All checks passed!` and no reformatting needed. Repo-wide, the only remaining
  error is `E501 dandy/interfaces/cli/tui/tui.py:88` and the only unformatted file
  is that same `tui.py` (deviation 4).
- `just lint-imports`: `Contracts: 6 kept, 0 broken.`
- `just docs-tests`: `INFO - Documentation built in 4.06 seconds` (no warnings
  under `--strict`).
- `just cli -n "Reply with exactly: pong"`: `Request Completed in 6.2 seconds`,
  answer `pong`, no `HttpConnector request failed` line.
- `just cli -n "Use the run_command tool to run date, then tell me the time it
  printed."`: narration `Running the \`date\` command now.`, a `Running` /
  `↳ date` story beat, `Request Completed in 5.6 seconds`, and the answer
  `I ran date via the run_command tool. It printed: Sat 28 Nov 2026 09:27:10 PM
  CST` — the tool round proves the streamed argument fragments reassembled
  against the real provider.

### Observed after the test fixes (2026-11-28, deviations 5-6)

- `pytest . -q`: `1111 passed, 110 skipped, 68 subtests passed in 26.68s`.
- `python -m unittest discover -t . ./tests`: `Ran 1140 tests in 23.749s`,
  `OK (skipped=29)`.
- `ruff check .`: `All checks passed!` · `ruff format --check .`:
  `477 files already formatted`.
- `just lint-imports`: `Contracts: 6 kept, 0 broken.`
- `just docs-tests`: `INFO - Documentation built in 3.96 seconds`.

## Deviations

1. The hermetic CLI tests needed the backoff base patched to `0` too
    - What: `TestDandyCli.setUp` in `tests/interfaces/cli/test_cli.py` now patches
      `HTTP_CONNECTION_RETRY_BACKOFF_SECONDS` to `0`, the same technique step 3
      prescribed for the connector exhaustion tests.
    - Why: those tests mock `CliAgent.turn` but still let the session-naming bot
      make a real request that fails against the placeholder host, so the new
      backoff made five of them sleep out 2+4+8+16 seconds each (the suite went
      from ~4s to 179s). With the patch the whole suite runs in 26.5s.
2. The changelog entry went under a new `## Unreleased` heading
    - What: step 6 said "at the top of `docs/changelog/v3.md`"; the top section
      there is the already-released `## v3.0.0a7`, so the entry opens a new
      `## Unreleased` section above it instead of editing a released one.
    - Why: this work is not part of a7 and no version bump was in scope.
3. The assembler fails on a stream with no completion choices
    - What: step 4 said "a stream with no chunks"; the check is `if not choices`,
      which covers an empty stream, a `[DONE]`-only stream, and a usage-only
      stream that never carried a choice.
    - Why: a usage-only stream would otherwise reach the connector as
      `choices: []` and fail there with a bare `IndexError` instead of a typed
      `HttpConnectorError`.
4. Three repo-wide gates stay red from unrelated in-flight work
    - What: `pytest .`, `ruff check .`, and `ruff format --check .` each still
      report failures that come from the concurrent webview / question-color
      edits in `dandy/interfaces/cli/tui/tui.py` and `commands.py`, not from this
      plan: four `tests/interfaces/cli/test_tui.py` cases (the `/webview` command
      in the suggestion list and the new bold-blue question prompt), one E501 at
      `tui.py:88`, and that same file unformatted.
    - Why: they belong to the other backplan
      (`.backplan/2026-11-28-20-05-dandy-webview-browser.md`) and the user's own
      question-color change; fixing them here would edit work in flight
      elsewhere. Every gate is green for the files this plan touches.
5. Those four TUI failures and the `tui.py` lint/format errors were then fixed
    - What: on the user's request, `tests/interfaces/cli/test_tui.py` now asserts
      the blue question prompt (bold blue `Asking`, `↳`, and the new `↓` line;
      plain blue choices and `❯ ` prefix; seven printed lines) and builds the
      expected command suggestion from `commands_matching_prefix('')` instead of
      a hardcoded list, so a new registry entry cannot break it again. The long
      f-string at `tui.py:88` was split and the file formatted; AGENTS.md's
      question-prompt sentence and a changelog entry now describe the blue
      prompt.
    - Why: deviation 4 left them red because they belonged to work in flight
      elsewhere; the user then asked for them directly. With them fixed every
      gate in the End State is green.
6. `.backplan` is excluded from ruff
    - What: `ruff.toml`'s exclude list gained `.backplan`.
    - Why: `ruff check .` was also red on the committed scratch repro
      `.backplan/repro_tail.py` (missing annotations, a `global`, an ambiguous
      glyph). Plan docs and the scratch scripts beside them are planning
      artifacts, not shipped code, the same reason `archived_docs` and `evals`
      are already excluded.
7. The question dividers turned blue too (follow-up request)
    - What: both `purple_divider()` calls in the question path of
      `dandy/interfaces/cli/tui/tui.py` became `blue_divider()`, the two divider
      assertions in `test_tui.py` follow, and the color test now asserts no
      purple survives anywhere in the prompt. AGENTS.md and the changelog entry
      were updated to match.
    - Why: the user asked for the dividers to match the rest of the recolor.
      Re-verified after the change: `pytest . -q` → `1112 passed, 110 skipped`,
      ruff check/format clean, `just docs-tests` built in 3.93 seconds.
