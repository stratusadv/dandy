# Finish the UNFINISHED_TASK audit's still-open work

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-02-22-50

## End State

`python -m pytest tests -q` (hermetic) reports zero failures, and each still-open
audit defect has a fix plus a hermetic test: `.dandy/skills/` files are no longer
git-ignored; `dandy "/path/file.py has a bug"` runs the agent instead of printing
"Unknown command"; the invalid-tool-arguments path runs the guard chain and the
recorder; an errored/stopped `Agent.turn` quarantines the incomplete tool round
so the next turn never sends dangling `tool_calls`; `Agent.load_session` restores
passive-skill activations; the `AGENT_MAX_TOOL_ROUNDS_DEFAULT` comment matches
the constant; `blessed` is pinned to a release that ships `dec_modes`.

## Observable Concern

The audit report is largely stale — most of its ~40 items are already fixed in
the uncommitted tree — so the pitfall is re-fixing "bugs" that are gone (or
"fixing" code back toward the report) and thereby regressing the working tree;
every item below was re-verified against the current files, and the completion
test is the suite itself, not the report's claims.

## Current State

- Branch `v3/base` @ `2934113` with 154 modified files (+5,863 / −1,530) uncommitted — the report cites an older snapshot (125 files, +4,074/−1,271).
- Hermetic pytest: **2 failed, 1693 passed, 29 skipped** — both in `tests/application/diligence/test_diligence_hermetic.py`, asserting the old post-handler stop-word behavior that the working tree deliberately moved to `pre_handler` (`dandy/application/diligence/service.py`), and `LlmService.reset()` now calls `self.diligence.reset()` (test names themselves match the NEW behavior but their bodies still encode the OLD expectations).
- `.gitignore` probe: `git check-ignore` confirms `.dandy/skills/*/SKILL.md` is ignored by the trailing `.dandy/` line, defeating `!.dandy/skills/`.
- One-shot: `main._dispatch_one_shot` → `cli.process_user_input` → `startswith('/')` → `process_command` → "Unknown command", exit 0 (`dandy/interfaces/cli/cli.py:113`).
- `AGENT_MAX_TOOL_ROUNDS_DEFAULT = None` with a comment claiming "this many tool rounds" = 200 (`dandy/application/agent/agent.py:52-58`).
- `ToolService._process_tool_call` `ValidationError` branch returns without `guard_chain.on_tool_call` / `recorder_add_tool_result_event`, unlike the unknown-tool branch which does both (`dandy/application/tool/service.py:269-287`).
- `drop_incomplete_tool_round` is called only from `Agent.save_session` (`agent.py:424`); `turn()`'s except paths record outcomes only.
- `Agent.load_session` calls `self.bot.reset()` → `LlmService.reset()` → `skills.reset()` clears `_activated` (`skill/service.py:112`).
- `pyproject.toml`: `blessed>=1.21.0`; `tui.py` imports `blessed.dec_modes.DecModeResponse` and `term._dec_mode_cache` (present in installed 1.52.0).
- House style: `unittest.TestCase` hermetic tests, mocks at `HttpConnector.request_to_response`, fakes under `intelligence/`, single quotes, no comments unless explaining why.

## Plan

1. Repair the two failing diligence tests
   - Update the two test bodies to the fixed pre-handler semantics: reset deactivates via `pre_handler.is_activated`, and the first outgoing request already carries stop-word-stripped text (`'big moon orbits earth.'`) while the system message carries 'Assume Stop Words'.
   - Done when `pytest tests/application/diligence -q` passes and the full suite has 0 failures.
2. Un-ignore `.dandy/skills/`
   - Remove the trailing `.dandy/` line from `.gitignore` (the leading `.dandy/*` + `*/.dandy/*` already ignore everything; the trailing directory pattern is what defeats the negation).
   - Done when `git check-ignore -v .dandy/skills/<probe>/SKILL.md` exits non-zero (not ignored) while `.dandy/dandy.json` stays ignored.
3. Route one-shot slash requests to the agent
   - In `DandyCli.process_user_input`, treat a leading `/` as a command only when the first word resolves through `commands.resolve` (or is `exit`); unknown slash words go to the agent. REPL "Unknown command" for *known-shape* typos is preserved by still printing the notice in the REPL path.
   - Done when a hermetic test shows `dandy "/path/file.py has a bug"` reaches `process_agent_input` and `/frobnicate` still reports unknown in the REPL path via an explicit call.
   - Note: the simplest behavior-preserving split is `process_user_input(user_input, allow_unknown_commands=True)`; one-shot passes False. Final shape decided at implementation to keep the registry as single source of truth.
