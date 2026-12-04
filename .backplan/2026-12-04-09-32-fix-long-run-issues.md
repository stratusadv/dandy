# Fix long-run issues

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-04-09-32

## Goal (assumed, headless-derived)

Make the framework and the CLI safe to run for days at a time — no unbounded
memory, no disk residue that accumulates forever, no state corruption when a
turn is stopped and another started, and the loop guards still able to catch a
stuck model across turn boundaries.

## End State

`just test` (plus `ruff check .`, `just lint-imports`, `just docs-tests`) passes, and a
hermetic probe over a 3,000-message conversation proves, in assertions:

- one LLM request recorder event costs under 100 KB (measured today: ~800 KB,
  so the 500-event flight buffer holds under ~50 MB instead of ~380 MB),
- a running formal recording holds at most `EVENT_STORE_LIMIT` events,
- the tool loop walks the conversation's token estimate once per round instead
  of once per tool call,
- `CliAgent` keeps one guard set across turns, so an identical call repeated
  across turn boundaries still trips the repeat guard, while the same call
  spread over many turns cools down instead of failing,
- a saved session file carries no base64 media payload (path reference only),
  the wire request still carries the data URI, and a deleted source file
  degrades to a text placeholder,
- the session store's in-RAM record cache is bounded,
- `save_session` keeps interrupted rounds from earlier turns,
- starting a new turn never clears `stop_signal` while the previous turn's
  worker thread is still alive,
- starting the CLI prunes stale `.dandy/attachments`, browser profiles,
  screenshots, flight dumps, and stale `/tmp/dandy-jobs` logs by age/count.

## Observable Concern

The media change moves base64 out of the in-memory history into a read at wire
time — if the referenced file disappears or is not readable, the request must
degrade to a text placeholder rather than raise inside the message builder; the
fenced tests must cover that path, not just the happy path.

## Current State

- Working tree is clean at `f75deee` on `v3/base` (the 74-file change count in
  the environment snapshot is stale); `.backplan/` holds this repo's plan habit.
- Suite runs hermetically with `DANDY_SETTINGS_MODULE=tests.dandy_settings` +
  placeholder `AI_API_KEY`; tools are `ruff`, `import-linter`, `ty` (advisory),
  `mkdocs --strict`.
- Measured (3,002-message history, ~221k estimated tokens):
  - full `MessageHistory.estimated_token_count` walk ≈ **2.5 ms** warm
    (fingerprint build is 1.4 ms of it); `ToolService` calls it 4× per round
    plus **once per tool call** (`tool/service.py:74, 248, 289, 350`) — so
    ~10 ms/round at the ceiling. Real, but far less severe than the "quadratic
    hot path" wording in the audit; the fix taken is to cut the number of
    walks, not to rewrite the estimator.
  - one `recorder_add_llm_request_event` over that history: **1,504
    attributes, 0.76 MB serialized**, built in **4 ms** (tool-loop shape,
    `response_format=None`) or **25 ms** (schema present). 500 buffered flight
    events would hold ≈ **379 MB** — the deque caps the event *count*, not the
    per-event size. This is the real memory bug (worse than reported). Both
    wire shapes were measured, because the tool loop clears `response_format`
    and the earlier first probe had instrumented allocation tracking.
  - thread-local `requests.Session` objects **are** closed: 20/20 sessions
    closed after thread exit + `gc.collect()` via the `weakref.finalize` hook.
    The audit's "leaks on short-lived threads" claim is **wrong**; no change.
  - `run_subprocess`'s deadline uses `time.monotonic()`, which on Linux
    (CLOCK_MONOTONIC) excludes suspend time, so the suspend concern is
    platform-dependent and not actionable here; no change.
- Guards: `ToolService` builds `default_guards()` **per call** when `guards is
  None` (`tool/service.py:61`), and `CliAgent` passes `guards=None`, so
  `Agent._guard_chain` is `GuardChain([])` (turn boundaries unguarded) and the
  repeat count restarts every turn (`agent.py:85,89`).
- Signature tables evict FIFO (`guard.py:123-130`, `repeat_guard.py:96-102`).
- `Agent.save_session` overwrites `interrupted_round` (`agent.py:439-442`)
  while `_quarantine_interrupted_round` accumulates it (`agent.py:203-206`).
- `Recorder.recordings → EventStore.events` is an uncapped list
  (`events.py:72-84`); flight deque capped at 500 (`recorder.py:23`).
- `SessionStore._record_cache` deep-copies every record and `list_sessions()`
  loads all of them (`session_store.py:43, 165-194`), reached by the welcome
  banner and `/sessions`.
