# Release-readiness pass for v3.0.0 (pre-tag list 1–4 + changelog collapse)

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Approved
- Date: 2026-12-05-22-16

## Goal (assumed from the review, confirmed by the user's "do 1 2 3 and 4")

Make the working tree release-ready for the 3.0.0 GA: reconcile the trackers and
metadata, add the typing/version/dependency hygiene, move `mcp` behind a
`dandy[mcp]` extra, and prove the claimed Python versions in CI — plus collapse
the whole v3 changelog into a single condensed v3.0.0 entry. The user tags and
publishes themselves (item 5 is theirs).

## End State

`just test`, the serial unittest runner, `ruff`, `lint-imports`, and
`mkdocs build --strict` all pass on Python 3.11–3.14; a clean venv installing
only the built wheel imports `dandy` without loading any `mcp`-subtree module
and `dandy -v` prints `Dandy 3.0.0`; a venv installing `.[mcp]` activates MCP
servers as before; `dandy/py.typed` ships in the wheel; `docs/changelog/v3.md`
has exactly one `## v3.0.0` section; TODOS.md, the 2026 roadmap, the pyproject
classifier, and the version constant all say the same thing.

## Observable Concern

The lazy hub seam is the risky move: registration connects `active: true`
servers while `LlmService.__post_init__` builds the bot, so the fake-hub test
seam must move from the `dandy.application.mcp.service.mcp_hub` module global to
a patchable `get_mcp_hub()` factory *before* bot construction — and a fresh
install without the extra must never touch `dandy.infrastructure.mcp` (which
imports the SDK at module level), including through `/mcp` and the banner's
connected-count path when servers are configured but the extra is absent.

## Current State (verified this session)

- `dandy/shared/constants.py` has `__VERSION__ = '3.0.0a10'`; the version is
  consumed by the CLI banner, `main.py -v`, the recorder HTML, and dynamic
  packaging metadata; `tests/interfaces/cli/test_main.py` asserts `-v` prints
  the constant (no literal to chase).
- `pyproject.toml`: classifier `Development Status :: 4 - Beta`; runtime deps
  `blessed>=1.25.0, mcp>=2.3.0, requests, pydantic, python-dotenv`; installed
  reality is pydantic 2.14.4 / requests 2.34.2 / dotenv 1.2.4; the mcp SDK
  itself requires `pydantic>=2.12`.
- `import dandy` adds 903 modules, ~240 from the mcp subtree, because
  `dandy.application.mcp.service` imports `dandy.infrastructure.mcp.hub` at
  module level and the root eagerly composes `LlmService` → `McpServiceMixin`.
  The SDK is imported by exactly three infrastructure modules
  (`hub.py`, `translate.py`, `transport.py`).
- `McpService.__post_init__` binds `self.hub = mcp_hub` (module global); tests
  patch that global (`dandy.application.mcp.service.mcp_hub`) in
  `tests/application/mcp/intelligence/bots.py` and
  `tests/interfaces/cli/test_cli_mcp.py`; `dandy/interfaces/cli/cli.py:400`
  reads `service.hub`. Registration (including `active: true` connects) happens
  inside `LlmService.__post_init__` → `McpService.register`, i.e. during bot
  construction.
- import-linter's application→infrastructure contract already ignores the exact
  edge `dandy.application.mcp.service -> dandy.infrastructure.mcp.hub`, so a
  function-level import keeps the contract green with no `ignore_imports` edit.
- `docs/changelog/v3.md` is 1548 lines: one `## Unreleased` section plus
  `## v3.0.0a2 … a10` (a3/a9 have no PyPI upload — churn); no other page links
  into its headings; mkdocs nav points at the file, not anchors.
