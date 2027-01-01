# Project Hygiene

## Purpose, scope & governance

This document is the canonical structural and code-hygiene rulebook for the
entire Dandy monorepo — **both** `core/dandy/` and `ide/dandy_ide/` (including
internal harnesses such as `visual_matrix/`).

- **Relationship to sibling docs**: `HYGIENE.md` holds the full standing rules,
  `AGENTS.md` carries the concise summary and must stay aligned with this file,
  and `ruff.toml` plus `import-linter` (`core/pyproject.toml`,
  `ide/pyproject.toml`) enforce the mechanical subset in CI.
- **Standing rules only (anti-staleness rule)**: Keep only durable rules and
  live precedents here — never one-off migration tasks or completed cleanup
  notes. Whenever a cited precedent is moved, renamed, or deleted, update
  `HYGIENE.md` in the same change.
- **Ratchet ("don't make it worse") policy**:
  - All new code follows every rule from day one — never introduce new legacy
    exemptions.
  - When modifying an existing hotspot (oversized file, branch-heavy function,
    drifted filename, or split feature family), either extract, relocate, or
    rename the slice you are touching, or scope a dedicated cleanup pass. Never
    pile more branches onto a monolith or leave new siblings stranded outside
    their family package.

### Review tiers

| Tier | Scope | Examples |
|---|---|---|
| **Minor** | Local to one module or function; no caller ripple | Renaming locals, deleting narration comments, extracting private helpers, adding missing attribute annotations |
| **Major** | Ripples into callers, imports, or tests | Splitting or relocating modules, renaming files/parameters/attributes, replacing `Any` with a concrete type, refactoring dispatch or handlers, fixing behavior behind a stale comment |
| **Critical** | Public API, enforced contracts, or wire/persisted schemas | Renaming public `core/dandy` exports, adding/changing `import-linter` edges, changing tool/Intel/MCP/config schemas |

## Package & folder placement

- **Single home per capability family**: Modules belonging to the same feature
  or adapter family (visual/shader effects, git adapters, background workers,
  JSON config stores, display/windowing) live together under **one** cohesive
  package. Subdivide by role inside that package when helpful (e.g.,
  `effects/ambient/` and `effects/screen/`), never by splitting siblings across
  a subpackage and the layer root.
- **Rule of 3 (promote and consolidate)**: Once a second or third module joins
  the same family at a layer root, promote them into a subpackage **and move
  all existing siblings in the same change**. Half-migrations — creating a
  folder for new additions while leaving earlier siblings at the layer root —
  are a hygiene violation, not optional follow-up debt.
- **Shared-prefix families become packages**: When sibling files in a directory
  share a filename prefix and implement related functionality (e.g.,
  `<topic>_alpha.py`, `<topic>_beta.py`), promote them into a folder package
  named after the shared prefix (`<topic>/alpha.py`, `<topic>/beta.py`), strip
  the redundant prefix from the inner module names, and update all imports and
  tests in the same change.
- **Clean layer roots**: Layer roots (`shared/`, `domain/`, `application/`,
  `infrastructure/`, `presentation/`) hold cohesive subpackages and a small
  number of genuine cross-cutting modules, not dozens of flat files. Layer-root
  `__init__.py` files in `ide/dandy_ide/` stay empty namespaces.
- **Absolute peer imports**: Inside a package, members import peers by full
  absolute module path, never through their own `__init__.py`. Inside
  `core/dandy/` and `core/tests/`, never import from the `dandy` package root
  (`from dandy import X`) because `core/dandy/__init__.py` eagerly imports
  every layer.

## Module size, cohesion & complexity

- **One reason to change**: Every module (not just large ones) is reviewed
  against one question: *"does this file have exactly one reason to change?"*
  When it fails, split into sibling modules or promote into a package with one
  module per concern — whichever shape reads better (`core/dandy/infrastructure/http/`
  and `ide/dandy_ide/domain/explorer/` are the precedents). Tie-breaker:
  **when in doubt, split it out** — an unnecessary package boundary is one
  cheap merge, while a mixed-concern file taxes every future reader.
- **No god-class exemption**: A single `class` block is *not* automatically
  cohesive just because its methods share `self`. Facades, orchestrators, apps,
  and renderers (`IdeService`, `WorkspaceApp`, `PlanningService`, `Painter`)
  must remain thin coordinators that delegate domain workflows, rendering
  passes, and input handling to focused collaborator classes or stateless
  helper modules instead of accumulating thousands of lines in one class.
- **Concrete tripwires**:
  - **Module > ~500 lines**: mandatory concern audit before adding more code.
  - **Module > ~800 lines**: must be split into focused sibling modules or a
    package. Large data or scenario registries (such as visual scenario
    catalogs) are not exempt — split them by domain/panel inside a package.
  - **Function or method > ~80–100 lines or > ~12–15 branches**: decompose into
    focused helper functions, per-mode handlers, or dispatch tables.
  - **Test files**: exempt from module line caps so test discovery stays
    grouped with the unit under test; keep shared test helpers concise and
    focused.
- **Dispatch over branching**: Replace sprawling `if`/`elif` ladders (command
  executors, key and click routers, multi-mode renderers, invariant suites)
  with data-driven dispatch tables, handler maps, or dedicated per-mode
  functions.
- **Complexity ratchet in `ruff.toml`**: Never add package-wide wildcard
  ignores for complexity rules (`C901`, `PLR0911`, `PLR0912`, `PLR0915`).
  Legacy hotspots belong on an explicit per-file ignore list that only shrinks
  as files are decomposed.

## Naming

### Files, packages & classes

- **Filename matches current responsibility**: A module's name is a contract
  describing what lives inside it *today*. When a file's responsibility shifts,
  narrows, or expands beyond its original name, **rename the file and update
  its imports and tests in the same change** — never keep a misleading legacy
  name to avoid churn.
