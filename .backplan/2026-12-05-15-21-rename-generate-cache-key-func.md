# Rename generate_cache_key func parameter

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-05-15-21

## Goal (assumed, headless — derived from PROJECT_CHANGES.md Critical item)

Rename the `func` parameter of `generate_cache_key` to a full-word name per the
binding "verbose preferred" naming rule, and move the public API surface
(docs member lists + changelog) with it.

## End State

`inspect.signature(dandy.generate_cache_key)` and
`inspect.signature(Dandy.generate_cache_key)` report
`(decorated_function, *args, **kwargs)`, no `func` identifier remains in
`dandy/infrastructure/cache/key.py`, the docs describe the renamed parameter,
`docs/changelog/v3.md` records the rename, and the suite still matches the
15-failure pre-existing baseline.

## Observable Concern

`generate_cache_key` is root-exported (`dandy.generate_cache_key` and the
`Dandy` namespace), so a keyword caller outside this repo (`func=`) breaks
silently — the repo has no such caller today, verified by grep, but the
changelog entry is what tells the world.

## Current State

- `dandy/infrastructure/cache/key.py:35` — `def generate_cache_key(func: object, *args, **kwargs)`;
  `func.__module__` / `func.__qualname__` are the only uses inside.
- Callers (verified): `dandy/infrastructure/cache/decorators.py:15` (positional),
  `tests/infrastructure/cache/test_cache_hashing.py` (positional),
  `tests/infrastructure/cache/test_cache.py` (positional). No keyword call site anywhere.
- Root export: `dandy/__init__.py:8` import, `:57` `__all__`, `:98` the `Dandy`
  namespace rebinding. `tests/test_dandy.py:30` pins the name in `__all__`.
- Docs naming it: `docs/reference/infrastructure.md:100` (mkdocstrings member
  list — the member *name* is unchanged, so the directive stays valid),
  `docs/user_guide/caching.md:38`, `docs/domain_model/tactical.md:60`.
- The Major-tier sibling rename is already done: `cache_decorator_function`'s
  parameter is `decorated_function` now, so this rename matches the neighbor.
- House style: parameter renames elsewhere in this pass used `decorated_function`
  (the cache/recorder decorators) — reuse that name rather than invent one.
- Pre-existing baseline: 15 failing tests (`/tmp/base_fails.txt`), none in cache.

## Plan

1. Rename the parameter
   - `func` → `decorated_function` in the signature and its two attribute reads in
     `dandy/infrastructure/cache/key.py`.
   - Done when `grep -n "func" dandy/infrastructure/cache/key.py` shows only the
     `decorated_function`/`_update_length_prefixed` spellings.
2. Prove the public surface
   - Run the signature check plus the cache suite.
   - Done when the printed parameters are `['decorated_function', 'args', 'kwargs']`
     for both `dandy.generate_cache_key` and `Dandy.generate_cache_key`, and
     `tests/infrastructure/cache` passes.
3. Move the docs with the API
   - `docs/user_guide/caching.md` and `docs/domain_model/tactical.md` wording that
     implies the parameter, and a `docs/changelog/v3.md` entry for the rename.
   - Done when `just docs-tests` builds clean under `--strict`.
4. Gate check
   - `ruff check dandy tests`, `ruff format --check dandy tests`, `just lint-imports`,
     targeted cache tests.
   - Done when all are green.

## Completion Test

```bash
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -c "
import inspect, dandy
from dandy import Dandy
print(list(inspect.signature(dandy.generate_cache_key).parameters))
print(list(inspect.signature(Dandy.generate_cache_key).parameters))
"
grep -rn "\bfunc\b" dandy/infrastructure/cache/key.py || echo NO_FUNC_LEFT
ruff check dandy tests && ruff format --check dandy tests && just lint-imports | tail -1
AI_API_KEY= PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m pytest tests/infrastructure/cache tests/test_dandy.py -q
just docs-tests 2>&1 | tail -2
```

Expected: both signatures print `['decorated_function', 'args', 'kwargs']`,
`NO_FUNC_LEFT`, all checks green, cache + root-API tests pass, docs build clean.

## Deviations

none yet
