# Live input zone with arrow-key editing and mid-stream queuing

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-30-12-10

## End State

In the interactive REPL, a 3-line zone is permanently pinned to the bottom of the
terminal (status line, input line, suggestion line) while all story beats, the
final answer, dividers, and errors print into the natural scrollback above it.
The input line supports left/right cursor movement with insert/delete anywhere,
Home/End, backspace/delete, up/down across the wrapped visual lines of a
multi-line input, and up/down recall of previous inputs (in-memory history) when
the input is a single line. While an agent turn is running the zone stays live:
the user can type, edit with the arrows, and press enter — the submitted request
is queued (shown as a count on the status line), and is automatically delivered
as the next turn the moment the running turn finishes. The double-escape stop
gesture, the story-beat rendering style, the question prompt, bracketed paste,
tab completion, and the OSC-8 links all keep working.

## Observable Concern

The JetBrains-IDE-terminal class of bugs documented in AGENTS.md: the pinned
zone depends on the DECSTBM scroll-region escape (`CSI 1 ; r R`), auto-wrap
clamping inside the region, and cursor positioning inside the region — a
terminal that mishandles any of these corrupts the whole screen, not just one
line. The plan must degrade gracefully (fall back to today's plain-scroll
behavior) when the zone cannot be established or when stdin is not a TTY
(one-shot and piped modes are explicitly out of scope and must not change).

## Current State

- `dandy/interfaces/cli/tui/tui.py` — `Tui.get_user_input()` is a blocking,
  per-input reader: it writes a prefix, reads keys one at a time
  (`term.inkey(timeout=None)`), and re-renders the whole input block from
  column 0 on every keystroke (`_render` / `_clear_rendered_lines`). The buffer
  is a flat list of blocks with **no cursor position** — text can only be
  appended or block-popped — and there is no input history. Up/down arrows
  arrive as CSI sequences and are dropped. Bracketed paste, command
  suggestions (inline grey tail), tab completion, and the double-escape exit
  all live here.
- `dandy/interfaces/cli/tui/printer.py` — `Printer.run_timed_task()` runs the
  agent on a daemon thread and renders the story on the main thread with a
  0.12 s tick: settled beat frames are printed flush to the scrollback, the
  newest beat animates in a redrawn live region ending in the bold-grey
  thinking-phrase line. Keys are polled with `inkey(timeout=0, esc_delay=0)`
  only for the double-escape stop (`_poll_for_stop`); **every other keystroke
  typed mid-run is discarded** by `_flush_leaked_input` (`term.flushinp`) at
  the end of the run. Questions pause the animation and call back into
  `tui.get_user_input(question=...)` on the main thread.
- `dandy/interfaces/cli/tui/story_progress.py` — `StoryProgress` builds the
  per-beat frames; the leftover thinking-phrase line is reused as the first
  line of the next region (`_carry_lines` dance).
- `dandy/interfaces/cli/cli.py` — `DandyCli.run()` is the REPL loop:
  `get_user_input()` → `process_user_input()` (commands or
  `process_agent_input()` → `run_timed_task`). No queue exists anywhere; the
  main thread is inside `run_timed_task` for the whole duration of a turn.
- Tests: `tests/interfaces/cli/test_tui.py` (+ `test_tui_paste.py`) run the TUI
  against a minimal VT emulator (`tests/interfaces/cli/intelligence/screen.py`);
  `test_cli.py` constructs `DandyCli` with `load_cli_skills` patched and drives
  the loop with mocked `request_to_response`. `test_printer.py` covers
  `run_timed_task`.
- Environment facts verified: blessed `Terminal` provides `cpos`/`move_y`/
  `stream_cm`; DECSTBM (`CSI 1 ; Nr r`) is the scroll-region primitive; CI
  hermetic suite must stay fast (~4 s) and unittest-discoverable.

## Plan

1. Input model with a cursor (`InputBuffer`)
   - New module `dandy/interfaces/cli/tui/input_buffer.py`: the text plus an
     explicit cursor index. Operations: insert char, backspace-at-cursor,
     delete-forward, move left/right/Home/End, word-ish jumps later if cheap.
     Paste blocks stay whole units (a backspace still removes an indicator
     block at once, cursor jumps over them). Cursor position maps to a visual
     row inside the wrapped render so up/down can move between visual lines
     (using the same `term.length`-against-`term.width` estimate the current
     `_visual_line_count` uses). The buffer holds ONE logical line (explicit
     newlines are never typed — Enter submits, exactly today); "multi-line"
     means wrapped visual lines, matching what the user sees.
   - Done when: `tests/interfaces/cli/test_input_buffer.py` passes for every
     operation, including editing at any interior position and paste-block
     handling.
