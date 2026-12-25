# Project Hygiene

## Module size

Size itself is never a violation — mixed concerns are, at any line count.
Every module (not just large ones) is reviewed against one question: "does
this file have exactly one reason to change?" When it fails, restructure for
maintainability — split into sibling modules or promote the module into a
folder/package with one module per concern — whichever shape reads better;
the `web/extract.py` + `web/fetch.py` split and the `http/` package are the
precedents. A single cohesive class stays in one file regardless of length
(`DandyCli`, `MessageHistory` precedent). Test files are exempt — they grow
with coverage, and splitting them fragments discovery without buying
clarity. No line-count trigger and no ruff-enforced numeric cap; the review
covers all modules by concern, not by size. Tie-breaker: **when in doubt,
split it out** — a package boundary that turns out unnecessary is one cheap
merge, while a mixed-concern file taxes every future reader.

## Naming

Casing rules unchanged (PascalCase classes, snake_case functions/modules,
UPPER_SNAKE constants — ruff `N` stays on for framework code). "Verbose
preferred" is binding for everything that outlives one line: attributes,
parameters, module-level constants, and loop variables spanning a block name
what they hold (`error_message`, not `msg`). There is no idiom whitelist —
even recognized shorthands (`fd`, `lo`/`hi`/`mid`, `idx`, `obj`) get full
names (`file_descriptor`, `low_index`, ...); Python-mandated `args`/`kwargs`
are not renamable and stay. Tiers: a local rename inside one function is
Minor; a parameter/attribute rename that ripples into callers or tests is
Major; a rename that changes a wire-visible tool/Intel schema is Critical.

## Comments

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

## Type hints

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

## Exception hierarchy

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
