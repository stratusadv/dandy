# Speed up the test suite (local + CI)

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-03-00-04

## End State

`just test` finishes the full hermetic suite in ≤ 10s on an 8-core machine (was ~22s),
the CI hermetic job's three serial suite executions collapse into one parallel pytest run
plus one unittest-runner proof run with a real coverage gate (was ~70s of pure test time),
and every sleep-driven hotspot test that currently burns wall time does event-based
coordination instead — with the suite still passing under both pytest and `unittest
discover`, coverage still ≥ 90%, and no flakes in a 10-run parallel soak.

## Observable Concern

The suite shares process-global state (the `Recorder` singleton, the SQLite cache DB and
`.dandy/` tree under `tests/` (`BASE_PATH`), the `session.project_base_path` global, the
future thread pool, `stop_signal`), so running it across xdist workers could introduce
cross-worker races that mask as flakes — an early `-n 8` probe already produced one
unreproducible failure that was never reproduced in the 15 runs after it; the parallel
soak and an isolation pass must be conclusive before CI depends on `-n auto`.

## Current State

Verified facts (2026-12-03, this machine, 8 cores, Python 3.13 venv, pytest 9.2.0):

- `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder python -m pytest tests -q`
  → **1731 passed, 29 skipped in ~22.0s** serial (log: `.dandy/logs/pytest_baseline.txt`).
- Same suite with `pytest-xdist -n 8` → **~6.5–7.9s** (3.4x). Ran it 16 times total:
  one early run reported `1 failed` (name lost before it was captured); the following
  15 runs (incl. a 10-run `--junitxml` soak) were all green.
- `python -m unittest discover -v -t . ./tests` → **Ran 1760 tests in 20.8s** (wall 21.2s).
- Coverage rerun `coverage run -m unittest discover …` → **24.4s wall**, report **93%**,
  `--fail-under=90` passes.
- Collection is not the problem: `--collect-only` 0.6s; `import dandy` 0.12s; 115 tests
  take ≥ 5ms and sum to 20.1s — the serial wall is dominated by a handful of sleep-bound tests.
- Top serial time sinks (sum of `--durations=0` per file):
  - `tests/interfaces/cli/test_printer.py` **5.5s** — `TestPrinterStory::test_run_timed_task_*`
    hard `sleep(0.3)`/`sleep(0.5)` inside worker functions (real waits, not mocks).
  - `tests/application/agent/intelligence/tools/browser/test_cdp.py` **4.5s across 2 tests** —
    fake-server handlers `time.sleep(5)`; measured: the deadline test raises at 0.2s, then
    `FakeWebSocketServer.stop()` burns its full `join(timeout=2)` waiting for the handler
    thread. Same pattern in `test_stop_signal_set_mid_wait_aborts_promptly`.
  - `tests/shared/test_subprocess.py` **2.8s** — real subprocess timeouts (`timeout_seconds=1`,
    real stop-signal kills). These are testing real-time semantics; parallelize, don't fake.
  - `tests/infrastructure/cache/test_cache.py` **1.1s** — `sleep(0.05)` inside cache-decorated
    functions (hit/miss proof).
  - `tests/infrastructure/future/test_future.py` **0.9s** — `TEST_FUTURE_SLEEP_TIME = 0.3`
    (one test sleeps 0.3s *after* spawning two 0.3s futures that `.result` already blocks on;
    a 25-iteration loop is another 0.4s).
  - Rest (`test_cli.py` 1.3s, compaction fuzz 0.9s, websocket/session/jobs ~1.5s) is
    acceptable real work.
- CI (`.github/workflows/run_tests.yml`, `hermetic` job, `timeout-minutes: 5`) executes the
  suite **three times serially** — `unittest discover -v` (~21s), `pytest tests -q` (~22s),
  `coverage run -m unittest discover` (~24s) — *then* serially runs `lint-imports`, ruff,
  and `python -m build` + `twine check` in the same job. `pytest-cov` is already in the
  `development` extra; `pytest-xdist` is **not** (I installed it into `.venv` for the probe;
  it must land in `pyproject.toml` too).
- Shared-state inventory for parallel safety:
  - `Recorder` singleton records into `{BASE_PATH}/.dandy/recordings/` only in the live-LLM
    paths; hermetic recorder tests are in-memory with `delete_all_recordings` cleanup.
  - `SqliteCache` DB lives at `tests/.dandy/` (from `tests/dandy_settings.py` `BASE_PATH`)
    — a single file shared by every xdist worker (sqlite busy timeout exists; the
    `tearDownClass` `clear()`/`destroy_all()` in `tests/infrastructure/cache/intelligence/caches.py`
    is the cross-worker hazard).
  - `session.project_base_path`, `stop_signal`, question gate: mutated/restored per test;
    fine across processes (each worker is serial internally).
  - `tests/.dandy/test_intel_files/` written by `tests/domain/intel/test_base_intel.py`.
- `just test` is `{{ PYTHON }} -m pytest .` (note: collects `evals/` too — 110 skips); the
  justfile already exports `PYTHONPATH`/`DANDY_SETTINGS_MODULE`.