2. Input history (per session, in memory)
   - New module `dandy/interfaces/cli/tui/input_history.py`: an ordered list
     with `push(text)` and cursor-style recall (up walks older, down newer,
     the in-progress draft is preserved when the user walks back). Never
     persisted to disk; lives on the `Tui` instance, so `/new` keeps it and
     process exit drops it. Empty entries are not pushed.
   - Done when: unit tests cover recall both directions, draft preservation,
     and no-history behavior.
3. The pinned 3-line zone (`ActiveZone`)
   - New module `dandy/interfaces/cli/tui/active_zone.py` owned by `Tui`:
     - Line 1 (status): idle → blank; running → the current live story beat /
       thinking phrase (moved out of the scrollback live region); queued →
       `⚡ 2 requests queued` style suffix.
     - Line 2 (input): the `❯ ` prompt + editable buffer (with the paste
       indicator as today).
     - Line 3 (suggestion): the grey `/command` suggestion line, replacing the
       inline-tail suggestion (this also kills the wrapped-input clear/rewrite
       hack).
     - Establishment: on REPL entry, scroll the cursor down 3 lines, emit DECSTBM
       `CSI 1 ; H-3 r` so the scrollable region stops 3 rows above the bottom,
       home the cursor to the zone top and paint the zone. All normal `print`s
       above the region scroll inside it untouched. On every zone repaint the
       zone is re-asserted (`CSI H`-free: position by moving to the saved zone
       top via the region-relative bookkeeping the class keeps); on resize
       (`term.height` changed) the zone is rebuilt.
     - Degradation: if `term.height` is unknown/0, stdin is not a TTY, or a
       settings kill-switch (`LIVE_INPUT_ZONE = False`, default True, added to
       `default_settings.py`) disables it, everything falls back to today's
       code path (which stays in place, see step 6).
   - Done when: `tests/interfaces/cli/test_tui.py` screen-emulator tests show,
     for a mocked height, that beat/answer prints land above the region, the
     zone rows always hold exactly status/input/suggestion, and output that
     fills the region scrolls it without touching the zone.
4. Shared key routing and the always-live loop
   - Extract a `read_key()` shim over `term.inkey` used by BOTH the idle REPL
     prompt and `run_timed_task`'s poll, so one keystroke dispatch table feeds
     the `InputBuffer`: arrows → cursor/history, printable → insert at cursor,
     backspace/delete, Home/End, enter, tab, escape (double-escape exit and
     stop unchanged), bracketed paste markers. CSI sequences for up/down/left/
     right/home/end/delete are already parsed by blessed (`name == 'KEY_LEFT'`
     etc.), so the paste-marker fragmentation workaround is untouched.
   - `DandyCli.run()` becomes: idle → `zone.read_input()` (blocks on the live
     zone, returns submitted text and pushes to history); a submitted text
     routes to `process_user_input` exactly as today (so `/` commands, paste,
     sessions keep working). The old blocking `get_user_input` remains ONLY as
     the fallback path (non-TTY / disabled zone) and for the question prompt
     until step 5.
   - Done when: `test_cli.py` drives the loop through the zone with the
     emulator/mocks and `/` commands, quit, and double-escape exit all behave
     as today.
5. Mid-turn queue
   - `Printer.run_timed_task` gains an `input_reader` collaborator (the zone)
     instead of a bare escape-only poll: each 0.12 s tick it drains pending
     keys into the shared `InputBuffer` (redrawing only line 2/3 of the zone —
     this is where editing mid-stream becomes free), and an enter inside the
     zone with a non-empty buffer calls a new `on_submit(text)` callback: the
     CLI appends the text to a queue and the status line shows the queued
     count; the story still animates on line 1. `_flush_leaked_input` is
     removed for the zone path (typed keys are input now, not leakage).
     Question prompts keep priority: while a question is parked, enter on the
     zone answers the question (the zone adopts the `❯` question prefix and
     choices as today); text typed mid-turn into the zone NEVER interrupts the
     running turn — queue only.
   - When the worker thread ends, the REPL loop drains the queue FIFO through
     the same `process_user_input` (each queued item becomes a full turn or a
     command; session auto-save, error logging, and file-change sections
     therefore come for free). A stopped (`RunStoppedError`) turn still drains
     the queue. Double-escape during a run stops the run (unchanged) but does
     not clear the queue.
   - Done when: hermetic test with a mocked `request_to_response`: start a
     turn, "type" a second request (with interior cursor edits) into the zone
     while it runs, assert the status line shows the queued count, the running
     turn is untouched, and the second turn starts automatically with exactly
     the typed text the moment the first completes.