4. Align the tool-rounds comment with the constant
   - Rewrite the comment above `AGENT_MAX_TOOL_ROUNDS_DEFAULT = None` to state the default is unlimited and that the guard chain (RepeatGuard/ContextPressureGuard) is what bounds degenerate loops (matches AGENTS.md).
   - Done when the comment describes the actual default.
5. Guard + record invalid-argument tool calls
   - Mirror the unknown-tool branch: recorder event + `guard_chain.on_tool_call(GuardEvent(tool_name=..., arguments={}, ...))` keyed on the name alone, appending guard notes to the validation feedback text.
   - Done when a hermetic test drives repeated invalid args and asserts the guard note appears in the tool message and the result is recorded.
6. Quarantine incomplete tool rounds at turn end
   - In `Agent.turn`'s stop/error paths, run `drop_incomplete_tool_round(self.history)` and store the dropped messages in `self.interrupted_round` (preserving any existing note), so a retry never replays dangling `tool_calls`; `save_session` keeps working unchanged (its drop becomes a no-op after quarantine).
   - Done when a hermetic test: turn raises mid-round → history ends at the last complete exchange, `interrupted_round` carries the dropped round, next turn proceeds.
7. Restore passive-skill activations on load_session
   - Public accessor on `SkillService` (`activated_names` property); `Agent.load_session` snapshots the names before `bot.reset()` and re-activates after. Update the `SkillService` member list in `docs/reference/application.md`.
   - Done when a hermetic test shows an activated passive skill's tools are still offered after save/load.
8. Pin blessed
   - `blessed>=1.52.0` in `pyproject.toml` (the verified release carrying `dec_modes`; conservative choice — report itself only requires the private API exist).
   - Done when `pyproject.toml` shows the floor.
9. Verify
   - Full hermetic pytest, `ruff check .` + `ruff format --check .`, `just lint-imports`, `git check-ignore` probe, plus the new tests.
   - Done when all pass with observed output.

## Completion Test

```bash
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -m pytest tests -q   # 0 failures
ruff check . && ruff format --check .
lint-imports
mkdir -p .dandy/skills/_probe && touch .dandy/skills/_probe/SKILL.md
git check-ignore .dandy/skills/_probe/SKILL.md; echo "ignored? rc=$?"   # rc != 0 (NOT ignored)
git check-ignore .dandy/dandy.json  # still ignored
rm -rf .dandy/skills/_probe
```

## Deviations
1. Skill-activation restore reads from the session snapshot, not the live registry
    - What: Instead of snapshotting `activated_names` before `bot.reset()` inside `load_session`, `AgentSession` gained an `activated_skills` field: `save_session` records the names and `load_session` calls `SkillService.restore_activated(session.activated_skills)` after the reset.
    - Why: The pre-reset registry is always empty in the real flow (a fresh agent resumes a session), so the plan's version could only ever restore nothing; the names have to travel with the snapshot to survive save/load across processes.
2. Blessed floor set to 1.25.0, not 1.52.0
    - What: `pyproject.toml` pins `blessed>=1.25.0`.
    - Why: Verified against PyPI wheels — `blessed/dec_modes.py` first ships in 1.25.0 (absent in 1.21.0), so 1.25.0 is the true requirement; pinning 1.52.0 would exclude working older releases for no reason.
3. One-shot `/exit` keeps its old routing
    - What: The one-shot command gate also treats the literal word `exit` as a command (as before the fix), not only registry-resolvable words.
    - Why: Preserves the exact pre-existing one-shot behavior for `/exit`; the word is not in `CLI_COMMANDS` (only the REPL `process_command` special-cases it).
4. Changelog and AGENTS.md updated alongside the code fixes
    - What: New `v3.0.0a10` Fixes entries in `docs/changelog/v3.md` and synced sentences in `AGENTS.md` (guard-chain/invalid-args, session quarantine on turn failure, `activated_skills`, one-shot slash routing).
    - Why: The repo's documentation rule requires public-behavior changes to be reflected in docs and AGENTS.md; `mkdocs build --strict` passes with the changes.
5. Truncation-limit test breakage fixed outside this plan mid-execution
    - What: An intermediate full-suite run surfaced 6 failures in `tests/shared/test_subprocess.py` and `tests/application/tool/test_service.py` caused by `OUTPUT_CHARACTER_LIMIT` being raised from 8000 to 20000 in `dandy/shared/utils.py` while those tests still hard-coded 8000. The constant's comment and the affected tests were rescaled to reference `OUTPUT_CHARACTER_LIMIT` in the working tree during the session (edits not authored by this plan); they were left intact rather than rewritten, and the final suite verifies the combined result.
    - Why: The concurrent edits resolved exactly the failures observed, were already consistent with house style (assertions derived from the constant), and touching them in parallel would have collided.
