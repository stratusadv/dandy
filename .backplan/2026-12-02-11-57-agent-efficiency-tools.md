# Agent efficiency tools from session mining

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-02-11-57

## End State

All seven new/upgraded capabilities are live in `AGENT_TOOLS`: `run_command` output keeps head **and** tail with an omission marker; a generic `run_tests` tool auto-discovers the project's test command (justfile/pyproject); `git_log` and `git_show` read-only tools exist; `search_files` has grep parity (glob filter, context lines, count/files-only, invert); a dry-run-first `search_and_replace` tool does repo-wide renames; `read_file` accepts multiple paths and a line-count mode; and `run_command` can start background jobs with `job_output`/`kill_job` follow-ups — each with passing hermetic tests, updated docs/AGENTS.md, and clean `ruff` + `lint-imports`.

## Observable Concern

Changing `truncate_output` semantics would regress every other caller (read_file, search, ToolService result caps, error tracebacks) — the head+tail behavior must be scoped to subprocess output only, so the tail-heavy failure summaries stop needing `| tail` without changing what any structured tool returns.

## Current State

Verified facts from the session mining (88 sessions, 6,919 tool calls) and code inspection:

- `run_command` = 1,770 calls; 979 pipe through `tail`/`head` (mostly `2>&1 | tail -N` after pytest/ruff); 461 are hand-chained batches; 370 export `PYTHONPATH=.`/`DANDY_SETTINGS_MODULE`; 335 override `timeout_seconds` (120/180/300 dominate; tool default is 30).
- Shell vs tools: 653 shell `grep` vs 249 `search_files`; 382 shell `git` (log/show/stash/check-ignore) vs 15 `git_status`/28 `git_diff`; 159 `sed -n 'a,bp'` + 105 `cat` (batched reads) despite `read_file` range support; ~20 multi-file `sed -i` rename loops; ~70 background-job babysitting (`nohup`, `sleep`+`tail` polling, `pgrep`/`kill`).
- `dandy/shared/subprocess.py::run_subprocess` caps combined output with head-preserving `truncate_output` (`dandy/shared/utils.py`, `OUTPUT_CHARACTER_LIMIT = 8000`) — failures at the end of long output are cut off, which is why the agent pipes through `tail`.
- `truncate_output` has 8 call sites (subprocess, read/list/search tools, `ToolService` result cap, agent error traceback) — behavior change must not leak beyond subprocess output.
- `SearchFilesTool.handle(query, path, use_regex)` returns raw matched lines only — no glob filter, context, count, or negate (`dandy/application/agent/intelligence/tools/file/search_tool.py`).
- Git tools: only `GitStatusTool` and `GitDiffTool` in `.../tools/git/`; `GIT_TOOLS` exported from `.../tools/__init__.py`; `AGENT_TOOLS = CODE_EDITING + SEARCH + COMMAND + GIT + CLOCK` there.
- `ReadFileTool.handle(file_path, start_line, end_line)` — single path only; `ListDirectoryTool` has no recursive/line-count mode.
- `RunCommandTool` (command_tool.py): blocking, `timeout_seconds = 30`, `use_shell = True`, `working_directory = session.project_base_path`, kills on `stop_signal`.
- `justfile` encodes the canonical test/lint/docs commands (exports PYTHONPATH + DANDY_SETTINGS_MODULE, picks `.venv/bin/python`); CI splits hermetic vs live (`DANDY_SETTINGS_MODULE=tests.dandy_settings`, `AI_API_KEY=placeholder`).
- CLI file-change sections key off `FILE_TOOL_ACTIONS` in `dandy/interfaces/cli/cli.py` (`write_file`/`edit_file`/`delete_file`/`create_directory`) — a new file-mutating tool must register there to show up.
- House style: one tool per file under `.../tools/<family>/`, family `__init__.py` exports a `<FAMILY>_TOOLS` list; every `handle()` returns a string and never raises (uses the `@tool_error` decorator); tests in `tests/application/agent/intelligence/tools/` (`unittest.TestCase`, hermetic); docs pages in `docs/user_guide/`, member lists in `docs/reference/`, `docs/changelog/v3.md`, and AGENTS.md all must be updated; `just lint-imports` + `ruff check`/`format` are gates.
- Pre-existing uncommitted work: an in-progress browser tool (modified `paths.py`, several file tools, `?? tools/browser/`, a separate backplan doc). This plan touches `tools/__init__.py`, `cli.py` `FILE_TOOL_ACTIONS`, and docs — edits must be surgical to avoid clobbering that work.
- User decision (confirmed): the test-runner ships as a **generic library tool** that auto-discovers the project's test command (justfile / pyproject detection), not a Dandy-specific hardcoded command and not a skill.