6. Thinking phrase and story integration
   - `StoryProgress` keeps its scrollback frames for settled beats, but the
     live/animating region (the thinking-phrase line and the newest-beat
     animation) is emitted as the zone's status line content instead of being
     redrawn into the scrollback: the carry-lines dance and
     `pause_at_fresh_line` simplify to "write line 1". The fallback (zone
     disabled) keeps the current `tick_frame` path untouched — so the shipped
     behavior is never a single point of failure.
   - Done when: emulator tests show the phrase animates exclusively on zone
     line 1, settled beats print above, and no orphan phrase line ever remains
     in the scrollback after a run.
7. Settings, docs, and AGENTS.md
   - `LIVE_INPUT_ZONE` kill-switch in `dandy/shared/settings/default_settings.py`
     (+ env override `DANDY_LIVE_INPUT_ZONE` mirroring the notifications
     pattern); docs updates in `docs/user_guide/` (CLI page),
     `docs/changelog/v3.md`, and the AGENTS.md CLI paragraph describing the
     zone, the queue, history, and the fallback.
   - Done when: `just docs-tests` (strict mkdocs build) passes and AGENTS.md
     describes the zone accurately.
8. Full validation
   - `ruff check .`, `ruff format --check .`, `just test` (hermetic), `just
     lint-imports`, `codespell .`, and `just docs-tests`.
   - Done when: all pass with zero errors.

## Completion Test

1. `python -m pytest tests/interfaces/cli -q` — new `test_input_buffer.py`,
   `test_input_history.py`, `test_active_zone.py` pass, and the existing
   `test_tui.py`/`test_tui_paste.py`/`test_cli.py`/`test_printer.py` still
   pass (fallback path intact).
2. `python -m unittest discover -v -t . ./tests` (CI runner) — whole hermetic
   suite green.
3. `just lint-imports`, `ruff check .`, `codespell .`, `just docs-tests` — all
   clean.
4. Live smoke (real terminal, real creds): `dandy` → start a request, verify
   the 3-line zone stays pinned while beats scroll above it; while the agent
   is running, type a follow-up, move the cursor left, fix a word mid-string,
   press enter — the status line shows `1 request queued` and the follow-up
   runs automatically right after the first answer, with the typed text
   verbatim. Press up-arrow twice after it lands: previous inputs recall.

## Deviations
1. The status row is a new `StoryProgress.status_line()` rather than reusing the scrollback `tick_frame()` output.
    - What: the zone emits a one-line status (newest beat folded + rotating phrase); the old in-place animation path is untouched for the fallback.
    - Why: the scrollback carry-lines dance is frame-geometry math that cannot map onto a single pinned row; keeping both paths makes the kill-switch a true no-risk revert.
2. A parked question is answered by `Printer._ask_in_zone` (the loop prints the question block itself and reads `zone.read_line()`), instead of routing `tui.get_user_input(question=...)`.
    - What: the zone path never calls the old question prompter; the plain path keeps it unchanged.
    - Why: `get_user_input` owns its own terminal context and prompt rendering, which fights the pinned region; splitting print (scrollback) from read (zone row) keeps both styles intact.
3. Submitted-while-question logic added a held-submission FIFO to the zone (`_held_submissions`).
    - What: several submissions drained in one pump (pasted newlines) are returned one per `read_line`.
    - Why: without it, a multi-submit drain would drop every line after the first.