- `Message.add_content_from_image_file_path` bakes full base64 into the message
  (`message.py:201-240`); sessions serialize the whole message list per turn
  (`agent.py:444-455` → `record.model_dump_json`); attachments copy project
  files only (`attachments.py:317-321`) and nothing ever prunes them.
  Verified end to end: a single 2.8 MB PNG attachment produces a **3.73 MB**
  session snapshot and a 3.73 MB session file on disk, rewritten after every
  turn, while the history's token estimate reports only 3,406 tokens for it (an
  image is priced at the flat `TOKEN_COUNT_IMAGE_HIGH_DEFAULT` = 765 plus base
  overhead) — so neither the byte bloat nor the real request size is visible to
  the compaction arithmetic.
- No disk cleanup anywhere for `.dandy/attachments/`,
  `.dandy/browser/profile-*`, `.dandy/browser/screenshots/` (`page.py:421-430`),
  `.dandy/logs/flight-*.json` (`flight.py:36-53`), or `/tmp/dandy-jobs/*.log`
  (cleaned only by `atexit`, `jobs.py:290-291`).
- `Printer.run_timed_task` joins the worker 1 s (`printer.py:36, 217`) and the
  CLI then `stop_signal.clear()` (`cli.py:440`), un-stopping an abandoned
  worker that is still writing into the same history/request body.
- House style to follow: bounded-limit constants at module top
  (`TURN_LOG_ENTRY_LIMIT`, `JOB_REGISTRY_LIMIT`, `INPUT_HISTORY_ENTRY_LIMIT`),
  `unittest.TestCase` tests with fakes under `intelligence/`, no comments except
  constraints, `truncate_output` / `_clip_recorded_text` for capping, private
  attrs via `PrivateAttr` for caches.

## Plan

1. **Recorder stops copying the world** — `infrastructure/recorder/llm_events.py`, `events.py`, `recorder.py`
   - Record only the newest `_RECORDED_MESSAGE_COUNT_LIMIT` messages on a request
     event (plus the system slot) with an attribute naming how many were
     omitted, and cap `EventStore.events` at `EVENT_STORE_LIMIT` by dropping the
     oldest, mirroring the flight deque's bound.
   - Done when: probe over a 3,002-message history reports one request event
     under 100 KB, and a test asserts a long recording's store never exceeds
     `EVENT_STORE_LIMIT`.
2. **One token walk per round** — `application/tool/service.py`, `domain/guard/guard.py`
   - Resolve `history_token_count` once per round next to `context_size` and
     reuse it for `on_round_start` and every `GuardEvent` in that round; update
     the `GuardEvent` docstring to say "at the start of the round".
   - Done when: a hermetic two-round tool-loop test asserts
     `estimated_token_count` is read exactly once per round.
3. **Conversation-persistent guards with cooling** — `application/agent/agent.py`, `domain/guard/repeat_guard.py`, `domain/guard/guard.py`
   - `Agent` builds `default_guards()` when `guards is None`, keeps them as
     instance state, forwards the same instances into the tool loop (already
     does), and resets them in `clear()`; `RepeatGuard` halves its counts on
     `on_turn_start` so cross-turn stuck loops still trip while legitimate
     repeats spread over a day cool; signature tables become LRU (touch on hit)
     through one shared counting helper in `guard.py`.
   - Done when: tests show (a) the same call repeated across two turns reaches
     the stop threshold, (b) the same call once per turn for many turns never
     fails, (c) eviction keeps recently seen signatures.
4. **Media referenced, not embedded** — `domain/message/message.py`, `application/agent/agent.py`, `application/agent/attachments.py`, `domain/tokens/estimate.py`
   - Media built from a file path keeps `source_path` (serialized, excluded from
     the wire dump) and no inline payload; the wire dump materializes the data
     URI from disk at request-build time with a small bounded encode cache and a
     text placeholder when the file is gone; audio token estimation prices from
     file size; inline base64/url entry points keep today's behaviour. Sessions
     therefore store paths, and `.dandy/attachments/` receives media copies so
     the path is durable inside the project.
   - Done when: tests assert a saved session JSON contains no base64, the wire
     body still contains the data URI, a deleted file yields the placeholder
     text instead of raising, and resume from a session file still sends media.
5. **Session store cache bound** — `application/agent/session_store.py`
   - Cap `_record_cache` at `SESSION_RECORD_CACHE_LIMIT` newest entries
     (LRU-evict), keeping the stat-signature fast path for recent sessions.
   - Done when: a test writes more than the limit, lists, and asserts the cache
     never exceeds it and results stay correct.
6. **Interrupted rounds accumulate** — `application/agent/agent.py`
   - `save_session` appends dropped messages like `_quarantine_interrupted_round`
     does.
   - Done when: a test with two interrupted rounds sees both in the snapshot.
