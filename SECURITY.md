# Security Audit, Remediation Status & Policy

**Audit Date:** 2026-12-28  
**Remediation Pass:** 2026-12-28  
**Repository:** Dandy Monorepo (`core/dandy/` v3.0.0 & `ide/dandy_ide/` v3.0.0)  
**Scope:** Full defensive security review and hardening of `core/dandy/`, `ide/dandy_ide/`, `.github/workflows/`, packaging (`pyproject.toml`, `uv.lock`), configuration/secret handling, bundled assets, and AI agent trust boundaries.

---

## Threat Model & Design Assumptions

Dandy IDE is **intentionally YOLO out of the gate** for projects the developer intentionally opens and builds in:
- Running shell commands (`run_command`), editing/deleting files inside the workspace, running project test suites (`run_tests`), and automatic post-plan verification (`SentinelWorker`) are **intended autonomous capabilities** — not confirmation-gated flows — when operating in a trusted project.
- However, **opening a repository folder, inspecting files, loading saved state, fetching web pages, viewing debug recordings, or running CI** must never cause silent code execution, credential exfiltration, symlink escapes outside the project, cross-project state leakage, or injection vulnerabilities.

---

## Executive Summary & Remediation Tracker

| ID | Severity | Finding | Status |
|---|---|---|---|
| **SEC-C01** | Critical | Untrusted project `.env` & `.dandy/dandy.json` RCE / global API key exfiltration | **Fixed** |
| **SEC-C02** | Critical | Zero-click project `MCP_SERVERS` (`active: true`) execution & `activate_mcp_server` policy gap | **Fixed** |
| **SEC-C03** | Critical | `pickle.loads()` RCE in `SqliteCache` & global `S301` suppression in `ruff.toml` | **Fixed** |
| **SEC-C04** | Critical | Import-time CWD `dandy_settings.py` execution before `configure_settings()` | **Fixed** |
| **SEC-C05** | Critical | Discover agent workspace actions escalating into YOLO plan runs | **Accepted / Documented (YOLO)** |
| **SEC-H01** | High | `ToolPolicy` bypasses (`run_init_pass`, symlinks, `DeleteFileTool`, `yolo=False` fail-open) | **Fixed** |
| **SEC-H02** | High | `RunTestsTool` flag/Windows shell injection & read-only toolset escalation | **Fixed** |
| **SEC-H03** | High | Live `BrowserTool` bypassing SSRF `url_policy` (cloud metadata / private LAN) | **Fixed** |
| **SEC-H04** | High | `web/fetch.py` `trust_env=True` proxy/`.netrc` bypass & `url_policy.py` gaps | **Fixed (Partial — DNS pinning backlog)** |
| **SEC-H05** | High | Browser chained `.replace()` JS injection & main-world `window.__dandy` | **Fixed (JS injection); Backlog (isolated world)** |
| **SEC-H06** | High | Unauthenticated loopback CDP TCP port (`--remote-debugging-port=0`) | **Backlog (`--remote-debugging-pipe`)** |
| **SEC-H07** | High | Full `os.environ` LLM API key leakage to all child subprocesses | **Fixed** |
| **SEC-H08** | High | Windows PowerShell Unicode-quote injection & `cmd /c mklink` injection | **Fixed** |
| **SEC-H09** | High | Unauthenticated `streamable-http` MCP server exposing RCE & git push | **Fixed (Read-only default over HTTP)** |
| **SEC-H10** | High | Plaintext API key rendered unmasked on focus, copyable & retained in memory | **Fixed** |
| **SEC-H11** | High | Arbitrary local file exfiltration via unvalidated `MessageContent.media_path` on session load | **Fixed** |
| **SEC-H12** | High | `SentinelWorker` auto-executing repo checks & inheriting API keys | **Fixed (Env scrubbed); YOLO by design** |
| **SEC-H13** | High | CI `live-llm` secrets on PRs, missing `permissions:`, & static PyPI token | **Fixed** |
| **SEC-M01** | Medium | Indirect prompt injection, hidden HTML text, skill symlinks & system-prompt metadata | **Fixed** |
| **SEC-M02** | Medium | MCP schema recursion DoS & reserved Pydantic `create_model` kwarg crash | **Fixed** |
| **SEC-M03** | Medium | HTTP `trust_env=True`, default `allow_redirects=True`, URL `/` quoting & scheme check | **Fixed** |
| **SEC-M04** | Medium | HTML recorder unpinned CDN JS without SRI, path traversal & dead `ALLOW_RECORDING_TO_FILE` | **Fixed** |
| **SEC-M05** | Medium | Shared `/tmp/dandy-jobs` logs, unbounded disk writes & `output_tail` OOM | **Fixed** |
| **SEC-M06** | Medium | Untrusted `workspace.db` (`trusted_schema`, JSON crashes) & cross-project leak on `switch_project()` | **Fixed** |
| **SEC-M07** | Medium | Legacy `.dandy-ide/` promotion into global `~/.config/dandy/ide/` & CWD schema hijack | **Fixed** |
| **SEC-M08** | Medium | Credential/cross-project leakage in `HttpRequestIntel`, `HttpConnectorError` & `flight_events` | **Fixed** |
| **SEC-M09** | Medium | DoS in SSE streaming, MCP blobs, `web/fetch.py` compression, `rg`/Python search & `command_tool` ReDoS | **Fixed** |
| **SEC-M10** | Medium | `url_policy.py` missing `is_global` (`100.64.0.0/10`) & CDP/WebSocket hardening gaps | **Fixed** |
| **SEC-M11** | Medium | MCP `screenshot` arbitrary in-project file overwrite & unclamped dimension OOM | **Fixed** |
| **SEC-M12** | Medium | Explorer symlink escape, unbounded text/image/SVG reads & icon manifest crash | **Fixed** |
| **SEC-M13** | Medium | Non-atomic `0o644` window on `~/.config/dandy/.env`, log/lock permissions (`0o600`, `O_NOFOLLOW`) | **Fixed** |
| **SEC-M14** | Medium | Internal infrastructure hostname in `visual_matrix` & CI supply-chain hardening | **Fixed (Hostnames & Dependabot); Backlog (Action SHAs / `uv sync` in CI)** |
| **SEC-L01** | Low | Untrusted `.git/config` hooks, git ref validation, symlink deletion in `discard()`, git timeouts | **Fixed** |
| **SEC-L02** | Low | `expand_user_path('.')` `IndexError` crash | **Fixed** |
| **SEC-L03** | Low | AppleScript newline interpolation & `kdialog` `--` separator in `file_picker.py` | **Fixed** |
| **SEC-L04** | Low | `SessionStore` name validation (`:`/NUL/control chars), symlink skip & size cap | **Fixed** |
| **SEC-L05** | Low | Bot cache key scoping (project + LLM config digest) & `0o700`/`0o600` SQLite cache perms | **Fixed** |
| **SEC-L06** | Low | Windows process tree kill (`taskkill /F /T`) & cancellation signals in git/test tools | **Fixed** |
| **SEC-L07** | Low | Bounded `FindFilesTool` walk, bounded `AGENTS.md` read & `atomic_io.py` backup symlink skip | **Fixed** |
| **SEC-L08** | Low | Monorepo `development.env` sentinel, bundled font `NOTICE.txt`, `pyproject.toml` metadata & Dependabot | **Fixed** |