## Plan

1. Head+tail truncation for subprocess output
   - Add `truncate_output_keep_ends(text, limit, head_fraction=0.4)` (or a `mode` parameter) beside `truncate_output` in `dandy/shared/utils.py`: keep the first and last portions with a `... (N characters omitted) ...` marker on its own line; use it **only** in `dandy/shared/subprocess.py` (`run_subprocess`), leaving the other 8 `truncate_output` call sites untouched. Add an omission line to the marker so the agent knows how much fell off.
   - Done when: new unit tests in `tests/shared/test_utils.py` (fits-unchanged, cut-keeps-first-and-last-lines, marker shows omitted count, no mid-line split) and `tests/shared/test_subprocess.py` assert long-output results contain both the first line and the final lines; existing subprocess tests pass unmodified.

2. `search_files` grep parity
   - Extend `SearchFilesTool.handle` with `include: str = ''` (fnmatch glob on file name/relative path), `context_lines: int = 0` (lines before/after each match, `--` separators between groups), `count: bool = False` (per-file match counts, grep `-c` shape), `files_only: bool = False` (just matching paths), and `invert: bool = False` (lines NOT matching, like `grep -v`, only within `path`-scoped file selection). Truncation and `_MAX_LINE_CHARACTERS` behavior preserved; `action_output` reflects the new modes.
   - Done when: `tests/application/agent/intelligence/tools/test_file_tools.py` covers each mode (glob filters `.py` only, context windows correct around matches, count totals equal manual counts, invert returns non-matching lines, combinations don't crash), and every shell-grep pattern catalogued in Current State is expressible (verified by tests mirroring the real shapes: `grep -rn 'x' dandy/ --include='*.py'`, `grep -n 'def a\|class b' file`, `grep -c`, `grep -v`).

3. `git_log` and `git_show` read-only tools
   - New `.../tools/git/git_log_tool.py` (`git_log(limit=25, path='', oneline=True, since='')`) and `git_show_tool.py` (`git_show(revision='', file_path='')` — bare `HEAD`-style revisions only; refuses anything in a mutating verb set; runs via `self.run_subprocess` with `use_shell=False`, working directory = `session.project_base_path` like the sibling git tools). Add to `GIT_TOOLS`, export both classes from `.../tools/__init__.py`.
   - Done when: unit tests (fake `run_subprocess`) assert argv shape and read-only refusal, mocked-`request_to_response` integration unchanged, and `GIT_TOOLS` membership test passes.

4. Generic `run_tests` tool with test-command auto-discovery
   - New `.../tools/testing/run_tests_tool.py`: `handle(target='', command='', timeout_seconds=300)`. Discovery order: explicit `command` argument > an explicit project setting (`TEST_COMMANDS: dict[str, str]` in settings, keyed `test`/`lint`/`docs`, default `{}` in `default_settings.py`) > parse the project's `justfile` for a `test` recipe (falling back to justfile's `lint`/`docs` recipes by name when `preset='lint'`/`'docs'` is passed) > `pytest` detected via `pyproject.toml`/`pytest.ini`/`tests/` dir > `npm test` via `package.json`. Runs through the subprocess primitive with the resolved command, applies the step-1 head+tail cap, and when the run fails, also returns the condensed failure list (test ids + last lines per FAILED/FAIL block) so no `| tail` is needed. `action_output` shows the resolved command. Class attr `timeout_seconds = 300`. Register in a new `TESTING_TOOLS` list joined into `AGENT_TOOLS`.
   - Done when: discovery unit tests on temp-dir fake projects (justfile wins, pyproject-next, npm-last, explicit command and settings override everything, nothing-found returns a helpful error string) and a mocked subprocess test asserting the condensed-failure output shape; `AGENT_TOOLS` membership test.

5. `search_and_replace` with dry-run first
   - New `.../tools/file/replace_tool.py` (`SearchAndReplaceTool`): `handle(query, replacement, include='*', dry_run=True)`. Dry run (default) reports per-file match counts + total, no writes; `dry_run=False` applies, reporting per-file replacement counts. Skips the shared excluded directories (import the exclusion set from the search tool or move it to a shared constant), respects the 1 MB file-size guard, never touches binary files (decode-fail = skip, reported). `can_mutate_state = True`; add `'search_and_replace': ('file_path', ...)` — not directly, since it has no single path param: instead give the CLI file-change sections a hook by listing the changed paths in the tool result and register the tool in `FILE_TOOL_ACTIONS` with a sentinel the collector expands (design detail settled at implementation; fallback is skipping file-section reporting for this tool and saying so).
   - Done when: tests on a temp tree prove dry-run leaves files untouched, apply replaces exactly the counted matches, include-glob scopes changes, binary and excluded dirs are skipped with a report line, and the multi-file rename shape from the session mining (repo-wide symbol rename) is one dry-run + one apply call.

