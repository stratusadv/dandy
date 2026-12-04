# Code convention rules review and task lists

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-04-14-00

## Goal (confirmed in conversation)

Hold a topic-by-topic conversation settling the project's code-level
convention rules — **module size, naming, comments, type hints, exception
hierarchy** — audit the codebase against each settled rule, and record the
outcome in `PROJECT_CHANGES.md`.

## End State

`PROJECT_CHANGES.md` contains (a) an "Agreed Rules" section with the five
settled rules, and (b) its Minor / Major / Critical sections populated with
checkbox task items, each naming the concrete files it touches, derived from
a real audit run against the settled rules.

## Observable Concern

The five topics overlap rules AGENTS.md and `ruff.toml` already fix (comment
ban, verbose naming, annotate-every-signature, per-subsystem `exceptions.py`)
— if a "settled rule" silently contradicts those, we end up with two sources
of truth; every settled rule must either confirm the existing stance or be
flagged as an explicit amendment to AGENTS.md.

## Current State

Verified facts (step-0 audit, 2026-12-04):

- `PROJECT_CHANGES.md` exists at the repo root with the intended skeleton:
  a Minor / Major / Critical split, empty `- [ ]` placeholders, and the
  triage definitions live in its header (Minor/Major = no back plan;
  Critical = back plan + approval).
- Categorization definitions agreed in conversation:
  **Minor** = local style/cleanup · **Major** = refactor spanning one
  subsystem · **Critical** = touches public API, enforced contracts, or many
  files.
- **Module size**: 288 modules in `dandy/` — 211 ≤100 lines, 38 at 101–200,
  28 at 201–400, 11 at 401–800, none >800. Largest: `web/extract.py` (652),
  `interfaces/cli/cli.py` (618, deliberately one class by AGENTS.md),
  `webview.py` (576), `llm/connector.py` (569), `agent.py` (559). No numeric
  size rule exists today; AGENTS.md says "small, single-purpose modules, one
  class per file".
- **Naming**: ruff `select = ["ALL"]` with only `N802`/`N806` ignored in
  tests; framework code is N-clean. Rough scan found a few terse locals
  (`idx` in `shared/hashing.py`, repeated `msg` in `web/fetch.py`) — the
  `AGENTS.md` rule is "verbose names, no single-letter names".
- **Comments**: 287 `#` lines across 49 files in `dandy/` (+88 in tests).
  An AST-based classification (excluding docstring lines) found **0**
  `noqa`/`type: ignore` directives in the counted set — every counted comment
  is prose. AGENTS.md bans narrating comments and tolerates only
  constraint/workaround notes; sampled comments (`shared/utils.py`,
  `shared/constants.py`, `shared/notifications.py`) read as constraint notes,
  but the volume (~260 prose comments) has not been individually adjudicated.
- **Type hints**: in `dandy/` — **0** defs missing a return annotation,
  **0** params missing annotations (AST-verified). In `tests/` — 275 defs
  and 143 params unannotated, sanctioned today by the
  `per-file-ignores = {"tests/**" = ["ANN", ...]}` block in `ruff.toml`.
  56 `: Any` annotations exist in `dandy/` (ANN401 is ignored repo-wide).
- **Exception hierarchy**: 14 `exceptions.py` modules, a clean
  `DandyError → {Configuration, Usage, External, Flow}` tree, all
  subsystem errors correctly suffixed Usage/External — **except** the
  browser slice: `BrowserError`, `BrowserConnectionError`, `WebSocketError`,
  `WebSocketTimeoutError` are defined in `browser/cdp.py` and
  `browser/websocket.py`, with **no** `browser/exceptions.py` (violates the
  "`<module>/exceptions.py`" convention in AGENTS.md). `BotError` in
  `application/bot/exceptions.py` is a bare `pass` subclass with no
  docstring and an Error-not-Usage shape.

## Plan

1. **Rules conversation — five topics, one at a time**
   - For each topic (module size → naming → comments → type hints →
     exception hierarchy), present: the current rule (AGENTS.md / ruff),
     what the audit shows the code actually does, and a proposed settled
     rule. Nathan confirms/adjusts; the settled rule is recorded verbatim in
     the running decision notes and this doc's `## Agreed Rules` is mirrored.
   - Done when: all five topics have a one-paragraph settled rule.