- The `live-llm`, `optional-testing` (nines), and `documentation-testing` jobs stay as they are.

## Plan

1. **Register pytest-xdist as a dependency**
   - Add `pytest-xdist` to `[project.optional-dependencies] development` in `pyproject.toml`
     (already present in my `.venv` from the probe — the committed change makes it real).
   - Done when: `uv sync --all-extras` is clean and `pytest -n 0 --version`/`-n auto` both work.
2. **Parallelize the justfile test recipes**
   - `test` and `test-coverage` get `-n auto` (keep the `pytest .` argument so the evals-skip
     behavior and settings plumbing are untouched); add a `test-serial` recipe (plain
     `pytest .`) and keep `test-app`/`test-failed` targeted/serial.
   - Done when: `just test` passes in ≤ 10s and `just test-serial` still passes.
3. **Kill the browser-test sleeps (fake WebSocket server handlers)**
   - In `tests/application/agent/intelligence/tools/browser/`, replace the `time.sleep(5)`
     handler bodies in `test_cdp.py` (and any handler that outlives `FakeWebSocketServer.stop`)
     with a `threading.Event` the test sets in `addCleanup` (bounded wait kept as a backstop),
     so `server.stop()`'s `join(timeout=2)` returns promptly. Same treatment for the
     raw-socket handler in `test_browser_performance.py::test_websocket_preserves_frame_bytes_coalesced_with_handshake`
     if it idles past close.
   - Done when: `pytest tests/application/agent/intelligence/tools/browser -q --durations=5`
     shows no test ≥ 1.0s (was 2.25s/2.20s) and the file passes.
4. **Convert `TestPrinterStory` wall sleeps to event coordination**
   - In `tests/interfaces/cli/test_printer.py`, the `run_timed_task` tests that `sleep(0.3)`/
     `sleep(0.5)` inside the worker swap in `threading.Event` handshakes (worker signals the
     state it is exercising, the test-side question handler/poll loop releases it), preserving
     each test's timing semantics (e.g. double-escape window) by mocking the clock where the
     test already asserts on window behavior.
   - Done when: `pytest tests/interfaces/cli/test_printer.py -q` total call-duration sum ≤
     1.5s (was 5.5s) with the same test count passing.
5. **Trim future/cache timing constants**
   - `tests/infrastructure/future/test_future.py`: drop the redundant `sleep(TEST_FUTURE_SLEEP_TIME)`
     in `test_future` (the `.result` reads already block), lower `TEST_FUTURE_SLEEP_TIME`
     (0.3 → 0.05, keeping the `TEST_FUTURE_PROCESS_TIME` ratio), and cut the 25-iteration
     concurrency loop only if it stays meaningful (prefer keeping count, it is cheap once
     the per-iteration `g.wait(1.0)` gate is released immediately).
   - `tests/infrastructure/cache/test_cache.py`: `sleep(0.05)` → 0.01 (assertion threshold adjusted).
   - Done when: each file passes and its duration sum drops ≥ 60%.
6. **Make the parallel run provably race-free**
   - Run the suite `-n auto` in a 10-iteration soak capturing failures (`-rf --junitxml`);
     if any shared-state conflict appears (prime suspects: the shared `SqliteCache` DB under
     `tests/.dandy/` and its `tearDownClass destroy_all`, the `tests/.dandy/test_intel_files/`
     directory, the `Recorder` class-level registry), fix it the cheap way first — per-cache
     DB file name including the worker id or a temp-dir override, `xdist_group` markers for
     any test that must stay co-located — rerunning the soak until 10 consecutive greens.
   - Done when: 10 consecutive `pytest tests -q -n auto` runs exit 0 with no reported failure.
7. **Restructure the CI hermetic job**
   - Replace `Package Tests (pytest parity)` + `Coverage Gate`'s full rerun with one step:
     `python -m pytest tests -q -n auto --cov=dandy --cov-report=term --cov-fail-under=90`
     (pytest-cov merges xdist subprocess data; keeps the same 90% gate, `fail_under` stays
     in `pyproject.toml`). Keep `Package Tests (unittest)` as the serial unittest-runner proof.
   - Move `Architecture Tests`, `Lint`, and `Package Build Check` into their own jobs that
     no step depends on (parallel with the test job), and bump `timeout-minutes` sensibly
     (test job ~8). Keep `live-llm`, `documentation-testing`, `optional-testing` untouched.
   - Done when: locally rerunning each CI step command verbatim succeeds (workflow itself is
     verified by the user pushing a branch — see Completion Test).
8. **Sync the docs that describe the CI/test surface**
   - Update `AGENTS.md` (CI section: the hermetic job now runs unittest + one parallel
     pytest-with-coverage run + parallel lint/build jobs) and add a line to
     `docs/changelog/v3.md` for the `development` extra gaining `pytest-xdist`; rerun
     `just docs-tests` (strict docs build is CI).
   - Done when: `ruff check .`, `ruff format --check .`, `codespell .`, `just lint-imports`,
     and `just docs-tests` all pass.

## Completion Test

Run each, capture real output (all with `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder`):