6. Multi-path `read_file` + line counts
   - `ReadFileTool.handle(file_path='', file_paths='', ...)` where `file_paths` is a comma-separated list rendered as one result with `--- <path> ---` section headers and per-file truncation; plus `count_lines: bool = False` returning `path: N lines` per file (the `wc -l` replacement). Keep single-path behavior byte-identical (the current signature stays valid). Extend `action_output` accordingly.
   - Done when: tests prove single-path output is unchanged, batched output has per-file headers and per-file truncation markers, unknown paths in a batch report their own error line without aborting the batch, and `count_lines` matches `len(read().splitlines())`.

7. Background jobs for `run_command`
   - `run_command` gains `background: bool = False`: when set, spawn via a new job manager (module-level registry in `dandy/shared/jobs.py`, mirroring the `stop_signal`/singleton-free process-global pattern already used), return a job id line immediately; the job's stdout/stderr go to a temp log file as it runs. New tools `job_output(job_id, tail_lines=50)` (returns the tail plus a running/exited line with exit code when done) and `kill_job(job_id)`. Job registry: newest-20 cap, dead-job reap on access, killed on `stop_signal` set at spawn time. Also raise `RunCommandTool.timeout_seconds` default from 30 to 120 (335 calls overrode it; 120 was the modal value).
   - Done when: hermetic tests spawn a real short-lived shell job (`sleep 0.2; echo done`), poll `job_output` until it reports the exit code, kill a `sleep 30`, and assert stop-signal kills running jobs; registry cap test; `run_command background=False` behavior unchanged.

8. Wire-up, docs, and gates
   - Update: `.../tools/__init__.py` exports/lists, `docs/user_guide/coding_agent.md` (and `agent.md`) tool descriptions, `docs/reference/*.md` mkdocstrings member lists for the new tool classes, `docs/changelog/v3.md`, AGENTS.md toolset paragraph, and the `CodingBot`/`InitBot` prompt tool guidance if it enumerates tools. Run `ruff check .`, `ruff format --check .`, `just lint-imports`, `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m pytest tests -q`, `.venv/bin/python -m mkdocs build --strict`.
   - Done when: all five commands pass with zero errors and the diff contains no edits to the pre-existing browser-tool WIP files beyond what those files' own work requires.

## Completion Test

1. `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m pytest tests -q` → all pass (new tool suites included).
2. `ruff check . && ruff format --check .` → clean; `just lint-imports` → contracts kept; `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m mkdocs build --strict` → success.
3. Behavioral smoke: a hermetic tool-loop test (mocked `request_to_response` returning scripted tool calls) drives one `CliAgent.turn` that: reads two files in one `read_file`, dry-runs then applies a `search_and_replace`, runs `run_tests` on a temp fake project via justfile discovery, checks `git_log`, and starts/polls a background job — asserting each step's result text, i.e. seven former shell rituals completed in structured calls.
4. Manual vision smoke (optional, needs live creds): `dandy "run the tests and tell me what fails"` in a scratch project with a justfile — the story shows `Running Tests` via the new tool, not `Running Command: grep ...`.

## Deviations
1. search_and_replace file-change reporting skipped
    - What: the CLI file-change sections do not list paths touched by `search_and_replace`; the tool was added to `CODE_EDITING_TOOLS` only.
    - Why: the `tool_call_callback` receives only (name, validated arguments) — never the result — so the changed-path list is unknowable at the hook without changing the callback contract across the tool loop; the plan pre-authorized this fallback ("skipping file-section reporting for this tool and saying so").
2. Background stop-signal handling lives in the copier thread, not the registry
    - What: `BackgroundJob._copy_output` polls the shared `stop_signal` per read chunk and kills the process from the copier thread when it fires.
    - Why: the copier is the only thread that watches the job after `run_command` returns, so it is the only place a stop during a background job can be observed; equivalent to the plan's "killed on stop_signal set at spawn time", corrected to "while it runs".
3. Completion-test item 4 (live-creds vision smoke) not run
    - What: the manual `dandy "run the tests..."` desktop smoke was skipped.
    - Why: needs real LLM credentials, which are not exported in this session; the hermetic seven-ritual tool-loop smoke (item 3, `tests/application/agent/cli/test_shell_ritual_smoke.py`) ran and passed instead.

god
