# Keep list — comments surviving the strip

Rule applied: keep only comments recording a non-obvious constraint, workaround, or
verified external behavior the code itself cannot state; condense to <=2 lines.
Everything narrating what the code does, restating a name, labeling a section, or
holding commented-out code is removed. `# noqa` / `# type:` / `# ty:` directives kept.

`dandy/shared/settings/default_settings.py` is a user-facing template (copied verbatim
into user projects by `check_or_create_settings`): its setting comments are product
documentation, kept (trimmed only where redundant).

## dandy/shared
- constants.py — cache hash-layer-limit constraint; empty-completion retry rationale
  (provider hiccup vs formatting mistake, separate budget)
- hashing.py — `_SHALLOW_FAST_THRESHOLD` memory constraint; chunked-whitespace
  equivalence with `' '.join(value.split())`
- jobs.py — final zero-timeout select drains exit-time bytes
- media.py — longest-prefix-first signature ordering; provider `input_audio.format`
  vocabulary vs MIME subtype
- notifications.py — notify-send `--urgency=low` verified-live caveat (Plasma)
- settings/settings.py — unusable-module -> JSON fallback ordering constraint
- typing/signature.py — pydantic ignores bare Annotated strings (FieldInfo lift)
- utils.py — OUTPUT_CHARACTER_LIMIT budget constraint vs compaction trigger (condensed)

## dandy/domain
- guard/guard.py — signature-table cap rationale (unbounded dicts)
- guard/repeat_guard.py — steering note content (kept: it is prompt text provenance);
  thresholds rationale condensed
- message/compaction.py — hysteresis rationale (trigger > target so a loop does not
  re-compact every round) kept; plain restatements dropped
- skill/skill.py — `active` deprecation notice (constraint on meaning)
- tokens/estimate.py — calibration provenance (fitted against real API counts; scale +
  overhead numbers and their fit) condensed; base64 O(1) trick; OpenAI image-token
  doc reference. Pure per-constant restatements dropped
- tool/arguments.py — provider rejection phrasings matched case-insensitively

## dandy/application
- agent/agent.py — skill registry rebuild-from-snapshot constraint
- agent/attachments.py — path-detection evidence rule (bare word.ext is deliberately
  not a path — silently rewrites user text); positional removal note dropped
- tools/browser/websocket.py — SHA-1 is the RFC 6455 handshake digest, not security;
  mid-frame buffer desync constraint
- tools/browser/browser_tool.py — stop is flow control, must reach the tool loop
- tools/file/edit_file_tool.py — all-or-nothing validate-then-write constraint
- tools/web/extract.py — `head` intentionally not skipped (title names page); void-tag
  depth-strand bug record; role/word chrome rationale where non-obvious
- tools/web/fetch.py — dotted prefix before colon is host:port, not scheme
- diligence/diligence.py — single-leading-system-message provider constraint
- tool/service.py — hallucinated-tool-name feedback-through-guards rationale (condensed)

## dandy/infrastructure
- cache/decorators.py — falsy cached value is a hit (`is not None`)
- cache/sqlite/cache.py — legacy table migration; INSERT OR REPLACE recency rationale
- future/future.py — max_workers fixed at pool creation
- http/connector.py — retryable-status rationale
- http/intel.py — cookie policy (pool reuse without cookie persistence)
- llm/config.py — api key deliberately excluded from hash (secret leak)
- recorder/bot_events.py — ContextVar-per-context rationale (double-record race)
- recorder/recorder.py — flight buffer purpose; per-recording event copy
- recorder/renderer/html.py — placeholder ordering perf note

## dandy/interfaces
- tui/input_keys.py — fragmented bracketed-paste marker handling (terminal workaround);
  marker hold timeout rationale; KEY_ALT_ESCAPE combined-keystroke fact
- tui/tui.py — DECRQM probe workaround (blessed only DECSETs on answer); pending-marker
  short timeout; row-clearing choreography (condensed); `❯` glyph NB kept (intentional)
- tui/story_progress.py — LF-keeps-column CR requirement; narration leading-newline
  geometry; carry-line height invariant
- tui/input_buffer.py — binary search keeps exact term.length widths (perf/emoji)
- tui/notify.py — OSC 633 probe protocol facts

## tests
- tests/dandy_settings.py — xdist per-process SQLite dir constraint; hermetic
  placeholder rationale; DEBUG star-import deliberate
- application/bot/test_bot.py — LLM freeze prompt record (both occurrences incl. the
  🌎 one in recorder test)
- application/agent/test_agent.py — shared-mutable-request-body snapshot proof;
  clear() guard-reset setup rationale
- application/tool/test_service.py — window-geometry derivation; headline-bug records
  where they name what regressed (condensed)
- infrastructure/llm/test_connector.py — backoff patched to 0 so suite never sleeps;
  shared request intel snapshot note
- infrastructure/recorder/test_event_gating.py — process-wide flag pin-off
- interfaces/cli/* — screen-emulator and terminal-behavior notes that name a real
  terminal fact or an old bug; everything narrating test choreography removed
- shared/test_hashing.py — >1024-char whitespace drift invariant

## Removed unconditionally
- tests/application/bot/test_bot_vision.py L39-58 commented-out test body
- All section banners (`# Cache`, `# LLM`, `# -- parser callbacks --`, ...)
- All restating comments in the dumps not listed above