- Trackers: TODOS.md leaves "Cache Compatible Prompting" and "MCP Support"
  unchecked (both demonstrably shipped: prompt-cache work is in the Unreleased
  section and pinned by tests; MCP shipped with `just mcp-smoke` passing this
  session). Roadmap 2026 claims a November beta (never cut) and marks December
  stable 📖. Docs and AGENTS.md carry `3.0.0a10` strings
  (`docs/getting_started/cli.md`, `docs/user_guide/cli_agent.md` banner sample,
  AGENTS.md header); installation.md claims "four packages" (five today, three
  after the extra move).
- CI runs Python 3.11 in every job while classifiers claim 3.11–3.14. Local
  interpreters available via uv: 3.11.14, 3.12.13, 3.13.15 (env), 3.14.4
  (system). Locally: pytest 1973 passed (~6s), unittest exit 0, coverage 93%,
  `just repl-smoke` passed live.
- No `dandy/py.typed`; package-data is `dandy = ["**/*.html"]`;
  `tests/test_dandy.py` pins `Dandy`'s public surface exactly (a root
  `__version__` name does not belong to the `Dandy` class, so the pin is safe).

## Plan

1. **Version bump + tracker reconciliation**
   - `__VERSION__ = '3.0.0'`; classifier → `5 - Production/Stable`; TODOS.md
     checks off Cache Compatible Prompting and MCP Support; roadmap 2026
     re-marked against the release (November beta → superseded, December stable
     → complete, unshipped items carried honestly); every `3.0.0a*` / pre-alpha
     string in `docs/` and `AGENTS.md` that describes the *current* version →
     `3.0.0` (historical alpha mentions in changelog/migration prose stay).
   - Done when: `grep -rn "3\.0\.0a\|pre-alpha" docs AGENTS.md README.md`
     matches only historical/relocated prose, and `dandy -v` prints `3.0.0`.
2. **Collapse the v3 changelog into one condensed v3.0.0 entry**
   - Rewrite `docs/changelog/v3.md`: a single `## v3.0.0` entry written from the
     whole v3 line (a1→a10 + Unreleased), final-state framing, deduped
     (things added then revised are described in their final shape;
     alpha-only churn that the final release does not contain is dropped);
     sections Features / Changes / Breaking (2.x compatibility) / Fixes, with
     the 2.x→3.0 breaking notes (import paths, exception taxonomy, `BaseTool`
     redesign, `AI_API_PORT`, tool-result cap) preserved and the link targets
     (user guide pages) intact. Steps 2–4's own changes (extra, py.typed,
     `__version__`, floors, CI matrix) get an entry line too.
   - Done when: the file has exactly one `## ` release heading and
     `mkdocs build --strict` is clean.