- **Primary-export alignment**: A module centered on one primary class should
  match that class's name (e.g., `painter.py` for `Painter`,
  `workspace_renderer.py` for `WorkspaceRenderer`) rather than an unrelated or
  historical noun.
- **The "and-also" test**: If explaining what a file owns requires saying
  *"this handles X, and also Y"*, split `Y` into its own module or rename and
  reorganize the file.
- **No catch-all or drifted umbrella names**: Avoid junk-drawer names
  (`utils.py`, `helpers.py`, `common.py`, `misc.py`), and retire drifted
  umbrella names once they no longer identify one concrete concept.

### Identifiers

- **Casing**: PascalCase classes, snake_case functions and modules, UPPER_SNAKE
  constants (`ruff N` enforced across production code).
- **Verbose names are binding**: Everything that outlives one line —
  attributes, parameters, module-level constants, and loop variables spanning a
  block — names what it holds (`error_message`, not `msg`).
- **No idiom whitelist**: Even common shorthands (`fd`, `lo`/`hi`/`mid`, `idx`,
  `obj`) get full names (`file_descriptor`, `low_index`, ...). Only
  Python-mandated `args`/`kwargs`, wire-mandated fields (`LlmOptions.n`, MCP
  tool parameters), pydantic keywords (`model_validate(obj=...)`), and PEP 484
  TypeVars (`T`, `R`, `_P`) stay short.

## Comments (evidence gate)

Comments are banned for narration, section-header banners, restating names, or
commented-out code, governed by three rules:

1. **Settings & constants-registry exemption**: Documenting knobs is the
   product of registry files (e.g., `core/dandy/shared/settings/default_settings.py`,
   `ide/dandy_ide/domain/settings/`, `ide/dandy_ide/domain/keymap/`,
   `ide/dandy_ide/domain/theme/palette.py`, `ide/dandy_ide/domain/highlight/`).
2. **Evidence gate**: Every surviving `#` comment must cite its evidence class
   — `measured`, `verified-live`, `provider-documented`, `upstream-bug`,
   `Dynamic seam:`, or `Declared ... boundary` — and length is whatever the
   constraint requires. Any comment failing the evidence gate is narration and
   gets deleted. A comment that describes behavior the code does not actually
   have spawns a Major fix task.
3. **Tests inherit the same rule**: Constraint comments only; descriptive test
   names carry the steps.

Ruff (`# noqa: RULE`) and type-checker (`# type: ignore`, `# ty:ignore`)
directives are exempt. Keep docstrings where they carry real meaning (public
`mkdocstrings` API docs, `BaseSkill` and tool method descriptions).

## Type hints & `Any` gate

- Annotate every production function/method signature and every non-obvious
  instance attribute using modern `X | Y` union syntax (`ruff ANN` enforced in
  CI across both `core/` and `ide/dandy_ide/`).
- `Any` is permitted **only at genuine dynamic seams** (parsed JSON,
  cache-hashable values, provider/MCP payloads, heterogeneous widget maps), and
  every use carries a one-line `# Dynamic seam: ...` comment — making the
  ignored `ANN401` a review gate, not a hole.
- Test files stay `ANN`-exempt as documented in `ruff.toml`.
- `ty` remains advisory (warn-only, never a CI gate) so pydantic-heavy code
  does not accumulate `# ty:ignore` sprawl.

## Exception hierarchy & error boundaries

- **Unified four-way base tree**: Defined in `core/dandy/shared/exceptions.py`
  and re-exported by `ide/dandy_ide/domain/exceptions.py`: `DandyError` →
  `DandyConfigurationError` / `DandyUsageError` / `DandyExternalError` /
  `DandyFlowError`.
- **Subsystem placement & suffix rule**: Subsystems define their subclasses in
  `<subsystem>/exceptions.py`. Every concrete exception carries its branch
  suffix (`Configuration` / `Usage` / `External` / `Flow`); abstract
  intermediate bases are the only unsuffixed names.
- **Stop-control stays separate**: `DandyFlowError` remains a distinct
  non-fault branch for cooperative cancellation and flow control — never fold
  it into external errors.
- **Declared `except Exception` boundaries**: Broad `except Exception` is legal
  **only** at declared boundaries — tool-error decorators, worker/polling
  thread boundaries, MCP/crash paths, explicitly best-effort fallback/teardown
  paths, and transaction rollback-and-rethrow — each with an evidence-class
  comment (`# Declared ... boundary: ...`). Internals catch the narrowest named
  exception and never bare `DandyError`.

## Hygiene review checklist

Run this check before finishing any feature or refactor:

1. **Placement**: Does every new or touched file live in the single package for
   its capability family, with no siblings stranded at a layer root or grouped
   only by a repeated filename prefix?
2. **Filename accuracy**: Does every touched file's name accurately match what
   it does *today* (no drifted legacy or umbrella names)?
3. **Module size & cohesion**: Does each module have one reason to change, stay
   within the ~500-line audit / ~800-line split tripwires, and avoid hiding
   multiple concerns inside one large class?
4. **Function length & branching**: Are functions compact (< ~80–100 lines,
   < ~12–15 branches), using dispatch tables or focused sub-handlers instead of
   long `if`/`elif` chains?
5. **Code-level gates**: Verbose names, full type hints (`# Dynamic seam:` on
   any `Any`), evidence-class comments only, suffixed exceptions, and declared
   `except Exception` boundaries?
6. **Ratchet & docs**: Did this change shrink (or at least not grow) legacy
   hotspots and `ruff.toml` ignores, and are `HYGIENE.md` / `AGENTS.md` still
   accurate?
