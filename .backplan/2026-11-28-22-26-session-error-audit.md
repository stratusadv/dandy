# Session error audit trail

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-28-22-26
- Approval: given up front by the user's "lets fix all 6" instruction on the
  investigation report; no separate sign-off round needed.

## End State
All six audit improvements are implemented (turn outcome in sessions,
quarantined interrupted rounds, JSONL correlated error log with rotation,
stopped-turn marking, failure-triggered flight recorder, CLI surfacing +
save robustness) and the hermetic suite, ruff, and import-linter pass.

## Observable Concern
The working tree already carries unrelated uncommitted work (read-timeout /
webview changes) in cli.py, tui.py, constants.py, and default_settings.py;
every edit must be a surgical addition that preserves it, and the error-log
format change must also update its two consumers (test_error_log.py and the
webview template's parseLog) in the same step.

## Current State
- `AgentSession` (dandy/application/agent/intel.py:14) carries only messages,
  last_request, model, config, token_count; `SessionRecord` adds name and
  created/updated timestamps. No outcome or error data.
- `Agent.turn` (agent.py:96) raises on failure without recording anything;
  `save_session` (agent.py:327) calls `drop_incomplete_tool_round` on the live
  history, permanently deleting the failed round (compaction.py:53 returns None).
- CLI saves in `finally` (cli.py:421) regardless of outcome; `RunStoppedError`
  leaves `succeeded = True` (cli.py:407); empty-history turns skip the save
  (cli.py:466); a save failure propagates and kills the REPL.
- `log_cli_error` (interfaces/cli/error_log.py:21) writes a flat text log with
  no session/turn correlation, trimmed to 10000 lines by full rewrite.
- The webview template parses that text format (`parseLog`, html_templates/
  dandy.html:844).
- `Recorder.add_event` (infrastructure/recorder/recorder.py:28) only stores
  events while a recording is running; the CLI never starts one, so the
  existing request/response/retry/failure events are lost.
- `SessionStore.save` (session_store.py:39) writes the JSON directly (no
  atomic replace).
- import-linter contracts in pyproject.toml:149-164 list the interfaces ->
  infrastructure seams; a new flight-recorder edge must be added there.

## Plan
1. Turn outcome as session data
   - Add `TurnErrorIntel`, `TurnOutcomeIntel`, outcome constants, and
     `last_turn_outcome` / `last_error` / `turn_log` / `interrupted_round`
     fields (all defaulted) to agent intel; record outcomes in `Agent.turn`
     (success/error/stopped, with phase + capped traceback), restore them in
     `load_session`, reset in `clear()`, expose `turn_count`.
   - Done when new hermetic Agent tests pass for all three outcomes and the
     save/load round trip carries them.
2. Quarantine interrupted rounds
   - `drop_incomplete_tool_round` returns the dropped messages;
     `save_session` stores them in `AgentSession.interrupted_round` and the
     agent keeps them until consumed; `CliAgent._prepare_message` prepends a
     one-time summary note to the next turn so the model sees the failed
     attempt.
   - Done when the dropped round survives in the snapshot and the next turn's
     request carries the note.
3. JSONL error log with correlation and rotation
   - Rewrite `log_cli_error` to append one JSON line per error (timestamp,
     context, session, turn, error_type, message, traceback) with size-based
     rotation to errors.log.1; pass session/turn from the CLI call sites;
     update the webview `parseLog` to read JSONL (legacy text fallback).
   - Done when rewritten test_error_log.py passes and the webview parser
     handles both formats.
4. Stops marked as stops
   - `process_agent_input` sets `succeeded = False` on `RunStoppedError`
     (one-shot exits 1; REPL keeps looping); the session records 'stopped'
     via step 1.
   - Done when a stopped one-shot turn exits 1 and its session says stopped.
5. Failure-triggered flight recorder
   - Always-on bounded event ring buffer in `Recorder.add_event`; new
     `infrastructure/recorder/flight.py::save_flight_recording` dumps it to
     `.dandy/logs/flight-<session>-turn-<n>.json` best-effort; the CLI flushes
     on failed turns and init passes; add the exact interfaces ->
     infrastructure seam to pyproject.toml.
   - Done when a failing turn writes a flight file with the buffered events
     and lint-imports passes.
6. Surfacing and save robustness
   - `/sessions` rows mark error/stopped sessions; resume prints a last-turn
     notice; the finally-save is wrapped (log + notice, never crash); an
     errored empty-history turn still saves; `SessionStore.save` writes
     temp + rename.
   - Done when new CLI/store tests pass.
7. Docs and contracts
   - Update AGENTS.md, docs/getting_started/cli.md, docs/user_guide/
     cli_agent.md + agent.md, docs/architecture/agents.md,
     docs/reference/application.md member lists, docs/changelog/v3.md.
   - Done when `just docs-tests` (strict mkdocs) passes.
8. Completion run
   - `just test`, `ruff check .`, `ruff format --check .`, `just lint-imports`.
   - Done when all pass; quote real output below.

## Completion Test
```bash
just test && ruff check . && ruff format --check . && just lint-imports
```
plus the targeted new tests (agent outcomes, quarantine, error log, flight
recorder, CLI surfacing) passing inside that suite.

Observed output (2026-11-28):

```
$ PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder \
    .venv/bin/python -m pytest tests -q
1140 passed, 29 skipped, 68 subtests passed in 27.66s

$ PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder \
    .venv/bin/python -m unittest discover -t . ./tests
Ran 1169 tests in 25.389s
OK (skipped=29)

$ ruff check .
All checks passed!

$ ruff format --check .
479 files already formatted

$ just lint-imports
Contracts: 6 kept, 0 broken.

$ PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
    .venv/bin/python -m mkdocs build --strict
INFO    -  Documentation built in 3.96 seconds
```

## Deviations
1. Fixed a pre-existing webview log-filter bug while updating `parseLog`.
    - What: the log page's search filter called `entry.join('\n')` on an
      object (entries are `{title, lines}`), which would throw on any
      non-empty query; changed to `[entry.title, ...entry.lines].join('\n')`.
    - Why: the webview log page is a direct consumer of the error-log format
      this plan changes, and the filter crash made the updated JSONL cards
      unsearchable; leaving it broken would have shipped a dead feature.