7. **Never un-stop a live worker** — `interfaces/cli/tui/printer.py`, `interfaces/cli/cli.py`
   - `Printer` remembers the last worker thread and exposes a bounded
     `wait_for_previous_run` (grace, then a notice); `process_agent_input` calls
     it before `stop_signal.clear()` and skips the clear while a worker lives.
   - Done when: a test with a worker parked on an event asserts the next turn
     does not clear `stop_signal` while it is alive, and normal turns are
     unaffected.
8. **Artifact sweeps** — `interfaces/cli/utils.py`, `infrastructure/shared/jobs.py`, `infrastructure/recorder/flight.py`
   - One best-effort `prune_dandy_artifacts(project_base_path)` run from `main`
     beside `ensure_dandy_gitignore`: drop `.dandy/attachments/`,
     `.dandy/browser/profile-*` and screenshots older than an age limit, and
     keep only the newest `FLIGHT_DUMP_FILE_LIMIT` `flight-*.json`;
     `JobRegistry` clears `/tmp/dandy-jobs` logs older than an age limit when
     the directory is first touched.
   - Done when: tests with back-dated mtimes show old files gone, fresh files
     kept, and a failure to prune never raises.
9. **Story beat retention trim** — `interfaces/cli/tui/story_progress.py` (+ render loop)
   - Trim settled beats older than the last printed one through a trim offset so
     a turn with thousands of tool calls does not retain them all, with heading
     and animation behaviour unchanged. If the existing screen/layout tests
     cannot stay green, this step is dropped and recorded as a deviation.
   - Done when: `tests/interfaces/cli/test_printer.py` and `test_tui.py` pass
     unchanged in behaviour plus a new test asserting retention is bounded.
10. **Docs, AGENTS.md, changelog** — `AGENTS.md`, `docs/user_guide/*`, `docs/changelog/v3.md`
    - Update the sentences the changes invalidate: guard defaults on `Agent`,
      per-round token count in `GuardEvent`, recorder message/store bounds,
      media-by-path session snapshots, artifact pruning.
    - Done when: `just docs-tests` (mkdocs `--strict`) passes and AGENTS.md
      describes the behaviour the code now has.
11. **Full verification**
    - Run the new tests, then the whole suite, `ruff check .`, `ruff format --check .`,
      `just lint-imports`, `codespell`, `just docs-tests`.
    - Done when: all green with output captured.

## Completion Test

```bash
cd /home/nathanj/PycharmProjects/dandy
DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=test-key .venv/bin/python -m pytest \
  tests/domain/message tests/domain/guard tests/application/tool tests/application/agent \
  tests/infrastructure/recorder tests/interfaces/cli tests/shared/test_jobs.py -q
DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=test-key .venv/bin/python -m pytest . -q -n auto
.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .
.venv/bin/python -m lint_imports && PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m mkdocs build --strict
```

Plus the step-1 probe re-run (`recorder_add_llm_request_event` over a
3,002-message history must report under 100 KB per event), whose numbers are
quoted in the final report.

Smoke (vision): launch the CLI on a scratch copy of a tiny project, paste an
image attachment path, confirm the notice, the answer, and that
`.dandy/agent/sessions/*.json` stays small while the request went out with the
data URI.

## Deviations
1. Step 7 landed as `DandyCli._reset_stop_signal` (a `Printer.wait_for_previous_run`
   grace join, then either `stop_signal.clear()` or a printed notice that the turn
   cannot start yet) rather than a caller-side skip; same behaviour, one seam
   shared by `process_agent_input` and `run_init`.
2. Step 8's project sweep runs from `main` beside `ensure_dandy_gitignore` as
   planned; the `/tmp/dandy-jobs` sweep runs lazily in `JobRegistry._directory`
   (first touch per process) rather than at import, so importing the registry in
   a library context does not touch the shared temp directory.
3. Step 9 (story beat retention trim) was dropped as pre-authorized: every beat
   object is retained by `StoryProgress._beats` for the life of one turn, and the
   heading-grouping and screen-layout tests read that list by index; the retained
   memory is one small `StoryBeat` per tool call within a single turn (the object
   is created by the tool loop either way and freed with the turn), so the growth
   is per-turn, not per-conversation. Not worth the render risk.
4. Step 1's numbers came out better than the plan's target: after the change one
   request event over a 4,501-message history (1.11M estimated tokens) costs 11
   attributes / 17 KB serialized / 5 ms to build in both wire shapes, so the
   500-event flight buffer holds ~8.7 MB instead of hundreds.
5. Attachments now copy media into `.dandy/attachments/` as well as project
   files (plan Step 4 anticipated this), which changed two existing attachment
   tests that asserted media was "left in place".
6. `codespell` still reports `begginning` in `TODOS.md:25` — a pre-existing typo
   in an unrelated untracked-notes file, left alone.
