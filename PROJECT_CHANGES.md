# Project Architecture Changes

Do One at a time and then mark them as complete as you go. 
This is a live file so read before editing.
Minor and Major Changes can be done with out back plans.
Critical Changes require a back plan and approval

Tier definitions (agreed 2026-12-04):
Minor = local style/cleanup. Major = refactor spanning one subsystem.
Critical = touches public API, enforced contracts, or many files.

## Agreed Rules

Settled 2026-12-04 in the architecture review conversation (full context in
`.backplan/2026-12-04-14-00-code-convention-rules-review.md`). Where a rule
amends AGENTS.md, that document must be updated to match when the first task
under the rule is executed.

### Module size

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

### Naming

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

### Comments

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

### Type hints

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

### Exception hierarchy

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

## Minor Changes

- [x] Rename the `msg` local to `error_message` — dandy/application/agent/intelligence/tools/web/fetch.py, ~12 function-local bindings (local renames, no callers)
- [x] Rename `idx` to a full-word name — dandy/shared/hashing.py (local rename inside one function)
- [x] Rename `lo`/`hi`/`mid` to `low_index`/`high_index`/`mid_index` — dandy/interfaces/cli/tui/input_buffer.py, two binary searches (locals only; no idiom whitelist per Naming rule)
- [x] Rename `fd` to `file_descriptor` — dandy/shared/subprocess.py, dandy/shared/jobs.py (locals only)
- [x] Rename the remaining abbreviated and single-letter names from the full naming census — dandy/shared/files.py (five `f` context-manager bindings), dandy/infrastructure/cache/key.py (`obj` parameter of the private `convert_to_hashable_str`, `x` comprehension vars), dandy/infrastructure/llm/config.py (`val`), dandy/infrastructure/recorder/bot_events.py (lambda `a`), dandy/infrastructure/recorder/events.py, dandy/domain/prompt/snippet.py, dandy/application/decision/decision.py (`i` loop vars), dandy/interfaces/cli/tui/markdown.py (`idx`, `pos`), dandy/domain/message/compaction.py (`idx`), dandy/interfaces/cli/one_shot.py (`arg` locals → `token`, matching the module's own token vocabulary) — EXCLUDING hard-constraint names: wire-mandated fields (`LlmOptions.n` is the OpenAI request field; `params`/`headers`/`cookies` in dandy/infrastructure/http/intel.py and http/service.py mirror the HTTP request shape), pydantic-mandated keywords (`model_validate(obj=...)` in dandy/domain/intel/intel.py), and PEP 484 TypeVars (`T`, `R`, `_P` in dandy/shared/service/*.py, dandy/domain/decision/intel.py, dandy/domain/intel/intel.py, dandy/infrastructure/future/*.py, dandy/interfaces/cli/tui/printer.py, dandy/application/agent/intelligence/tools/tool_errors.py)
- [x] Narrow the remaining framework broad catches to the narrowest named exception, or declare them best-effort with an evidence-class comment — dandy/application/agent/attachments.py:327, dandy/infrastructure/llm/connector.py:223, dandy/infrastructure/recorder/flight.py:54, dandy/infrastructure/cache/sqlite/connection.py:20, dandy/application/agent/intelligence/tools/browser/cdp.py:239, dandy/application/agent/intelligence/tools/browser/browser_tool.py:102, dandy/application/agent/intelligence/tools/browser/browser_tool.py:233, dandy/application/agent/intelligence/tools/browser/session.py:268 (`except BaseException` — narrow to a deliberate cleanup-path catch)
- [x] Delete `BotError` and its test — dandy/application/bot/exceptions.py, tests/application/bot/test_bot_exceptions.py (raised nowhere in dandy/, not root-exported; wrong suffix shape per Exception hierarchy rule)
- [x] Narrow the broad `except Exception` in framework internals — dandy/application/agent/agent.py:190, dandy/application/agent/compaction.py:42, to the narrowest named exception (behavior-preserving catch narrowing, one subsystem)
- [x] Evidence-gate flagged comment blocks — dandy/domain/tokens/estimate.py, dandy/shared/constants.py, dandy/shared/utils.py, dandy/shared/subprocess.py, dandy/shared/hashing.py, dandy/shared/jobs.py (each comment gains its evidence class or is deleted)
- [x] Evidence-gate flagged comment blocks — dandy/infrastructure/recorder/events.py, dandy/infrastructure/recorder/llm_events.py, dandy/infrastructure/recorder/recorder.py (comment rewrites only)
- [x] Evidence-gate flagged comment blocks — dandy/interfaces/cli/tui/story_progress.py, dandy/interfaces/cli/tui/input_keys.py, dandy/interfaces/cli/tui/input_buffer.py, dandy/interfaces/cli/tui/tui.py, dandy/interfaces/cli/thinking_phrases.py (comment rewrites only)
- [x] Evidence-gate flagged comment blocks — dandy/application/agent/agent.py, dandy/application/agent/attachments.py, dandy/application/agent/compaction.py, dandy/application/agent/session_store.py, dandy/application/agent/intelligence/tools/browser/cdp.py, dandy/application/agent/intelligence/tools/browser/discovery.py, dandy/application/agent/intelligence/tools/browser/page.py, dandy/application/agent/intelligence/tools/browser/websocket.py, dandy/application/tool/service.py (comment rewrites only)
- [x] Evidence-gate flagged comment blocks — dandy/domain/guard/guard.py, dandy/domain/guard/repeat_guard.py, dandy/domain/message/compaction.py, dandy/domain/message/media.py, dandy/domain/skill/skill.py (comment rewrites only)
- [x] Evidence-gate flagged comment blocks — dandy/infrastructure/http/connector.py, dandy/infrastructure/http/intel.py, dandy/infrastructure/llm/config.py, dandy/infrastructure/cache/sqlite/cache.py (comment rewrites only)
- [x] Mark the declared broad-except boundaries with evidence-class comments — dandy/interfaces/cli/main.py, dandy/interfaces/cli/cli.py, dandy/interfaces/cli/error_log.py, dandy/interfaces/cli/utils.py, dandy/interfaces/cli/tui/printer.py, dandy/application/agent/intelligence/tools/tool_errors.py (CLI crash paths + tool-error decorator become the declared boundaries per Exception hierarchy rule)
- [x] Add why-it-is-dynamic lines to `Any` uses — dandy/shared/hashing.py, dandy/shared/utils.py, dandy/shared/typing/signature.py, dandy/shared/settings/load.py, dandy/shared/settings/settings.py, dandy/shared/singleton.py (one line per seam per Type hints rule)
- [x] Add why-it-is-dynamic lines to `Any` uses — dandy/infrastructure/cache/key.py, dandy/infrastructure/cache/sqlite/cache.py, dandy/infrastructure/recorder/events.py, dandy/infrastructure/recorder/bot_events.py, dandy/infrastructure/llm/config.py (cache-hashable values and recorder payloads are the dynamic seams)
- [x] Add why-it-is-dynamic lines to `Any` uses — dandy/application/decision/decision.py, dandy/application/agent/intelligence/tools/browser/page.py, dandy/application/agent/intelligence/tools/browser/browser_tool.py, dandy/application/agent/intelligence/tools/file/read_file_tool.py, dandy/domain/tool/tool.py, dandy/domain/intel/annotation.py (provider/DevTools/schema payloads)
- [x] Move EventStore out of the event value objects — dandy/infrastructure/recorder/events.py: EventType/EventAttribute/Event are the recording vocabulary and EventStore is the storage concern; the store moves to dandy/infrastructure/recorder/store.py with the recorder import sites updated (when in doubt, split it out)
- [x] Annotate non-obvious instance attributes — dandy/interfaces/cli/tui/tui.py, dandy/interfaces/cli/tui/input_keys.py, dandy/interfaces/cli/tui/input_buffer.py (~32 unannotated non-constant `self.x` attributes; local to the TUI files)
- [x] Move the thread-local session pooling out of the wire Intels — dandy/infrastructure/http/intel.py: `_ThreadSessionHolder`/`_get_http_session`/`_close_all_http_sessions` move to dandy/infrastructure/http/session.py, leaving only HttpRequestIntel/HttpResponseIntel (private helpers move; single new sibling module)
- [x] Move the page-driver helpers out of PageActions' file — dandy/application/agent/intelligence/tools/browser/page.py: the key-event table, `_key_event_fields`/`_exception_text`, and screenshot naming move to a sibling module, leaving one reason to change in page.py (module-private helpers; contained)

## Major Changes

- [ ] Split by concern — dandy/application/agent/intelligence/tools/web/extract.py (652 lines: html.parser, chrome-scrub policy, and markdown renderer are three reasons to change; keep the module's public functions importable so fetch.py and tests don't churn)
- [ ] Split by concern — dandy/interfaces/cli/webview.py (576 lines: HTTP server plumbing, page rendering, and session/summary logic; internal, no root export)
- [ ] Split by concern — dandy/infrastructure/llm/connector.py (569 lines: request building, retry chain, validation/repair, response parsing; preserve the `dandy.infrastructure.llm.connector` module path or update the string-patched test sites)
- [ ] Create dandy/application/agent/intelligence/tools/browser/exceptions.py holding BrowserError, BrowserConnectionError, WebSocketError, WebSocketTimeoutError (moved from cdp.py and websocket.py) and update import sites in cdp.py, websocket.py, session.py, page.py, browser_tool.py plus tests/browser fakes; verified intra-package move adds no import-linter edge (one subsystem, several import edges)
- [ ] Rename abbreviated parameters in the service/decorator helpers — dandy/shared/service/mixin.py, dandy/shared/service/service.py (`BaseService.__init__(obj=...)` — 12 keyword call sites in tests plus the mixin's `service_class(obj=self)` seam), dandy/infrastructure/cache/decorators.py, dandy/infrastructure/cache/memory/decorators.py, dandy/infrastructure/cache/sqlite/decorators.py, dandy/infrastructure/recorder/decorators.py, dandy/infrastructure/recorder/utils.py, dandy/infrastructure/cache/key.py (`convert_to_hashable_str(obj=...)`; positional-only callers today). EXCLUDES `generate_cache_key(func=...)` — root-exported, handled as Critical; `obj`/`func`-style names; parameter renames ripple to every caller and test
- [ ] Annotate non-obvious instance attributes — application layer: dandy/application/agent/agent.py (~14), dandy/application/decision/decision.py, dandy/application/skill/tools.py, dandy/application/agent/intelligence/tools/web/extract.py, and remaining application-layer hits (attribute additions per Type hints rule, one subsystem)
- [ ] Annotate non-obvious instance attributes — infrastructure + shared: dandy/infrastructure/llm/connector.py (~15), dandy/infrastructure/llm/config.py (~8), dandy/shared/jobs.py (~6), and remaining hits in those layers (attribute additions, one subsystem each)

- [ ] Promote to a package by concern — dandy/application/agent/attachments.py (353 lines): word-level attachment *detection* (regexes, form recovery, overlap removal) vs *delivery* (MIME sniffing, copy-to-.dandy, media parts) are two reasons to change; make it attachments/ with detection and delivery modules and update agent.py, cli.py, and the three test importers
- [ ] Split by concern — dandy/interfaces/cli/utils.py: settings bootstrap (`check_or_create_settings`) vs project maintenance (`ensure_dandy_gitignore`, `prune_dandy_artifacts` and the prune helpers) become two sibling modules; 4 importer sites
- [ ] Split by concern — dandy/shared/settings/load.py: settings-module resolution and CLI-config lookup vs the JSON-fallback loader and its key normalizers; the JSON half moves to a sibling module (keep `load.py` re-exporting so `settings.py`, cli.utils, and the json-settings tests see one path)
- [ ] Split by concern — dandy/application/agent/intelligence/tools/web/fetch.py (388 lines): the SSRF/URL-safety policy (scheme, private-host, and IP blocking) moves to its own module, separating it from bounded-body transport and the tool-facing pipeline; keep fetch.py's public functions importable for web_fetch_tool, the browser fallback, and tests
- [ ] Promote to a package, one class per file — dandy/domain/prompt/snippet.py (21 top-level classes): package must keep the import path `dandy.domain.prompt.snippet` (prompt.py and test_snippet.py import `from dandy.domain.prompt import snippet`), so snippet/ becomes a package with the BaseSnippet ABC plus one module per snippet class and __init__ re-exports; adding a snippet becomes a new file, not an edit to a 277-line registry
- [ ] Promote to a package by concern — dandy/shared/files.py (16 unrelated FS verbs): dandy/shared/files/ package grouping read/write, directory operations, path resolution/validation, encoding, and listing, with __init__ re-exports so the ~25 importer sites keep the `dandy.shared.files` path (shared kernel — no new cross-layer edges)
- [ ] Evidence-gate the flagged test comments — tests/dandy_settings.py, tests/application/tool/test_service.py, tests/application/agent/test_agent.py, tests/infrastructure/llm/test_connector.py, tests/infrastructure/recorder/test_event_gating.py, tests/infrastructure/recorder/test_recorder.py, tests/interfaces/cli/intelligence/screen.py, tests/application/agent/intelligence/tools/browser/intelligence/websocket_server.py (~53 blocks gain their evidence class or are deleted; KEEP the two deliberate LLM-freeze warning comments in tests/application/bot/test_bot.py and tests/infrastructure/recorder/test_recorder.py — AGENTS.md pins them)
- [ ] Add why-it-is-dynamic lines to the remaining `Any` seams — dandy/application/agent/intelligence/tools/browser/page.py (15 sites), dandy/application/agent/intelligence/tools/browser/cdp.py, dandy/application/agent/intelligence/tools/browser/browser_tool.py, dandy/interfaces/cli/webview.py, dandy/shared/hashing.py, dandy/shared/typing/signature.py, dandy/infrastructure/cache/memory/cache.py, dandy/infrastructure/cache/sqlite/cache.py, dandy/application/decision/service.py, dandy/application/llm/service.py (the full census is 142 `Any` uses across 61 files; 31 are signature-mandated `__context: Any` model_post_init overrides and `**kwargs: Any` action_output/handle overrides that inherit the base contract and need no line; the Minor-tier tasks cover the shared-kernel, recorder, and small-file sites)
- [ ] Annotate non-obvious instance attributes — long tail: the remaining ~35 files with 1–6 hits each from the census (dandy/domain/guard/*.py, dandy/shared/interaction.py, dandy/shared/cancellation.py, dandy/shared/settings/settings.py, dandy/shared/service/service.py, dandy/application/agent/cli/*.py and its intelligence/bots/*.py, dandy/application/agent/session_store.py, dandy/infrastructure/future/future.py, dandy/infrastructure/http/service.py, dandy/infrastructure/cache/sqlite/connection.py, dandy/interfaces/cli/tui/{story_progress,markdown,printer,escape_tracker}.py, dandy/interfaces/cli/cli.py, dandy/domain/intel/annotation.py, dandy/domain/message/media.py, the browser slice) — 158 census hits total; the dedicated tasks cover the TUI, application-layer, and infrastructure/shared leaders

## Critical Changes

- [ ] Rename the `func` parameter of `generate_cache_key` (root-exported public API: `Dandy.generate_cache_key`, so the rename is wire-visible to any keyword caller even though the repo has none today) — dandy/infrastructure/cache/key.py; pair it with the Critical `dandy/__init__.py` audit so the docs member list and changelog move with it (public API per Exception/Naming tier rule)
- [ ] Split by concern — dandy/domain/message/message.py (423 lines: Message, MessageHistory, and wire canonicalization are three reasons to change) — `MessageHistory` is re-exported from the dandy root and imported by ~26 modules, so the new module path lands behind the public API; `dandy/__init__.py` and every import site must be updated together (public API + many files)