2. **Audit each topic against its settled rule**
   - Run the concrete per-topic checks (size census, naming scan, comment
     adjudication against the agreed comment policy, annotation scan,
     exception-location scan) and enumerate the violations as candidate
     tasks with their real file paths.
   - Done when: every violation is a candidate item citing specific files.
3. **Triage every item Minor / Major / Critical**
   - Apply the fixed definitions (Minor = local cleanup · Major = one
     subsystem · Critical = public API / enforced contracts / many files);
     each item gets one line stating what to change and why it is that tier.
   - Done when: every candidate item has a tier and no item is unclassified.
4. **Write PROJECT_CHANGES.md**
   - Keep the header and triage rules; add `## Agreed Rules` (the five
     settled rules) and fill the three task sections with checkbox items
     (`- [ ] <change> — <files> (<tier reason>)`), dropping the empty
     placeholders. Nothing is executed — this plan ends at the task lists.
   - Done when: the file reads top-to-bottom with rules + populated sections.
5. **Run the completion test** and set this doc to Executed.

## Completion Test

```bash
python - <<'EOF'
import re, pathlib
text = pathlib.Path('PROJECT_CHANGES.md').read_text()
assert re.search(r'^## Agreed Rules', text, re.M), 'missing Agreed Rules section'
for topic in ['Module size', 'Naming', 'Comments', 'Type hints', 'Exception hierarchy']:
    assert re.search(rf'^### {topic}', text, re.M | re.I), f'missing rule: {topic}'
for tier in ['Minor Changes', 'Major Changes', 'Critical Changes']:
    section = text.split(f'## {tier}')[1].split('\n## ')[0]
    items = [l for l in section.splitlines() if l.strip().startswith('- [ ]')]
    assert items, f'{tier} empty'
    assert not all(l.strip() == '- [ ]' for l in items), f'{tier} still placeholder'
placeholder = [l for l in text.splitlines() if l.strip() == '- [ ]']
assert not placeholder, 'empty placeholder checkbox remains'
items = re.findall(r'^- \[ \] .*', text, re.M)
with_files = [i for i in items if re.search(r'[\w/]+\.py', i)]
assert len(with_files) == len(items) or not items, 'a task cites no file paths'
print(f'OK: rules + {len(items)} file-citing task items')
EOF
```

Smoke check by eye: open `PROJECT_CHANGES.md` — each task names real files
that exist (`ls` a sample of the cited paths).

## Agreed Rules

### Module size (settled 2026-12-04; amended after execution — see Deviation 3)

Size itself is never a violation — mixed concerns are, at any line count.
Every module is reviewed against one question: "does this file have exactly
one reason to change?" When it fails, restructure by concern — sibling
modules or a folder/package with one module per concern — whichever shape
reads better. When in doubt, split it out. A single cohesive class stays in
one file regardless of length (`DandyCli` precedent). Test files are exempt.
No line-count trigger, no ruff-enforced numeric cap.

### Naming (settled 2026-12-04)

Casing rules unchanged (PascalCase classes, snake_case functions/modules,
UPPER_SNAKE constants — ruff `N` stays on for framework code). "Verbose
preferred" is binding for everything that outlives one line: attributes,
parameters, module-level constants, and loop variables spanning a block name
what they holds (`error_message`, not `msg`). There is **no idiom whitelist**
— even recognized shorthands (`fd`, `lo`/`hi`/`mid`, `idx`, `obj`) get full
names (`file_descriptor`, `low_index`, ...); Python-mandated `args`/`kwargs`
are not renamable and stay. Tiers: a local rename inside one function is
Minor; a parameter/attribute rename that ripples into callers or tests is
Major; a rename that changes a wire-visible tool/Intel schema is Critical.

### Comments (settled 2026-12-04)

The comment ban stands as written in AGENTS.md, with three amendments.
(1) Settings/constants-registry files are an explicit exemption category:
documenting knobs is their product. (2) Every surviving comment must name its
evidence class — measured, verified-live, provider-documented, or
upstream-bug — and length is whatever the constraint needs (the strict
two-line cap is dropped); a comment that fails the evidence gate is
narration and gets deleted. (3) Tests inherit the same rule: constraint
comments only, test names carry the steps. Tiers: deleting narration =
Minor; rewriting into an evidence-citing constraint = Minor; a comment that
describes behavior the code does not have spawns its own Major fix task.

### Type hints (settled 2026-12-04)

