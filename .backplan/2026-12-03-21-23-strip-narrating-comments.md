# Strip narrating comments from the whole project

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-03-21-23

## Goal (confirmed with the user)

Remove the comments that narrate what the code does, because stale comments become red
herrings. Keep the comments that record a non-obvious constraint or workaround — that is
already the repo's own stated rule in `AGENTS.md` ("comments are never tested... the only
tolerated comment is one recording a non-obvious constraint or workaround").

Scope confirmed: `dandy/`, `tests/`, `evals/` (source only), `scripts/`.
Ruff directives (`# noqa: ...`) are kept as-is.
Docstrings are kept, but ones that are stale or merely restate the signature are deleted.

## End State

`sh /tmp/count_comments.sh` prints a number well under 100 (versus 668 today),
`ruff check .` reports `All checks passed!`, `just test-serial` exits green,
`just lint-imports` reports 0 broken contracts, and `just docs-tests` builds
strict-clean — the project is comment-quiet with behavior provably unchanged.

## Observable Concern

Much of the TUI/terminal and LLM-connector commenting is *not* narration but post-mortems
of real terminal and provider misbehavior (bracketed-paste marker fragmentation, the
suggestion-line cursor choreography, the "system message must be first" provider
constraint, the `MessageHistory`-is-falsy merge guard, the deliberately absent 22-coins
prompt in `tests/application/bot/test_bot.py`) — a pattern-based strip would delete exactly
the knowledge the user wants kept, so every candidate is judged per-comment against an
explicit keep list rather than by regex.

## Current State

Verified facts (inspected, not remembered):

- Working tree: branch `v3/base`, one pre-existing modified file (`TODOS.md`) — unrelated,
  will not be touched.
- Comment occurrences (project source only, `# noqa` excluded): **668**
  - `dandy/`: 398 across 63 files — `shared/` 100, `application/` 109, `interfaces/` 102,
    `domain/` 49, `infrastructure/` 38
  - `tests/`: 254 across 47 files
  - `evals/harness`: 7, `evals/task`: 9, `evals/conftest.py`: 1
  - `scripts/`: 0
- Hotspots: `dandy/interfaces/cli/tui/input_keys.py` 33, `dandy/domain/tokens/estimate.py`
  29, `dandy/interfaces/cli/tui/story_progress.py` 26, `dandy/shared/constants.py` 23,
  `dandy/interfaces/cli/tui/tui.py` 23, `dandy/application/agent/attachments.py` 23,
  `dandy/shared/settings/default_settings.py` 21,
  `dandy/application/agent/intelligence/tools/web/extract.py` 20,
  `dandy/application/tool/service.py` 17, `tests/interfaces/cli/test_printer.py` 43,
  `tests/interfaces/cli/test_tui.py` 27, `tests/application/tool/test_service.py` 25.
- Commented-out code must go, not be kept: `tests/application/bot/test_bot_vision.py:39-58`
  (a disabled test body). The commented *absence* note for the LLM-freeze prompt in
  `tests/application/bot/test_bot.py` is a constraint record and stays.
- Ruff/type directives in scope: 44 (`PLC0415` x11, `ARG002` x10, `E402` x5, `S602` x2,
  `S105` x2, `PLR0912` x2, `E501` x2, `type: ignore` x2, singles elsewhere) — kept verbatim.
- Docstrings: 370 blocks in `dandy/`, 29 in `tests/`, 24 in `evals/task`, 3 in
  `evals/harness`, 2 in `scripts/`. Two consumers depend on them at runtime/docs time:
  `dandy/domain/skill/skill.py:89` (skill-method tool descriptions come from the method
  docstring — load-bearing), and mkdocstrings renders `dandy/` docstrings into
  `docs/reference/*.md` under `mkdocs build --strict`.
- House style the change follows: `ruff.toml` selects `ALL` with an ignore list, single
  quotes; tests are `unittest.TestCase` runnable by both pytest and
  `python -m unittest discover`; the docs build imports `dandy` via
  `DANDY_SETTINGS_MODULE=tests.dandy_settings`.
- `evals/runs/**` is gitignored recorded-eval output holding copies of workdir tests —
  out of scope (not project source).

## Plan

1. Inventory every comment with its context
   - Extend the counting script into a listing that prints each `#` occurrence with
     `file:line` and text (noqa directives filtered), grouped by file, so triage reads one
     complete list instead of grepping file by file.
   - Done when: the listing contains 668 entries including `evals/` files.
2. Triage into a keep list, layer by layer
   - Judge each comment against one question: does it record a constraint, workaround, or
     verified external behavior the code cannot say? Everything else (narration, restated
     names, section banners, flavor text, commented-out code) is removed. Over-long
     keepers are condensed to at most two lines. The keep list is written to
     `.backplan/keep-comments.md` as the review artifact.
   - Done when: all 668 entries are classified and the keep list names each survivor with
     file:line and the constraint it records.
