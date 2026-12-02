# OS-agnostic browser tool for the CLI agent

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-02-11-36

## End State

`dandy "<request>"` (and the REPL) can be told to open a web page and the agent drives a real,
system-installed Chrome/Chromium/Edge through interactive steps (navigate, click, type, extract,
screenshot) over one persistent browser session that auto-reaps when idle, visually inspecting
screenshots via the existing `ToolResult` image channel — on Linux, macOS, and Windows, with zero
new runtime dependencies — and when no browser binary exists, the same tool degrades to a
dependency-free HTTP text-extraction fetch with a clear notice instead of dying.

## Observable Concern

The zero-dependency constraint means the CDP WebSocket transport is hand-rolled on the stdlib
(`socket`/`ssl`/`struct`/`base64`/`http.client`); a subtly wrong WebSocket client frame (masking,
payload length encodings, fragmented frames, close handshake) breaks every action in ways that look
like browser bugs — so the transport needs its own hermetic test against a real local socket server
before anything above it is trusted.

## Current State

Verified facts (inspected, not remembered):

- `BaseTool` (`dandy/domain/tool/tool.py`):
  - `handle()` is abstract, typed kwargs become the wire schema
    (`IntelFactory.callable_signature_to_intel_class`); `ToolResult(text, image_file_paths,
    audio_file_paths)` exists and `ToolService._process_tool_call`
    (`dandy/application/tool/service.py` L299-334) already routes `ToolResult` images into the
    conversation — this is the exact channel `ViewImageTool` uses for visual inspection.
  - Class attrs available for our case: `action_label`, `can_mutate_state`, `is_dangerous`,
    `can_affect_system`, `emits_story_beat`; `action_output(**kwargs)` for per-call story detail;
    `run_subprocess`/`working_directory` for subprocess ergonomics.
  - Results are truncated to 8000 chars by `ToolService` before entering the conversation.
- Tool package layout: `dandy/application/agent/intelligence/tools/<group>/<x>_tool.py` with a
  per-group `__init__.py` exporting a `<GROUP>_TOOLS: list[ToolType]` list (e.g.
  `media/__init__.py` → `VISION_TOOLS = [ViewImageTool]`); `AGENT_TOOLS` in the package
  `__init__.py` composes CODE_EDITING + SEARCH + COMMAND + GIT + CLOCK groups.
- `CliAgent.__init__` (`dandy/application/agent/cli/cli_agent.py`) conditionally extends the tool
  list: `VISION_TOOLS` only when `has_cli_llm_config('VISION')`, `AUDIO_TOOLS` when `'AUDIO'`,
  `QuestionTool` when interactive. (Note: the file currently duplicates that block — lines 36-49
  and 50-62 — a pre-existing bug to flag, not silently fix.)
- Error convention: every agent tool wraps `handle` in `@tool_error('...')`
  (`tools/tool_errors.py`) so errors come back to the model as strings, never raise.
- Zero new runtime deps is real doctrine (`pyproject.toml`: pydantic, requests, blessed,
  python-dotenv only). No websocket library anywhere in the repo (`search_files` confirms).
  `requests` is available for the DevTools HTTP endpoints (`/json/...`) and the no-browser fallback.
- Stdlib subprocess primitive: `dandy/shared/subprocess.py::run_subprocess` (8000-char cap,
  stop_signal aware) — but a browser must **outlive** the tool call, so launching needs a plain
  detached `Popen`, not the run-and-capture helper.
- Layer contracts (`import-linter`, six forbidden contracts): application may import
  domain + shared + documented infrastructure seams only. A raw socket CDP client imported by the
  tool does not cross any layer boundary if it lives inside the application-layer tool package
  (stdlib imports are unconstrained). This is the structural decision this plan makes — no new
  `ignore_imports` edge is added.
- Artifacts land under `<project>/.dandy/` (`DANDY_LOCAL_DIRECTORY_NAME`, `dandy/shared/constants.py`);
  attachments already use `.dandy/attachments/` — screenshots and the browser profile dir follow
  that pattern (`.dandy/browser/`).
- Idle/auto-reap precedent: none exists for subprocesses; `StopSignal` (`dandy/shared/cancellation.py`)
  is the cancellation singleton pattern to mirror.
- Test doctrine: `unittest.TestCase`, hermetic by default, fakes under a nested `intelligence/`,
  mock at boundaries; live-LLM tests gated by `@live_llm_test`. `tests/application/` mirrors the
  source layout, so browser tool tests go in `tests/application/agent/intelligence/tools/browser/`.
- Docs gate: `mkdocs build --strict` in CI; public symbols need a `docs/reference/*.md` member-list
  touch-up plus a user-guide page; changelog is `docs/changelog/v3.md`.

Confirmed goal (user-answered): full agentic loop (interactive automation + screenshots/DOM
snapshots the agent inspects), zero new runtime deps (system Chrome via headless flags / raw CDP),
Linux + macOS + Windows headless with optional headed mode, persistent session with idle reaping,
one tool with an `action` parameter + params, and a headless text-extraction fallback when no
browser binary is found.

