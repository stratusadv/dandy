# dandy webview browser

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-11-28-20-05

## End State

`dandy webview` (and `/webview` in the REPL) writes `.dandy/dandy.html` into the
project and opens it in the default browser; the page asks once for the project's
`.dandy/` folder (or accepts a drag-drop of it) and then lets the user browse,
search, and inspect every file inside — sessions rendered as conversations,
logs, attachments, and recordings — with no local server.

## Observable Concern

A `file://` page cannot read sibling directories silently, so if the user's
browser lacks the File System Access API (Firefox) the folder picker never
appears and the page must degrade to an honest, instructive error state rather
than a blank screen.

## Current State

- Verified facts:
  - `dandy/interfaces/cli/commands.py` holds the frozen `CliCommand` registry
    (`CLI_COMMANDS`) consumed by REPL dispatch (`cli.py::process_command`),
    tab completion, one-shot parsing (`one_shot.py`), and usage text
    (`usage.py`) — adding an entry there flows everywhere.
  - Short letters in use: i n s a r d p q; flags: -i -n -s -r -d. `w`/`-w` is free.
  - `.dandy/` contents in this repo: `agent/sessions/*.json` (SessionRecord
    shape: `name`, `created_at`, `updated_at`, `session{messages,
    last_request, model, config, token_count}`), `logs/errors.log`,
    `attachments/*`, `skills/*/SKILL.md`; recordings would live under
    `.dandy/recordings/` when enabled.
  - `Message` wire shape: `{role, content: [{type: text|image_url|input_audio,
    text, image_url{url,detail}, input_audio{data,format}}], tool_call_id,
    tool_calls:[{id, type, function:{name, arguments}}]}`.
  - `[tool.setuptools.package-data] dandy = ["**/*.html"]` already ships HTML
    templates inside packages (the recorder's `html_templates/` pattern).
  - `main.py` dispatches one-shot plans through `_dispatch_one_shot`; commands
    without a session name argument (`init`) show the simplest shape to copy.
  - Tests are `unittest.TestCase`; `tests/interfaces/cli/test_cli.py`
    constructs `DandyCli` via `_construct_cli()` with `load_cli_skills` patched.
  - The backplan skill is not registered as a tool skill, but its procedure is
    in AGENTS.md and is followed manually.
- Conventions to follow: one class-free module per concern under
  `dandy/interfaces/cli/`, single quotes, absolute imports, no root-package
  imports inside the framework, registry-driven command surface, HTML template
  shipped as package data beside its consumer.

## Plan

1. Command registry entry
   - Add `CliCommand('webview', 'w', '--webview', '-w', 'none', ...)` to
     `CLI_COMMANDS` so tab completion, the unknown-command message, and usage
     text pick it up automatically.
   - Done when `resolve('webview')`/`resolve('w')`/`flag_lookup('--webview')`
     return it and `just lint-imports` stays green.
2. Template module + HTML asset
   - New `dandy/interfaces/cli/webview.py` with `write_webview_file` (copy the
     bundled template to `<project>/.dandy/dandy.html`) and `open_webview`
     (write + `webbrowser.open` on the `file://` URI, returning a status
     string). Template lives at `dandy/interfaces/cli/html_templates/dandy.html`
     (already covered by `package-data`).
   - Done when the two functions exist with no new cross-layer import.
3. The dandy.html page
   - Self-contained HTML/CSS/JS: on load, auto-calls `showDirectoryPicker()`
     (with a "Choose .dandy folder" button and drag-drop fallback); walks the
     picked tree; renders Sessions (list sorted by updated, conversation view
     with roles, tool calls, token counts, search), Logs (rendered errors.log),
     Attachments (sizes + object-URL previews/links), Recordings, and any other
     files in a generic tree/text viewer; Firefox/no-API browsers get an
     explanatory panel.
   - Done when the page renders all four sections from a real `.dandy/` folder.
4. Wiring: REPL + one-shot + dispatch
   - `/webview` handler in `DandyCli.process_command`, `run_webview()` on the
     class, `_dispatch_one_shot` branch (no banner needed beyond the existing
     flow; exit 0 on success, 1 on failure).
   - Done when both surfaces open the browser and print one status line.
5. Tests
   - `tests/interfaces/cli/test_webview.py`: template ships and parses,
     `write_webview_file` writes into a temp `.dandy/`, `open_webview` patches
     `webbrowser.open`, command registry + one-shot parse for `--webview`/`-w`.
   - Done when `python -m unittest discover -t . ./tests` passes (hermetic).
6. Docs
   - Update `docs/` user guide + changelog for the new command (and usage
     text note); `just docs-tests` must stay green.
   - Done when `PYTHONPATH=. python -m mkdocs build --strict` succeeds.

## Completion Test

- `python -m unittest discover -t . ./tests` passes, including the new
  `tests/interfaces/cli/test_webview.py`.
- `PYTHONPATH=. python -m unittest -c ...` — plus a manual smoke: run
  `python -c "from dandy.interfaces.cli.webview import write_webview_file; ..."`
  against this repo, open `.dandy/dandy.html` in a Chromium browser, pick
  `.dandy/`, and see the sessions list with conversation rendering, the error
  log, and the attachments list.

## Deviations
1. Browser smoke replaced by a headless DOM render harness
    - What: the page was exercised with a throwaway Node script driving the
      template's real `boot()`/`renderFile()` against a minimal DOM shim — once
      on a synthetic `.dandy` tree with asserted strings, once against this
      repo's real `.dandy` (66 sessions) and once against `tests/.dandy`
      (recordings). The scratch script was deleted afterwards.
    - Why: this machine has no display and no Chromium GUI to click through; a
      scripted render of the actual template code proves the same thing the
      visual check would (nav groups, conversation thread, log cards,
      attachment/recording/skill/text views all render).
2. Template path constant added to the shared kernel
    - What: `WEBVIEW_HTML_FILE_NAME = 'dandy.html'` in
      `dandy/shared/constants.py`, used by both `webview.py` and the CLI message.
    - Why: every other on-disk `.dandy` artefact name already lives there
      (`DANDY_JSON_FILE_NAME`, `SESSIONS_DIRECTORY_NAME`, ...), so the new file
      name belongs beside them rather than as a module-private constant.
3. Load-time folder restore reworked into a one-click grant screen
    - What: on load the page now restores the remembered handle only when the
      browser has already granted it (`queryPermission`); otherwise it shows a
      single prominent **Allow access to .dandy/** button (Enter also triggers
      it) that first tries `requestPermission` on the remembered handle — no
      picker at all when the browser still trusts the page — and falls back to
      `showDirectoryPicker({id})`, which Chrome reopens at the last location
      used for that picker id. The server-free file:// route stays unchanged.
    - Why: the user found pulling the `.dandy` folder into the browser awkward;
      a file:// page can never read the folder with zero user action, so the
      flow was tightened to the minimum the platform allows — silent restore
      when permission persists, one keypress otherwise.
4. Light/dark theme toggle added to the page (follow-on user request)
    - What: the palette moved to CSS custom properties with a
      `:root[data-theme='light']` variant; a head-script paints the theme before
      first paint from the stored preference or `prefers-color-scheme` (default
      `system`); the header `◐ Theme` button cycles system → light → dark,
      persists to `localStorage`, and a `matchMedia` change listener re-styles
      live while the preference is `system`.
    - Why: the user asked for a light/dark toggle defaulting to the system
      setting; the page was dark-only.
5. The page now names the folder it reads with its absolute path
    - What: the template carries a `__dandy_page_path__` placeholder that
      `write_webview_file` fills (JS-escaped) with the absolute path of the page
      it just wrote; the page derives the `.dandy` and project paths from it.
      The header shows the full `/abs/path/to/project/.dandy` path (with a
      tooltip) and the overview heading shows the project root. A folder drop
      only shows the baked path when its own `dandy.html` carries the same
      baked path, so a foreign `.dandy` is never mislabelled — it falls back to
      its handle name.
    - Why: the user asked the webview to show the whole project path; a browser
      folder handle carries no path, so the only honest source is the page's
      own `file://` location, baked in by the command that wrote it.