1. `python -m pytest tests -q --durations=15` → passes, total wall ≤ 12s serial (sleep fixes
   land even without xdist; baseline 22.0s).
2. `python -m pytest tests -q -n auto --cov=dandy --cov-report=term --cov-fail-under=90`
   → passes in ≤ 10s with coverage ≥ 90%.
3. `python -m unittest discover -t . ./tests` → still `Ran 1760 tests`, OK.
4. `just test` → ≤ 10s wall.
5. Soak: loop 10× `python -m pytest tests -q -n auto -rf --junitxml=…` → 10× exit 0, zero
   `<failure>`/`<error>` in the junit files.
6. Each rewritten CI step command run verbatim locally (unittest discover, pytest -n auto
   --cov, `lint-imports`, `ruff check . && ruff format --check .`, `python -m build --no-isolation && twine check dist/*`) → all exit 0.
7. Smoke: `python -m pytest tests/interfaces/cli/test_printer.py tests/infrastructure/future
   tests/infrastructure/cache tests/application/agent/intelligence/tools/browser -q
   --durations=8` → no single call ≥ 1.0s.

(The GitHub Actions run itself is the user's push-time check; step 6 is its local equivalent.)

## Deviations

1. Browser fake-server fix went deeper than swapping the handler sleeps for events
    - What: `test_cdp.py` handlers now park on a `threading.Event` the test releases
      in `addCleanup`, but the real fix is in
      `tests/application/agent/intelligence/tools/browser/intelligence/websocket_server.py`:
      every server-side read (`_read_exactly`, handshake) became `select`-polled with a
      `_ConnectionClosedError` wake, and `stop()` sets a stop event the reads honour.
    - Why: with an Event-held handler alone the serve thread can still sit in
      `connection.read_text()`'s blocking recv after the client closes, so `stop()`'s
      `join(timeout=2)` still burned its full 2s on other tests (measured 2.20s total
      for `test_deadline_raises_browser_error` even after the Event swap). The
      interruptible-read server removes the whole class of cleanup waits, not just
      the three handlers.
2. The escape-window tests got a faster render loop, not just event handshakes
    - What: added a `_fast_render_loop()` helper in `TestPrinterStory` that patches
      `printer.sleep` to cap the loop's 0.12s pacing at 5ms, and the five
      `threading.Timer(0.3/0.4, release.set)` escape tests now release the worker
      from the exhausted inkey queue instead of a timer.
    - Why: those tests were not sleeping in the worker but paying the loop's real
      pacing ticks (0.36s each); their assertions are about keystroke parsing, not
      frame timing, so shrinking the pacing pause is semantics-preserving. The
      frame/animation tests keep real pacing and coordinate on writes instead.
3. The parallel soak found a real race in the shared SQLite cache DB
    - What: a `just test` (i.e. `pytest .` with `-n auto`) reproduction run failed
      `test_sqlite_cache_isolates_same_key_across_cache_names` (a `get` right after
      a `set` returned None) — a co-running worker's `tearDownClass destroy_all()`
      had unlinked the DB file. Fixed in `tests/dandy_settings.py`:
      `CACHE_SQLITE_DATABASE_PATH` is now per-process
      (`tests/.dandy/cache/pid-<pid>`, swept by an `atexit` hook), and the
      cache-path test asserts the directory is *inside* `.dandy` rather than
      *equal to* it.
    - Why: the plan listed this as the prime suspect; it fired at roughly a 1-in-15
      rate under `-n auto` (matching the unreproduced failure from the planning
      probe), and a per-process DB is the cheap fix the plan preferred over
      `xdist_group` markers.
5. Serial wall landed at ~14s, slightly over the ≤12s completion-test target
    - What: accepted — the remaining ≥20ms sum is 11.7s, dominated by tests that
      *are* real-time semantics (`test_subprocess.py`'s real 1s timeouts and stop
      kills ≈2.7s, `test_cli.py` REPL-loop tests ≈1.2s, sqlite cache churn ≈1s,
      hypothesis fuzz ≈0.9s). None is a blind sleep; faking them would weaken the
      behavior they pin.
    - Why: the plan's own guidance for these files was "real-time semantics —
      parallelize, don't fake", and under `-n auto` (what `just test` and CI use)
      the suite runs in ~5.5–7s regardless. The ≤12s serial line was set from the
      sleep-fix projection before the real-time-test inventory was final.
4. A few more timing constants trimmed while touching the files
    - What: `TEST_FUTURE_SLEEP_TIME` landed at 0.2 (not 0.05, which made the
      pool-saturation `test_future_timeout` flaky); that timeout test now gates on
      a `threading.Event` (5s cap, released in `finally`) instead of relying on the
      worker finishing right after its timeout fires; the double-escape printer
      tests dropped their `sleep`-free but timer-based releases (the worker is
      released by the exhausted keystroke queue).
    - Why: the 0.05 experiment exposed that `test_future_timeout` needs the pool
      worker to stay busy past the 0.1s timeout; the event gate makes that
      deterministic at any constant, so the constant only needed to stay a real
      pause (0.2) rather than the original 0.3.