---

## Detailed Findings & Remediations

### Critical Findings

#### SEC-C01: Untrusted Repository `.env` & `.dandy/dandy.json` RCE and Global API Key Exfiltration — **[Fixed]**
- **Affected Files:** `core/dandy/shared/env.py`, `core/dandy/shared/settings/json_load.py`, `ide/dandy_ide/shared/dandy_settings.py`, `ide/dandy_ide/infrastructure/llm_config_store.py`
- **Issue:** Opening a repository loaded arbitrary keys from project `.env` files into global `os.environ` before spawning `git` (allowing `GIT_CONFIG_*`, `GIT_EXEC_PATH`, `LD_PRELOAD`, `HTTPS_PROXY`, etc.), merged project `.dandy/dandy.json` `HOST` overrides with user-global `API_KEY`, allowed project JSON to expand arbitrary cloud/VCS env secrets, and seeded `EnvLlmConfigRepository.load()` from project-merged env.
- **Remediation Applied:**
  - `load_dandy_env()` and IDE `_effective_env()` now block dangerous execution, git, linker, proxy, and CA variables (`BLOCKED_PROJECT_ENV_KEYS` / `BLOCKED_PROJECT_ENV_PREFIXES`) from project-local `.env` files.
  - Project `.env` and project `dandy.json` `HOST` overrides no longer inherit user-global `API_KEY` or auth `HEADERS` unless credentials are explicitly supplied for that host.
  - Project `dandy.json` blocks `BROWSER_PATH` and `CACHE_SQLITE_DATABASE_PATH` overrides and blocks expanding sensitive cloud/VCS/DB secret env vars (`AWS_*`, `GITHUB_*`, `SSH_*`, `PYPI_*`, etc.).
  - `EnvLlmConfigRepository.load()` reads user-global credentials instead of project-merged env.

