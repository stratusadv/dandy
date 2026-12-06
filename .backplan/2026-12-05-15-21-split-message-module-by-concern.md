# Split message.py by concern

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-05-15-21

## Goal (assumed, headless — derived from PROJECT_CHANGES.md Critical item)

`dandy/domain/message/message.py` (423 lines) stops having three reasons to
change: the wire content-part value objects, the `Message` value object, and the
`MessageHistory` accumulation concern become separate modules, with every import
site and the public API surface updated together.

## End State

`dandy/domain/message/` holds `content.py` (ImageUrl/InputAudio/MessageContent),
`message.py` (Message only), and `history.py` (MessageHistory only), no file over
~200 lines, no import of `MessageHistory` from `dandy.domain.message.message`
remains in `dandy/` or `tests/`, the docs member lists resolve against the new
paths under `mkdocs build --strict`, and the full suite matches the 15-failure
pre-existing baseline.

## Observable Concern

`MessageHistory` is re-exported from the dandy root and imported by ~26 modules;
a missed import site or a stale `::: dandy.domain.message.message.MessageHistory`
mkdocstrings directive is exactly the failure the strict docs build and
`just lint-imports` catch — both must run, not just the tests.

## Current State

- `dandy/domain/message/message.py` (423 lines) contains, in order:
  `ImageUrl`/`InputAudio`/`MessageContent` (lines 37–134, the wire content-part
  vocabulary), `Message` (135–318), `MessageHistory` (319–423).
- Wire canonicalization already lives elsewhere: `dandy/domain/tool/arguments.py`
  owns `canonical_tool_calls`; `Message.canonicalize_tool_calls` and
  `MessageHistory.canonicalize_tool_calls` are thin methods that stay with their
  classes.
- Sibling modules already exist in the package: `compaction.py` (272), `media.py`
  (155), empty `__init__.py`. Package style: importers use the full module path
  (`from dandy.domain.message.compaction import ...`), never `__init__` façades.
- Import sites (verified): 11 files import `MessageHistory` alone from
  `dandy.domain.message.message`, 8 import `Message, MessageHistory`, plus
  single-symbol sites — every one lands on `history.py` and/or `message.py`.
- Root export: `dandy/__init__.py:19` imports `MessageHistory` from
  `dandy.domain.message.message` — becomes `history`.
- Docs: `docs/reference/domain.md` renders `::: dandy.domain.message.message.Message`
  (line 143, with member list) and `::: dandy.domain.message.message.MessageHistory`
  (line 158, with member list); prose at line 140 names both classes.
- `docs/domain_model/`, `docs/architecture/`, `docs/changelog/v3.md` cite
  `dandy/domain/message/message.py` paths in prose.
- Pre-existing baseline: 15 failing tests (`/tmp/base_fails.txt`), one of them in
  `tests/domain/message/`-adjacent code; must not change either way.

## Plan

1. Carve out the content parts
   - New `dandy/domain/message/content.py` with `ImageUrl`, `InputAudio`,
     `MessageContent` and only their imports; `message.py` imports them.
   - Done when `python -c "from dandy.domain.message.content import MessageContent"`
     works and `message.py` no longer defines them.
2. Move MessageHistory to its own module
   - New `dandy/domain/message/history.py` holding `MessageHistory` (it imports
     `Message` from `message.py`); `message.py` keeps `Message` only.
   - Done when each of the three modules parses and no class is defined twice.
3. Update every import site
   - `dandy/__init__.py`, the ~26 `dandy/` importers (connector/request/retry,
     tool service, agent, compaction, recorder, http intel, cli), and the test
     importers — `MessageHistory` sites move to `history`, `MessageContent` sites
     to `content`.
   - Done when `grep -rn "domain.message.message import" dandy tests` shows only
     `Message`/`MessageHistory`-correct paths and no `MessageHistory` from
     `message`.
4. Move the docs with the API
   - `docs/reference/domain.md` mkdocstrings paths and member lists, prose path
     citations in `docs/domain_model/tactical.md` / `docs/user_guide` that name
     `message.py`, plus a `docs/changelog/v3.md` entry.
   - Done when `just docs-tests` builds clean under `--strict`.
5. Gate check
   - `ruff check`, `ruff format --check`, `just lint-imports`, full suite.
   - Done when ruff is green, 6 contracts kept, and failures equal the baseline
     (`/tmp/base_fails.txt`).

## Completion Test

```bash
wc -l dandy/domain/message/*.py
grep -rn "domain.message.message import MessageHistory" dandy tests || echo HISTORY_PATH_CLEAN
ruff check dandy tests && ruff format --check dandy tests
just lint-imports | tail -1
just docs-tests 2>&1 | tail -2
AI_API_KEY= PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m pytest tests -q -n auto 2>&1 | tee /tmp/split_fails_run.txt
grep FAILED /tmp/split_fails_run.txt | sort | diff /tmp/base_fails.txt - && echo SAME_AS_BASELINE
```

Expected: three focused modules, `HISTORY_PATH_CLEAN`, green gates,
`SAME_AS_BASELINE`.

## Deviations

none yet