## Plan

0. Scope decision (agreed): Chrome-family only. There is no OS-level "controllable browser" hook —
   launching the default browser gives no scriptable channel. CDP is spoken by Chrome, Chromium,
   Edge, and Brave, so discovery targets all four. Firefox is out (it speaks WebDriver BiDi, not
   CDP — a second protocol is a v2 candidate), Safari is out (WebDriver-only, sudo-enabled, no
   headless, macOS-only). Users with neither get the step-6 read-only fetch fallback.

1. Browser binary discovery (pure function, testable in isolation)
   - `dandy/application/agent/intelligence/tools/browser/discovery.py`:
     `find_browser_executable() -> tuple[Path, str] | None` — env override
     (`DANDY_BROWSER_PATH`, then a settings value), then `shutil.which` for
     `google-chrome`/`chromium`/`chromium-browser`/`microsoft-edge`/`chrome`/`brave-browser`,
     then per-OS known install paths (Linux `/opt/google/chrome/...` + Flatpak/snap wrapper
     probes, macOS `.app/Contents/MacOS/...`, Windows `Program Files`/`LOCALAPPDATA` under
     `%ProgramFiles%`-style env lookups, never hardcoded `C:\`).
   - Done when: hermetic tests (monkeypatched `which` + fake paths) resolve each OS family and
     return None on a machine with nothing installed.
2. Stdlib WebSocket + CDP transport
   - `browser/websocket.py`: minimal RFC 6455 client over `socket` (text frames only: client must
     mask, server frames unmasked; 7/16/64-bit payload lengths; fragment reassembly; close
     handshake; no TLS needed — CDP is loopback `ws://`).
   - `browser/cdp.py`: `DevToolsClient` over it — id-correlated JSON request/response, event
     subscription, plus HTTP `/json/version` / `/json/list` target management via `requests`.
   - Done when: tests drive a hermetic fake CDP server built on stdlib `socketserver`/`threading`
     (handshake + masked-frame parsing) asserting request/response pairing, event delivery,
     error-on-close, and multi-KB fragmented payloads.
3. Browser session manager (persistent + idle-reaped)
   - `browser/session.py`: `BrowserSession` singleton-style manager — launch via detached `Popen`
     with `--headless=new`/headed, `--remote-debugging-port=0`, dedicated
     `--user-data-dir=<project>/.dandy/browser/profile` (auto-deleted on close), read the
     DevToolsActivePort file to find the port, connect the `DevToolsClient`, `enable` Page/Runtime;
     lazy reap: every access checks `time.monotonic() - last_used > BROWSER_IDLE_TIMEOUT_SECONDS`
     (new constant, `dandy/shared/constants.py`, e.g. 300) and reaps (kill process, delete profile)
     before acting; `close()` for the explicit action; stop_signal-aware waits that never hang on a
     dead browser (bounded polls with a timeout, process-liveness check).
   - Done when: tests with a fake launcher/fake client prove start-once reuse, reap-then-restart
     after simulated idle, explicit close, and crash detection (dead pid → clean restart, not a
     hang).
4. Page action layer (what the actions actually do)
   - `browser/page.py`: thin functions over the client: `navigate` + load wait, `snapshot`
     (Runtime.evaluate JS returning a compact accessibility-ish tree: visible text + interactive
     elements with stable CSS/aria selectors and indices), `screenshot` (Page.captureScreenshot →
     PNG bytes), `click`/`type`/`press_key`/`scroll`/`select` (selector- or index-resolved via
     injected JS, mouse/keyboard via CDP `Input.dispatch*`), `get_text`, `evaluate` (capped),
     `back`/`forward`, `current_url`/`title`.
   - Done when: hermetic tests against the fake CDP server assert the exact method params each
     action sends and how responses (including JS exception payloads) are turned into tool text.
5. The `browser` tool itself
   - `browser/browser_tool.py`: `BrowserTool(BaseTool)`, `name='browser'`,
     `action_label='Browsing'`, `can_affect_system=True`, `can_mutate_state=True`,
     `@tool_error('browsing')`; `handle(action: BrowserActionLiteral, url: str = '',
     target: str = '', text: str = '', key: str = '', code: str = '', full_page: bool = False,
     width/height: ...)` — action is a `Literal` over the action set so the schema self-documents;
     `action_output` renders the per-call detail ('Navigating' beat detail = the URL, etc.).
     Screenshot results return `ToolResult(text=..., image_file_paths=(png,))` with PNGs written to
     `<project>/.dandy/browser/screenshots/` (timestamped names); snapshot/text results are capped
     by the existing 8000-char truncation.
   - Done when: unit tests (fake session manager) cover dispatch for every action, missing-param
     errors returned as text (never raised), screenshot returns a real written PNG + ToolResult,
     and unknown actions fail with the valid-action list.
6. No-browser fallback (text extraction, still zero deps)
   - `browser/fetch_fallback.py`: `requests.get` (existing dep) + stdlib `html.parser` text
     extractor (`<title>`, headings/paragraph/list text, links as `text -> href` lines, 8000-char
     cap); in `BrowserTool.handle`, when discovery finds no binary, `navigate`/`snapshot`/`get_text`
     work through it with every result prefixed by a notice that this is a JS-blind fallback (click
    /type/screenshot report that they need a real browser + install hint).
   - Done when: tests with a patched `requests.get` verify extraction, the notice, the action
     refusal list, and that a found binary never touches the fallback path.
7. Wiring into the agent + constants + settings
   - `BROWSER_TOOLS` group list in the tools package `__init__.py` (exported alongside the others,
     NOT silently folded into `AGENT_TOOLS` — the InitBot pass keeps the plain set); `CliAgent`
     adds it (headless-safe; screenshot text results stay useful without a VISION config, and the
     PNG path is always reported so the user can look), `Agent.clear()`/session teardown closes the
     browser session between `/new` conversations.
   - Constants: `BROWSER_IDLE_TIMEOUT_SECONDS`; settings (with defaults in
     `default_settings.py`): `BROWSER_HEADED: bool = False`, `BROWSER_PATH: str | None = None`.
   - Done when: a hermetic CliAgent test asserts the tool is in the round's tool array with a
     non-colliding name, and `/new`-equivalent teardown closes the session (fake manager spy).
8. Docs + suite green
   - New user-guide page `docs/user_guide/browser_tool.md` (actions table, headed mode, session
     lifecycle/reaping, fallback behavior, and the Chrome-family-only scope with why Firefox/
     Safari are excluded), member-list updates in the relevant
     `docs/reference/*.md`, changelog entry in `docs/changelog/v3.md`.
   - Done when: `just test`, `ruff check . && ruff format --check .`, `just lint-imports`, and
     `just docs-tests` all pass locally.

## Completion Test

```bash
# hermetic proof (must pass on any machine, no browser, no secrets):
python -m pytest tests/application/agent/intelligence/tools/browser -q
just test
ruff check . && just lint-imports && just docs-tests
```

Manual/vision smoke (real machine, real Chrome + real keys, observed by eye and by the agent):

```bash
dandy "Open https://example.com in the browser, tell me the page title, then screenshot the page."
# expect: Browsing story beats; the agent reports 'Example Domain'; a PNG exists under
#         .dandy/browser/screenshots/; with a VISION config the agent also *describes* the
#         screenshot (visual inspection works), and clicking/snapshot flows work on a JS page.
```

## Deviations
1. The browser-endpoint WebSocket does not answer page-level CDP commands
   (`'Page.navigate' wasn't found` in the first live smoke).
    - What: added `BrowserSession.attach_page()` (`Target.getTargets` →
      `Target.createTarget` when no page → `Target.attachToTarget` with
      `flatten: true`) and `sessionId` routing on `DevToolsClient.send_command`;
      `ensure()` re-checks the page target and reattaches when the tab dies.
    - Why: Chrome requires page-domain commands to carry the session id of an
      attached page target; the plan's step 3/4 assumed direct browser-endpoint
      commands. Discovered by the completion smoke, fixed forward, covered by
      `TestBrowserSessionAttach`.
2. Timeouts are module constants, not settings.
    - What: `BROWSER_COMMAND_TIMEOUT_SECONDS`, `BROWSER_CONNECT_TIMEOUT_SECONDS`,
      and `BROWSER_PAGE_LOAD_TIMEOUT_SECONDS` are plain constants in
      `dandy/shared/constants.py`; only `BROWSER_HEADED` and `BROWSER_PATH` are
      settings.
    - Why: the `settings` singleton raises `DandyConfigurationError` for any
      attribute a user settings module lacks (the `getattr(settings, ...,
      default)` fallback never runs), so a settings-resolved timeout breaks any
      user module written before the feature — including `tests.dandy_settings`,
      which failed in the suite.
3. `BrowserTool.handle` re-raises `RunStoppedError` instead of returning it as
   an error string.
    - What: `handle` wraps the `@tool_error`-decorated `_run` and lets
      `RunStoppedError` escape; every other exception still becomes an error
      string.
    - Why: a DevTools wait honors the shared stop signal, and swallowing the
      stop as tool output would keep the loop prompting the model after the
      user asked to stop; the tool loop treats `RunStoppedError` as flow
      control.
4. The agent-driven `dandy "..."` vision smoke from the completion test needs
   live LLM keys, which this session has none of; it was executed one layer
   down instead: the real `BrowserTool` drove real Google Chrome
   (`/usr/bin/google-chrome`) headless end to end — open example.com (correct
   title/element snapshot), get_text, screenshot (a real 59 KB PNG under
   `.dandy/browser/screenshots/`), evaluate (`document.title`), close — and the
   screenshot was inspected directly with the vision capability and matches the
   live page.