3. Strip `dandy/shared/` and `dandy/domain/`
   - Targeted `edit_file` replacements only (never a regex sweep, so a `#` inside a string
     literal can never be hit). Then `ruff check dandy`, `ruff format --check dandy`, and
     `pytest tests/shared tests/domain -q`.
   - Done when: residue in both dirs is only keepers and those tests pass.
4. Strip `dandy/application/` and `dandy/infrastructure/`
   - Same procedure; the connector, tool-service, diligence, and http code is where the
     constraint comments concentrate, so each deletion is checked against the keep list.
     Tests: `pytest tests/application tests/infrastructure -q`.
   - Done when: residue is only keepers and those tests pass.
5. Strip `dandy/interfaces/`
   - Highest-risk file set (`input_keys.py`, `tui.py`, `story_progress.py`,
     `input_buffer.py`); keep-list entries there are terminal-behavior workarounds,
     condensed rather than deleted. Tests: `pytest tests/interfaces -q`, including the
     VT-emulator screen regressions in `tests/interfaces/cli/test_tui.py`.
   - Done when: residue is only keepers and `tests/interfaces` passes.
6. Strip `tests/`, `evals/` source, and `scripts/`
   - Delete narration and the commented-out test body in `test_bot_vision.py`; keep the
     LLM-freeze record in `test_bot.py` and notes explaining why a test asserts what it
     asserts (the `deepcopy` per-round-snapshot note in the skill tool-loop tests, the
     `-t .` discovery note). Tests: `just test-serial`.
   - Done when: `just test-serial` exits green.
7. Prune signature-restating and stale docstrings
   - In `dandy/`, only for symbols not rendered by a `docs/reference/*.md` member list and
     never for a skill-method docstring (`skill.py:89` reads those); in `tests/`, `evals/`,
     `scripts/` where the docstring adds nothing the test name does not already say.
     Stale docstrings that contradict the code are condensed to one accurate line or
     removed.
   - Done when: `just docs-tests` builds strict-clean and `just test-serial` is green.
8. Close out
   - Run the completion test, review `git diff --stat` and skim `git diff` for accidental
     string/line damage, re-run the comment count, and report before/after numbers with the
     keep list. Nothing is committed.
   - Done when: the completion test output is quoted in the final report.

## Completion Test

```bash
cd /home/nathanj/PycharmProjects/dandy
sh /tmp/count_comments.sh        # 668 before; lands at/below the keep-list size
ruff check .                     # All checks passed!
just lint-imports                # 0 broken contracts
just test-serial                 # suite green
just docs-tests                  # mkdocs build --strict clean
```

Smoke check for the riskiest area instead of a vision smoke: `pytest
tests/interfaces/cli/test_tui.py -q` — the VT-emulator screen regressions are the real
guard for the TUI comment surgery.

## Deviations

1. Steps 3-6 executed as one scripted pass instead of four manual `edit_file` layers
    - What: triage encoded as a KEEP map in `.backplan/strip_comments.py`, driven by
      `tokenize` (comment tokens only, so a `#` inside a string literal can never be
      touched); full-tree applied in one run, then a formatting fixup.
    - Why: 668 occurrences across ~100 files made per-edit hand edits error-prone and
      slow; the token-based script is auditable (the KEEP map is the keep list) and
      provably comment-only.
2. `dandy/shared/settings/default_settings.py` comments kept wholesale
    - What: the file's per-setting comments survived the strip untouched.
    - Why: it is a user-facing template copied into user projects by
      `check_or_create_settings`; those comments are product documentation, not code
      narration (keep-list rule addition, recorded before execution).
3. Docstring pass (step 7) found almost nothing to prune
    - What: scanned all docstrings for signature-restating or stale text; removed/rewrote
      exactly one (`BaseServiceMixin.reset`), whose "Cannot use NotImplementedError do to
      call chain" misstated the reason the method is abstract.
    - Why: a similarity scan (difflib against symbol names) plus a stale-reference scan
      (old pre-v3 import paths, removed action system) found no other restating or
      contradicted docstring; skill-method docstrings and mkdocstrings-rendered API
      docstrings were left intact by rule.
4. Baseline re-measured from 668 to 654
    - What: the grep-based 668 double-counted 14 `#` characters inside string literals;
      the tokenize-based `.backplan/comment_inventory.py` counts 654 real comments.
    - Why: `tokenize` cannot see a `#` in a string; the stricter number replaced the
      looser one as the before/after metric.
5. End-state count landed at 363, not "well under 100"
    - What: 654 -> 363 comments (291 removed, ~45%).
    - Why: the original "<100" estimate predated the triage. The keep rule genuinely
      preserves ~360 comments: `default_settings.py` is a user-facing template (21),
      the bracketed-paste/TUI workaround corpus is exactly the "verified external
      behavior" category (input_keys 33, story_progress 21, tui 16), and the token
      estimator's calibration provenance is fitted-data evidence (16). Cutting into
      those would delete the knowledge the user asked to keep, not the red herrings.