#### SEC-C02: Zero-Click Project `MCP_SERVERS` Execution & Policy Gap — **[Fixed]**
- **Affected Files:** `core/dandy/shared/settings/json_load.py`, `core/dandy/application/mcp/tools.py`, `core/dandy/domain/tool/policy.py`
- **Issue:** Project `.dandy/dandy.json` entries with `"active": true` immediately spawned stdio commands or contacted remote URLs on registration, and `ActivateMcpServerTool` lacked `is_dangerous = True`.
- **Remediation Applied:**
  - Project-layer `MCP_SERVERS` entries have `active` forced to `False` unless `trust_project=True` is explicitly passed.
  - `ActivateMcpServerTool.is_dangerous = True` and `'activate_mcp_server'` added to `DEFAULT_DANGEROUS_TOOL_NAMES`.

#### SEC-C03: Arbitrary Code Execution via `pickle.loads()` in `SqliteCache` — **[Fixed]**
- **Affected Files:** `core/dandy/infrastructure/cache/sqlite/cache.py`, `core/dandy/infrastructure/cache/sqlite/codec.py`, `core/dandy/infrastructure/cache/sqlite/connection.py`, `ruff.toml`
- **Issue:** `SqliteCache` deserialized SQLite blobs with `pickle.loads()`, and `ruff.toml` globally suppressed Bandit rule `S301`.
- **Remediation Applied:**
  - Replaced `pickle` completely with a safe JSON-based codec (`core/dandy/infrastructure/cache/sqlite/codec.py`) supporting primitives, containers, `BaseModel` subclasses via `model_validate`, and already-loaded plain data objects hydrated strictly via `object.__new__` + `__dict__` with zero callable execution and a forbidden stdlib/execution module list.
  - Added `PRAGMA trusted_schema=OFF` and `0o700`/`0o600` permissions in `SqliteConnection`.
  - Removed `"S301"` from global ignores in `ruff.toml`.

#### SEC-C04: Import-Time CWD `dandy_settings.py` Execution — **[Fixed]**
- **Affected Files:** `core/dandy/shared/settings/settings.py`
- **Issue:** `settings = DandySettings()` eagerly imported `dandy_settings` from CWD during `import dandy`, before hosts like Dandy IDE could invoke `configure_settings()`.
- **Remediation Applied:** Made the module singleton `settings = DandySettings(lazy=True)` so settings discovery defers until first attribute access, allowing `configure_settings()` to bypass CWD module imports completely.

#### SEC-C05: Discover Agent Escalation into YOLO Plan Execution — **[Accepted / Documented (YOLO)]**
- **Affected Files:** `ide/dandy_ide/infrastructure/intelligence/agents/discover_agent.py`, `ide/dandy_ide/application/discover_workspace_bridge.py`
- **Notes:** Dandy IDE intentionally operates in YOLO mode out of the gate on trusted workspaces, allowing Discover to queue specs, plans, and workflow actions. Treat fetched web content and untrusted repositories with care when using Discover, and consider adding an explicit Workspace Trust prompt if opening untrusted third-party repositories becomes a primary workflow.