3. **Package hygiene: py.typed, root `__version__`, dependency floors**
   - Add empty `dandy/py.typed`; package-data gains `"py.typed"`;
     `dandy/__init__.py` re-exports `__version__` (from the constants module,
     not added to `__all__`/`Dandy` — `tests/test_dandy.py` pins the
     namespace, not the module). Floors: `pydantic>=2.12`, `requests>=2.32.0`,
     `python-dotenv>=1.0.0` (blessed/mcp floors already exist), each with a
     short constraint comment (dependencies are the product-documentation
     surface where this repo's comment rule allows it).
   - Done when: `from dandy import __version__` works, and the built wheel
     contains `dandy/py.typed`.
4. **`mcp` moves to a `dandy[mcp]` extra**
   - `pyproject.toml`: drop `mcp>=2.3.0` from `dependencies`, add
     `[project.optional-dependencies] mcp = ["mcp>=2.3.0"]`, and add `dandy[mcp]`
     needs to the `development` extra by listing `mcp>=2.3.0` there so
     `pip install -e .[development]` (CI, local) keeps the suite complete.
   - `dandy/application/mcp/service.py`: module-level `get_mcp_hub()` factory
     (function-level import of `dandy.infrastructure.mcp.hub`, the contract edge
     already allow-listed) raising a `DandyConfigurationError` naming
     `pip install dandy[mcp]` when the SDK is absent; `McpService` resolves the
     hub lazily through it (`_hub` cached on first use, `hub` property),
     mirroring the `get_mcp_servers` patch-seam idiom. Hub-touching surfaces
     (`connected_names`, `status_lines`, `close`) treat a missing extra as a
     named failure state, and `activate()` already converts any hub exception
     into tool-result text, so the no-extra path answers instead of raising.
   - Tests: `tests/application/mcp/intelligence/bots.py` and
     `tests/interfaces/cli/test_cli_mcp.py` patch
     `dandy.application.mcp.service.get_mcp_hub` instead of the `mcp_hub`
     global; add a hermetic case that the factory raises the install-hint
     error when the SDK import fails, and that a configured-but-extra-less
     registry reports it through `activate`/`status_lines`.
   - Docs: installation.md's package-count claim corrected to the new truth +
     the `dandy[mcp]` extra documented there and in `docs/user_guide/mcp.md`;
     AGENTS.md's dependency paragraph updated.
   - Done when: the full suite passes with `mcp` installed; a scratch venv with
     only the wheel (no mcp) imports `dandy` with zero `mcp*` modules loaded,
     answers `/mcp`-style configuration without traceback; and `just mcp-smoke`
     still passes with the extra installed.
5. **CI proves the classifier: Python matrix on the hermetic job**
   - `run_tests.yml`: the `hermetic` job gains
     `strategy.matrix.python-version: ['3.11', '3.12', '3.13', '3.14']`
     (`fail-fast: false`, version in the job name and cache key); the other
     jobs stay 3.11. AGENTS.md's CI paragraph updated to match.
   - Before pushing this claim, run the hermetic commands locally in throwaway
     uv venvs on 3.12, 3.13, and 3.14; if any version fails for a real
     incompatibility, fix it or (deviation) drop that version from the matrix
     and the classifier instead of shipping a false claim.
   - Done when: pytest+unittest pass locally on 3.11/3.12/3.13/3.14 and the
     workflow YAML is valid.
6. **Full completion test**
   - Run everything in the Completion Test below and record real output.
   - Done when: every check below has observed-passing output quoted in the
     final report.

## Completion Test

```bash
just lint && just lint-imports                                   # clean, 6 contracts kept
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder \
  .venv/bin/python -m pytest tests -q -n auto                    # ~1973+ passed, 0 failed
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder \
  .venv/bin/python -m unittest discover -t . ./tests             # exit 0
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m pytest tests -q -n auto --cov=dandy --cov-fail-under=90   # >=90%
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings \
  .venv/bin/python -m mkdocs build --strict                      # clean
.venv/bin/python -m build --no-isolation && .venv/bin/twine check dist/*        # new 3.0.0 artifacts
# no-extra venv: import weight + CLI
uv venv --python 3.13 /tmp/nomcp && /tmp/nomcp venv pip install dist/dandy-3.0.0-py3-none-any.whl
python -c "import sys, dandy; assert not [m for m in sys.modules if m.startswith('mcp')]; print(dandy.__version__)"
python -m dandy.interfaces.cli.main -v          # prints Dandy 3.0.0
python -m dandy.interfaces.cli.main -h | grep mcp   # one-shot flags still advertised
# with-extra scratch venv: a configured stdio server reaches /mcp status without traceback
just mcp-smoke                                  # live end-to-end still passes
# matrix proof
uv venv --python 3.12 /tmp/v312 && ... pytest + unittest    (same for 3.13, 3.14)
grep -c '^## ' docs/changelog/v3.md              # 1
```

## Deviations

1. Dependency floors are measured higher than the plan assumed
   - What: floors landed at `pydantic>=2.12.3`, `requests>=2.32.3`, `blessed>=1.40.0` (plan assumed `pydantic>=2.12`, `requests>=2.32`, `blessed>=1.25`).
   - Why: verified against throwaway venvs pinned to the old floors — pydantic ≤2.12.2 drops the `FieldInfo` descriptions the Annotated parameter wiring relies on (schema tests fail), requests 2.31 lacks `exceptions.Retry`, and blessed 1.25–1.39 emit a character-set shift that breaks the inline editor's screen tests (they pass from 1.40.0). The whole suite passes at the new floors (1976 passed on 3.13 with floors installed).
2. `dandy/__init__.py` exposes `__version__` as an assignment (`__version__ = __VERSION__`) rather than a bare re-import
   - What: import-then-assign below `__all__`.
   - Why: a bare `from ... import __VERSION__` trips ruff F401/N811, and adding it to `__all__`/`Dandy` would break `tests/test_dandy.py`'s exact public-surface pin; the assignment gives `from dandy import __version__` with both rules and the pin satisfied.
3. The CLI's `run_mcp` connection check reads `service.connected_names` instead of `service.hub.is_connected`
   - What: `dandy/interfaces/cli/cli.py` no longer reaches through the service to the hub.
   - Why: `service.hub` now resolves through `get_mcp_hub()`, which raises without the extra; `connected_names` is the extra-safe surface and keeps a nameless activation failure a printed report instead of a traceback.
4. Python 3.11 needed one code fix the matrix was cut to find (and `typing-extensions` became a fifth runtime dependency)
   - What: `edit_file_tool.py`'s `FileEdit` TypedDict now imports `TypedDict`/`NotRequired` from `typing_extensions` instead of `typing`, and `typing-extensions>=4.16.0` joins `dependencies`.
   - Why: the local matrix run on 3.11 failed 26 tests — pydantic requires `typing_extensions.TypedDict` on Python < 3.12 (`typed-dict-version`), so `typing.TypedDict` in a tool's parameter schema broke `edit_file` there; `typing-extensions` was already a transitive dependency (pydantic requires >=4.16) and is now declared directly with that floor.
5. The `documentation-testing` CI job installs `.[documentation,mcp]`
   - What: was `.[documentation]`.
   - Why: mkdocstrings imports `dandy` at build time; `docs/reference/infrastructure.md` renders `dandy.infrastructure.mcp` symbols, and with `mcp` now an extra the docs job must install it explicitly.
6. `just mcp-smoke` needed one rerun (live model flake, not a regression)
   - What: first live run answered the resource question by calling the server's `read_note` tool ("the quick brown fox") instead of `mcp_read_resource` ("buy milk"), failing the grep; two consecutive reruns passed fully.
   - Why: the smoke script's assertion depends on which of the fixture server's similarly-described capabilities the live model picks; the seam code path itself behaved (activation, tools, session record, no stranded process).
7. The matrix found (and this pass fixed) an environment-sensitive screen test
   - What: `TestTuiCommandCompletionScreen.setUp` now pins `Terminal.width` to the MiniScreen's 80, the way `TestTuiMultiLineInput` and `TestTuiInlineEditingAndHistory` already pin theirs.
   - Why: the 3.14 xdist workers' environment carried `COLUMNS=188` (3.11/3.12/3.13 workers never did; the setter could not be located in blessed, pytest, xdist, or the stdlib), and this was the only screen class that never pinned the width — the suggestion-suppression rule measured against 188 while emulating an 80-wide screen, failing `test_tab_completion_stays_intact_when_the_bullet_renders_wide` deterministically there. With the pin the full matrix passes with or without `COLUMNS`/`LINES` exported.
8. The README's minimal `dandy.json` example gained `"port": 443`
   - What: the JSON example in `README.md` now shows the port key.
   - Why: measured — settings JSON written exactly as the old example (no `port`) dies with `Dandy failed: 'PORT'` on first run (pre-existing on 3.0.0a10 as well; `docs/getting_started/cli.md` already showed the key). The docs example is fixed, not config resolution, which is out of this pass's scope.