Framework annotate-every-signature stays absolute (ruff ANN remains the CI
enforcement) and the obligation extends to non-obvious instance attributes.
`Any` is permitted only at genuine dynamic seams (parsed JSON, cache-hashable
values, provider payloads), and every use carries one line saying why it is
dynamic — the ignored ANN401 becomes a review gate, not a hole. Tests stay
fully ANN-exempt as ruff.toml documents; the suite is not annotated. `ty`
stays advisory (warn-only, not a CI gate) — promoting it would force
`# ty:ignore` sprawl across pydantic-heavy code. Tiers: a missing attribute
annotation = Minor; replacing an `Any` with a real type = Major when callers
ripple; promoting ty to a gate is rejected.

### Exception hierarchy (settled 2026-12-04)

The four-way base tree (DandyError → Configuration/Usage/External/Flow) and
the `<subsystem>/exceptions.py` file rule stay as written. Every concrete
exception carries its branch suffix (Usage/External/Configuration/Flow);
abstract bases are the only unnamed ones — `BotError` breaks this and is
raised nowhere, so it is deleted (test included) rather than renamed. The
browser slice gets a `browser/exceptions.py` holding BrowserError,
BrowserConnectionError, WebSocketError and WebSocketTimeoutError (escalated
to Critical only if the move creates a new import-linter edge). Broad
`except Exception` is legal only at three declared boundaries — the
tool-error decorator, CLI crash paths, and explicitly best-effort paths —
each with an evidence-class comment; framework internals catch the
narrowest named exception and never bare `DandyError`. `DandyFlowError`
stays a distinct non-fault branch (stop-control is not a failure) — folding
it into External was considered and rejected.

## Deviations

1. Per-topic audits ran inside the topic conversation rather than as a
   separate phase after all five rules were settled.
    - What: each topic's concrete scan (size census, naming grep, comment
      adjudication, AST annotation scan, exception-location scan) was run
      immediately before that topic's rule was proposed.
    - Why: the rule proposals needed the fresh evidence to be concrete, and
      settling rules first against stale step-0 numbers would have invited
      proposals the code contradicted. Step 2's deliverable (violations as
      file-citing candidate items) was produced unchanged.
2. The completion-test smoke check flags one cited path as missing:
   `dandy/application/agent/intelligence/tools/browser/exceptions.py`.
    - What: accepted as-is.
    - Why: that file is the Major task's subject — it is cited as the file to
      create, not one that should already exist.
3. The Module size rule was amended after execution, on user instruction.
    - What: the ~400-line review trigger was dropped; every module is now
      reviewed by concern at any size, and folder/package promotion is an
      equally endorsed fix. PROJECT_CHANGES.md's rule text updated in place;
      the review re-ran as a census of all 288 modules (AST structure scan +
      importer counts), and its verdicts are pending user adjudication.
    - Why: user wants maintainability/single-concern as the only driver, and
      a size trigger lets small mixed-concern files (e.g. cli/utils.py) slip
      through.
4. The step-2 audit was widened from the five topic-specific scans to a
   whole-project sweep, on user instruction ("review the whole project with
   these rules").
    - What: AST censuses over every module in dandy/ for concern structure
      (all modules, not just >400 lines), abbreviated/single-letter name
      stores, broad-except sites, `Any` locations, and unannotated
      instance attributes, plus the evidence-marker pass over tests/
      comments; importer counts consulted before tiering splits.
    - Why: the amended Module size rule reviews all modules by concern, and
      the user asked for the complete todo list; PEP 484 TypeVars and the
      wire-mandated `LlmOptions.n` field are recorded on the naming task as
      hard-constraint exclusions rather than violations.
5. Double-check pass over the finished task list re-tiered and corrected
   five items against direct code reading.
    - What: `generate_cache_key(func=...)` moved out of the Major decorator
      rename into its own Critical task (root-exported public API);
      `snippet.py`'s split must keep the `dandy.domain.prompt.snippet`
      import path as a package (importers use `from dandy.domain.prompt
      import snippet`, so a `snippets/` rename would break them);
      `domain/intel/intel.py` removed from the rename task (its `obj` is
      the pydantic-mandated `model_validate(obj=...)` keyword); HTTP
      `params`/`headers`/`cookies` and `LlmOptions.n` recorded as
      wire-mandated exclusions; the 31 signature-mandated `Any` uses
      (`model_post_init(__context: Any)`, inherited `**kwargs: Any`
      overrides) excluded from the evidence-line census.
    - Why: rule-conformant scans flag constrained names and public-API
      parameters; executing those tasks as originally worded would have
      broken pydantic calls, importers, or the published API.