4. `ruff.toml` gained four per-file ignores (glyph/bool rules for `active_zone.py`, dispatch-table branch counts for `input_keys.py`/`printer.py`, the emulator's CSI table).
    - What: lint config only, mirroring the existing `tui.py` glyph exemption.
    - Why: the new modules are dispatch tables and terminal row painters; the alternative was contorting the shape of a key table.
5. Live smoke (completion test 4) was not executed.
    - What: the real-terminal, real-credentials session check is left for the user.
    - Why: this environment has no interactive TTY or live API key; every hermetic gate did run (below).
6. (Post-report, user-reported) The painted input smeared onto the suggestion row and the caret did not follow the arrows.
    - What: rewrote the input paint — the line is now segmented on cell boundaries (SGR sequences atomic, styles re-opened per segment) and each visual row is written whole with `CSI d`, so nothing ever overflows a row (the rows below the region do not wrap-scroll); the caret is placed with absolute row + `CSI G` column instead of the relative walk-back (which corrupted the line whenever the terminal's glyph widths disagreed with blessed's table); `cursor_position` was fixed to match the per-row paint (eager wrap mid-text, pending-wrap only at the end of the text); the row released when an input unwraps is wiped so no stale status/segment text survives.
    - Why: the original paint wrote the input as one long line the terminal wrapped itself, then walked the cursor back with `CSI D` counts — both assumptions broke on the user's terminal, exactly the failure class AGENTS.md warns about.
7. (Post-report, user-reported) After any completed print the caret sat two rows above the input line until the next keystroke.
    - What: `Printer._caret_home()` re-parks the caret at the edit point (a zone repaint) after every completed scrollback print (`event`, `output`, `error`, `file_change_sections`, `_scroll`), and `read_line` repaints before blocking; new test `test_printing_does_not_leave_the_caret_above_the_input_line`.
    - Why: every scrollback write parks the cursor on the region's last blank row (two rows above the input); the paint that re-parks it was only ever triggered by the next keystroke.
8. (Post-report, user-reported) The newest story line appeared cut off — a wide beat's status row showed only the grey thinking phrase.
    - What: `StoryProgress.status_line()` now truncates the beat text to make room for the phrase instead of dropping the beat when the pair exceeds the width (and `ActiveZone._place` clamps any over-wide row as a belt-and-braces guard); tests `test_status_line_truncates_a_wide_beat_instead_of_dropping_it` / `test_status_line_keeps_the_beat_beside_the_phrase`.
    - Why: tool descriptions are routinely wider than the terminal, so the drop rule erased the story text exactly when it changed — reading as the grey phrase overwriting the newest story line.

## Execution Evidence (2026-11-30)
- `python -m pytest tests -q` (AI_API_KEY=placeholder): **1254 passed, 29 skipped, 68 subtests passed**.
- `python -m unittest discover -v -t . ./tests` (CI runner): **Ran 1283 tests — OK (skipped=29)**.
- `just lint-imports`: **Contracts: 6 kept, 0 broken** (no new cross-layer edges).
- `ruff check .`: **All checks passed**; `ruff format --check .`: **498 files already formatted**.
- `codespell dandy tests docs AGENTS.md`: clean (only pre-existing `unparseable`/`keep-alives` hits outside this change).
- `mkdocs build --strict`: **built with zero warnings/errors**.
- New hermetic coverage: `tests/interfaces/cli/test_input_buffer.py` (22), `test_input_history.py` (9), `test_active_zone.py` (27, incl. DECSTBM-emulator screen tests and CLI queue-drain tests), `test_zone_questions.py` (4: question-owns-the-row, numeric choice, mid-turn double-escape stop, fallback loop), `test_mid_turn_queue.py` (1 end-to-end: first request → run → arrow-edited follow-up typed mid-turn → queued → ran as the second turn with the corrected text).

## Design note (alternatives considered)

- **Full-screen alt-buffer TUI (Claude Code style)** — a richer status layout
  is possible, but it sacrifices the terminal's native scrollback (the repo's
  entire output style, OSC-8 links, and click-to-scroll behavior live there)
  and re-enters exactly the cursor-choreography minefield AGENTS.md documents
  for JetBrains terminals. Rejected.
- **Zone without DECSTBM (absolute-positioned repaints)** — rejected: any
  print above must then choreograph around the zone rows with cursor-up
  sequences, the class of approach already proven to leak lines on the target
  terminal. DECSTBM makes the terminal itself responsible for keeping the
  zone intact.
- **Interrupt-on-enter instead of queue** — rejected by the user; queue-only.