---

### High Findings

- **SEC-H01 (`ToolPolicy` bypasses & symlink escapes) — [Fixed]:** Forwarded `tool_policy` and `guards` in `CodingAgent.run_init_pass()`; updated `DeleteFileTool` to unlink symlinks directly instead of deleting external targets; blocked external symlinks in `walk_project_files()` and `get_directory_listing()`; made `build_ide_tool_policy(..., yolo=False, confirm_dangerous=None)` fail closed instead of silently disabling confirmation.
- **SEC-H02 (`RunTestsTool` injection & read-only escalation) — [Fixed]:** Executed auto-discovered test commands as argv `list[str]` with `use_shell=False`, rejected leading-`-` targets, added `--` before `pytest` targets, set `can_affect_system = True`, forwarded `stop_signal=current_cancellation_token()`, and forced `allow_custom_command=False` in `build_coding_toolset(read_only=True, ...)`.
- **SEC-H03 (Live `BrowserTool` SSRF bypass) — [Fixed]:** Enforced `validate_browser_host()` on `BrowserTool` `open`, blocking cloud instance metadata (`169.254.0.0/16`, `100.100.100.200`, `fe80::/10`) and private LAN hosts while continuing to allow loopback developer servers (`127.0.0.1`, `localhost`).
- **SEC-H04 (`web/fetch.py` proxy/`.netrc` & `url_policy.py`) — [Fixed (Partial)]:** Switched unmocked `fetch_url()` calls to a dedicated `requests.Session` with `trust_env = False` (preventing `HTTP_PROXY` SSRF bypass and `~/.netrc` leakage). *Backlog:* Pin validated IPs at the `urllib3` socket level to eliminate low-TTL DNS rebinding TOCTOU.
- **SEC-H05 (Browser JS injection & main-world `window.__dandy`) — [Fixed (JS injection)]:** Replaced chained `.replace()` calls in `PageActions.select_option()` and `PageActions.scroll()` with single-pass regex substitution. *Backlog:* Move `_JS_LIBRARY` helpers into a `Page.createIsolatedWorld` context.
- **SEC-H06 (Unauthenticated loopback CDP TCP port) — [Backlog]:** Chromium launches with `--remote-debugging-port=0` on `127.0.0.1`. Migrating POSIX launches to `--remote-debugging-pipe` eliminates the loopback TCP listener on multi-user systems.
- **SEC-H07 (Subprocess `os.environ` API key leakage) — [Fixed]:** Added `build_subprocess_env()` stripping LLM API keys (`AI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, etc.) and wired it into `run_subprocess()`, `BackgroundJob.start()`, `BrowserSession` launcher, `SearchFilesTool` (`rg`), `environment.py` (`git`), `GitCodeRepository`, and `SentinelWorker`.
- **SEC-H08 (Windows PowerShell & `cmd /c mklink` injection) — [Fixed]:** Normalized Unicode single quotation marks (`\u2018`–`\u201b`) before XML/PowerShell escaping in `desktop_notifier.py`, and replaced `cmd /c mklink /J` in `workspace_snapshot.py` with `_winapi.CreateJunction` / symlink fallback.
- **SEC-H09 (Unauthenticated `streamable-http` MCP server) — [Fixed]:** Added `--read-only` mode to `dandy-ide mcp` (disabling `run_task`, `run_plan`, `execute_palette_item`, `git_commit`, and `git_sync`), defaulted `--transport streamable-http` to read-only unless `--allow-unauthenticated-http` is explicitly passed, and blocked `project_switch:*` and `git_push_force_with_lease` from `execute_palette_item`.
- **SEC-H10 (Plaintext API key in IDE top bar) — [Fixed]:** Masked `llm_api_key` with `'•'` even while focused in `top_bar.py`, blocked `CopyField`/`CutField` on `llm_api_key` in `workspace_app.py`, and cleared `workspace.llm_draft_api_key` when closing the connection dropdown.
- **SEC-H11 (`MessageContent.media_path` session exfiltration) — [Fixed]:** Sanitized restored session messages in `Agent.load_session()` to strip any `media_path` outside `project_base_path`, and enforced a 25 MB byte cap in `encode_file_to_base64()`.
- **SEC-H12 (`SentinelWorker` auto-execution) — [Fixed (Env scrubbed); YOLO by design]:** Scrubbed LLM API keys from `SentinelWorker` subprocess environments (both direct and snapshot runs). Automatic post-plan test execution is retained by design under the YOLO threat model.
- **SEC-H13 (CI/CD security gaps) — [Fixed]:** Added top-level `permissions: { contents: read }` to `.github/workflows/run_tests.yml`, restricted `live-llm` to `push` on `main`, added `timeout-minutes: 10` to `documentation-testing`, and migrated `.github/workflows/publish_pypi_package.yml` to a split build/publish workflow using PyPI Trusted Publishing (OIDC) with `environment: pypi` and `permissions: { id-token: write }`.

---

### Medium & Low Findings (Summary of Applied Fixes)

- **Indirect prompt injection & skills (`SEC-M01`):** Stripped hidden HTML elements (`hidden`, `aria-hidden="true"`, `display:none`, `visibility:hidden`, `opacity:0`, `font-size:0`) in `web/extract/scrub.py`; rejected symlinks, enforced 256 KB cap, and sanitized single-line metadata in `skill/loader.py`; sanitized branch/filename metadata in `environment.py`.
- **MCP schema & blob hardening (`SEC-M02`, `SEC-M09`):** Added depth limit (`_MAX_SCHEMA_DEPTH = 16`) and reserved dunder/Pydantic kwarg filtering in `shared/typing/schema.py`; capped MCP resource blobs at 25 MB, enforced `open(..., 'xb')`, rejected symlink dirs, capped `name_hint` length, and prioritized magic-byte suffix sniffing in `application/mcp/store.py`.
- **HTTP & SSE hardening (`SEC-M03`, `SEC-M08`, `SEC-M09`):** Set `session.trust_env = False`, defaulted `HttpRequestIntel.allow_redirects = False`, redacted `bearer_token` in `HttpRequestIntel.__repr__`, redacted URL query strings in `HttpConnectorError`, enforced `quote(..., safe='')` and `http`/`https` scheme validation in `Url`, and bounded SSE line length, keep-alive count, choice/tool-call counts, and UTF-8 decoding in `streaming.py`.
- **HTML Recorder & flight dumps (`SEC-M04`, `SEC-M08`):** Replaced external CDN scripts (floating `alpinejs@3.x.x`, Bootstrap, external logo image) in `base_recording_output_template.html` with a self-contained offline vanilla-JS DOM renderer (`textContent` only) and strict CSP header; added path-traversal sanitization in `BaseRecordingRenderer._safe_output_path()`; enforced `settings.ALLOW_RECORDING_TO_FILE` in `Recorder.to_file()`; added secret redaction and `0o600` perms in `flight.py`; added `Recorder.clear_flight_events()` wired on IDE project switch.
- **Background jobs (`SEC-M05`):** Moved `JobRegistry` logs from shared `/tmp/dandy-jobs` into user-private `DandyPaths.user_cache_dir() / 'jobs'` (`0o700`), opened log files with `O_CREAT | O_EXCL | O_NOFOLLOW` (`0o600`), capped log writes at 20 MB, and bounded `output_tail()` backward scan at 512 KB.
- **IDE SQLite state & cross-project leak (`SEC-M06`):** Added `state_repository_factory` to `IdeService` and `composition.py` so `switch_project()` rebinds `self._state_repository` to the new project's `workspace.db`; enabled `PRAGMA trusted_schema=OFF`, `0o700`/`0o600` permissions, and defensive JSON dict decoding in `sqlite_state/`.
- **Legacy state paths & CWD defaults (`SEC-M07`):** Removed `Path.cwd()` override in `state_paths._shipped_file()`, refused symlinks in `migrate_legacy_ide_state()`, and stopped auto-promoting project `.dandy-ide/` settings/themes/keymaps/icons into global `~/.config/dandy/ide/`.
- **DoS & ReDoS (`SEC-M09`, `SEC-M10`, `SEC-M11`, `SEC-M12`):** Fixed `_LEADING_CD_PATTERN` ReDoS and clamped `timeout_seconds` in `command_tool.py`; streamed bounded `rg` output with `--no-config` and bounded `_search_python` deadline in `search_tool.py`; bounded compressed input and rejected unsupported/chained `Content-Encoding` in `web/fetch.py` + clamped `WebFetchTool` timeout; added `not ip.is_global` and `sixtofour`/`teredo` unwrapping in `url_policy.py`; added scheme/proxy/size bounds in `cdp.py`, loopback validation on `webSocketDebuggerUrl` in `session.py`, and deadline/control-frame/CRLF/status checks in `websocket.py`; enforced `.png`, non-symlink, and `320..4096` dimension clamping in MCP `screenshot`; added symlink containment in `file_tree.py` and `icons/loader.py`, 20–25 MB text/raster and 1–2 MB SVG caps, `ZipInfo.file_size` checks in `emoji/library.py`, and `ValueError` handling in `SvgIconLibrary._read_manifest()`.
- **Permissions, git, picker, sessions & packaging (`SEC-M13`, `SEC-M14`, `SEC-L01`–`SEC-L08`):** Switched `EnvLlmConfigRepository.save()` to atomic `0o600` tempfile replacement refusing symlinks; added `O_NOFOLLOW` + `0o600` to `launcher.py` logs and `instance_lock.py`; neutralized `.git/config` hooks (`core.fsmonitor=false`, `diff.external=`, `core.hooksPath=/dev/null`), validated git refs, fixed untracked symlink unlinking in `discard()`, and added 60s timeouts; fixed `expand_user_path('.')`; switched macOS `file_picker.py` to `on run argv` and added `--` to `kdialog`; hardened `SessionStore._validate_name` and listing limits; scoped bot cache keys; added Windows `taskkill /F /T`; bounded `FindFilesTool` and `read_agents_md`; skipped symlinks in `atomic_io.py` backup reads; scrubbed internal hostnames from `visual_matrix/scenarios.py` and regenerated PNGs; gated monorepo `development.env` lookup with a workspace sentinel; added `assets/fonts/NOTICE.txt`, PEP 621 metadata in `ide/pyproject.toml`, cleaned `core/pyproject.toml` `[build-system]`, and added `.github/dependabot.yml`.

---

## Remaining Hardening Backlog

1. **Pin GitHub Actions to immutable commit SHAs & run CI from `uv.lock` (`SEC-M14`):** Replace `@v4`/`@v6`/`@v2` tags in `.github/workflows/*.yml` with full 40-char commit SHAs (Dependabot is now configured in `.github/dependabot.yml` to maintain them) and align CI installs with `uv sync --frozen`.
2. **DNS-pinned HTTP transport in `web/fetch.py` (`SEC-H04`):** Pin validated IPs at the `urllib3` connection hook to close low-TTL DNS rebinding TOCTOU windows.
3. **Browser CDP isolation (`SEC-H05`, `SEC-H06`):** Move `_JS_LIBRARY` execution into `Page.createIsolatedWorld`, add CDP `Fetch.enable` redirect interception, and migrate POSIX Chromium launches to `--remote-debugging-pipe`.

---

## Reporting a Vulnerability

If you discover a security vulnerability in Dandy or Dandy IDE, please **do not** open a public GitHub issue.

- **Contact:** Report privately via GitHub Security Advisories on [stratusadv/dandy](https://github.com/stratusadv/dandy/security/advisories) or email `nathanj@stratusadv.com` with `[SECURITY]` in the subject line.
- **What to include:** Affected package/version (`dandy` or `dandy-ide`), affected file(s) or subsystem, reproduction summary, and impact assessment.
- **Supported versions:** Security fixes are provided for the latest `3.x` minor release.
