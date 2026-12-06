# The CLI

The `dandy` console script is a pure agent REPL: install it once on your machine and
use it in any project directory. Every message you type goes to the coding agent,
which reads and writes your code, runs your tests, and saves the conversation
automatically. This page is the getting-started path — [The CLI Agent](../user_guide/cli_agent.md)
explains how it works under the hood.

## Install

The recommended way is [uv](https://docs.astral.sh/uv/)'s tool installer:

```bash
uv tool install dandy
```

`uv tool` builds an isolated environment for the package and puts the `dandy` command
on your PATH — it never touches your projects' Python environments, which is exactly
right for a CLI you run from everywhere.

```bash
uv tool upgrade dandy      # when a new version ships
uv tool uninstall dandy    # remove it
dandy -v                   # verify: prints "Dandy 3.0.0a10"
```

Prefer other installers? `pipx install dandy` or `pip install dandy` give you the
same `dandy` command ([Installation](installation.md) covers from-source too).

## First run

```bash
cd your/project
dandy
```

On startup the CLI, in order:

1. loads environment variables from `dandy.env`, `development.env`, `dev.env`,
   and `.env` (loading each file that exists in the project in order, without
   overriding variables already set);
2. resolves your settings — a `DANDY_SETTINGS_MODULE` module (default name
   `dandy_settings`), then `<project>/.dandy/dandy.json`, then
   `~/.config/dandy/dandy.json`; if none exist it scaffolds a `dandy_settings.py`
   from the bundled defaults, tells you to fill in `BASE_PATH` and `LLM_CONFIGS`,
   and exits;
3. appends `.dandy/` to the project's `.gitignore` when it is a git repo;
4. prints the welcome banner and opens the prompt.

The banner shows what it resolved, so you always know which model you are talking
to:

```text
Version      : 3.0.0a10 · Webview http://127.0.0.1:47200/?token=...
Config       : gpt-6-luna (~/.config/dandy/dandy.json)
Project Dir  : /home/nathanj/projects/api (AGENTS.md Found)
Sessions     : 3 saved, latest: 2026-11-05-14-20-fix-auth - resume with /r
Skills       : 1 loaded (active: dandy)
```

## Configure it

The full settings reference is [Configuration](configuration.md); for CLI use the
practical shape is:

### One global config (recommended for system-wide use)

Write `~/.config/dandy/dandy.json` once, and every project without its own settings
picks it up (on Windows the path is `%USERPROFILE%\.config\dandy\dandy.json`):

```json
{
  "llm_configs": {
    "DEFAULT": {
      "host": "https://api.openai.com",
      "port": 443,
      "api_key": "sk-...",
      "model": "gpt-6-luna",
      "context_size": 1050000,
      "options": { "reasoning_effort": "none" }
    },
    "THINKING": { "model": "gpt-6-sol" }
  },
  "cli_config": { "CODING": "DEFAULT" }
}
```

Keys are read case-insensitively (upper-cased on load); `OPTIONS` sub-keys stay
lowercase because they are OpenAI parameter names. The loader does not expand
environment variables, so either keep the API key out of the file (per-project
`dandy.env` or settings module) or `chmod 600` the JSON. The GPT-6 generation only
supports function calling over `v1/chat/completions` with `reasoning_effort` set to
`"none"`, and the agent runs entirely on tool calls — so keep that option on whatever
config the CLI uses. Point `CODING` at a stronger model (e.g. `gpt-6-sol`) when you
want the flagship for coding work.

### Per-project overrides

Two levels sit above the global file, in order of precedence:

- `<project>/.dandy/dandy.json` — same JSON shape, project-scoped.
- `dandy_settings.py` — a real Python module (imported via `DANDY_SETTINGS_MODULE`,
  default name `dandy_settings`); it can read env vars, so it is the right home for
  secrets:

```python title="dandy_settings.py"
import os
from pathlib import Path

BASE_PATH = Path.resolve(Path(__file__)).parent

LLM_CONFIGS = {
    'DEFAULT': {
        'HOST': os.getenv('AI_API_HOST', 'https://api.openai.com'),
        'PORT': int(os.getenv('AI_API_PORT', 443)),
        'API_KEY': os.getenv('AI_API_KEY'),
        'MODEL': 'gpt-6-luna',
        'CONTEXT_SIZE': 1050000,
        'OPTIONS': {'reasoning_effort': 'none', 'temperature': None, 'top_p': None},
    },
    'THINKING': {'MODEL': 'gpt-6-sol'},
}

CLI_CONFIG = {'CODING': 'DEFAULT'}
DEBUG = False  # True adds a "↳" trace line per tool round
```

### Picking the model

`CLI_CONFIG` maps the CLI's `CODING` task to an `LLM_CONFIGS` entry (unknown or
missing names fall back to `DEFAULT`). Point it at a stronger model for a particular
project and the banner's `Config` line confirms the switch.

### Long generations

A reasoning model can think for minutes before it answers. Three settings keep
that from looking like a hung CLI:

- `LLM_STREAM_RESPONSES` (default `True`) streams the completion, so the read
  timeout only has to cover the gap between chunks. Set it `False` for a provider
  whose chat completions endpoint rejects `stream: true`.
- `HTTP_CONNECTION_TIMEOUT_SECONDS` (default `300`) is that read gap, and
  `HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS` (default `10`) is how long to wait for
  the connection to open, so an unreachable host still fails in seconds.
- `HTTP_CONNECTION_RETRY_BACKOFF_SECONDS` (default `2`) is the first pause between
  retries, doubling each attempt up to 30 seconds. Pressing escape twice (within
  one second) ends a pause immediately. Set it `0` to retry with no pause.

## Use it

| Invocation | What it does |
|---|---|
| `dandy` | interactive REPL: every message is one agent turn |
| `dandy "fix the failing auth test"` | one turn, then exit; auto-saves a session named from the request |
| `dandy -r "keep going"` | one turn inside the most recently saved session, re-saved under the same name |
| `dandy -s` | list the saved sessions and exit |
| `dandy -s <row\|name>` | open the REPL with that session loaded (by its row in the `dandy -s` table, or by name) |
| `dandy -s <row\|name> "keep going"` | one turn inside that session, re-saved under the same name |
| `dandy -r` | open the REPL on the most recently saved session |
| `dandy --init` | explores the project and writes/refreshes `AGENTS.md` |

One-shot modes exit with code `1` when the turn (or the resume) failed, so they
script cleanly. The session commands have long and short one-shot flags
(`--new`/`-n`, `--sessions`/`-s`, `--resume`/`-r`, `--delete`/`-d`,
`--init`/`-i`, `--webview`/`-w`, `--mcp`/`-m` — `dandy -h` shows the full table;
`dandy -m <name> "<request>"` runs one turn with that MCP server activated).
In the REPL (every command has a one-letter short):

- `/init` (or `/i`) — create or refresh `AGENTS.md` (folded into the agent's system prompt)
- `/new [name]` (or `/n [name]`) — start a fresh conversation, optionally pre-named
- `/sessions [row|name]` (or `/s [row|name]`) — full-width table of the 30 most recent saved conversations with timestamps, numbered with `#1` (newest) on the bottom row (`#2` second most recent, etc.); with a row number or name, load that one
- `/session-all [row|name]` (or `/a [row|name]`) — table of *every* saved conversation (REPL-only); with a row number or name, load that one
- `/resume [row|name]` (or `/r [row|name]`) — load one back into the agent by its table row number or name (the most recently saved session if neither is given)
- `/delete <name>` (or `/d <name>`) — remove a saved conversation
- `/paste` (or `/p`) — paste multi-line text from stdin until Ctrl-D (REPL-only; no one-shot flag)
- `/webview` (or `/w`) — open the live local webview for `.dandy/` in your browser
- `/mcp [name]` (or `/m [name]`) — list the configured MCP servers with their connection state, or activate one by name and print what it offers
- `/quit` (or `/q`) — exit; **escape twice within one second** stops a running turn, or exits at the prompt

### Read the .dandy folder in your browser

While the REPL is running, Dandy automatically starts a read-only local webview
server on `127.0.0.1` (using an obscure high port and a per-session token) and prints
its URL on the welcome banner's `Version` line (`<version> · Webview http://127.0.0.1:<port>/?token=...`).
Click the link, run `/webview` (`/w`) inside the REPL, or run standalone
`dandy --webview` (`-w`) to open the browser reader directly — it autoloads the
current project's `.dandy/` folder immediately in Chrome, Edge, Firefox, and
Safari with zero permission prompts and a **↻ Refresh** button for live updates:

- **Sessions** — every saved conversation as a message thread (roles, tool calls
  with their arguments, embedded images and audio, token counts), searchable
- **Logs** — `logs/errors.log` split into one card per entry, plus
  flight-recorder dumps from failed turns
- **Attachments** — sizes plus image, audio, video, and text previews
- **Recordings** — recordings rendered inline, JSON recordings pretty-printed
- **Skills and any other non-secret file** — shown as plain text (`dandy.json` and
  `*.env` files are excluded so secrets are never exposed over HTTP)

It follows your browser's **light/dark setting automatically**, and the header's
**◐ Theme** button cycles system → light → dark, remembering your pick and
re-styling live if you stay on `system` and change the OS setting. The header's
**Choose another folder** button (and drag-and-drop) still lets you inspect any
other `.dandy` folder from disk.

While it works, the CLI prints a running story (`Executing ↳ pytest -q`,
`Reading ↳ src/foo.py lines 1-60`, ...), renders the final answer as markdown with
clickable file links, and lists Added/Modified/Removed files when it changed any.
Every turn — success, stop, or error — saves the conversation (trimmed at the last
complete tool round) so a crash never leaves a session that fails on resume.

### Paste large text and files

Pasting multi-line text (or dragging a file) into the prompt works cleanly thanks
to the terminal's **bracketed paste** mode. A pasted block is captured as one unit
— it renders on the input line as a compact indicator (`⤶ 142 lines · 6.3 KB
pasted`) instead of every newline submitting the line, but the full text is sent
to the agent verbatim when you press enter. Terminals that do not speak bracketed
paste are still usable: the `/paste` (`/p`) command reads your text from stdin
until you press Ctrl-D and submits it as one message.

A path in your input is picked up as an attachment for that turn, but only when it is
written as a path and the file actually exists: it must contain a `/` (or `\`), or
start with `/`, `./`, `../` or `~/`. A bare word that happens to name a file is left
as prose, so `update README.md please` and `is 3.11 correct` reach the agent exactly
as you typed them. Comma-separated batches (`src/a.py,src/b.py`) attach every file in
the list, and punctuation around a path (`see (src/a.py)`, `src/a.py.`) does not hide
it. What is attached:)

- **Image and audio files** (`.png .jpg .jpeg .gif .webp` / `.mp3 .wav .ogg .m4a
  .flac`) are sent to the model as native vision/audio content, so a vision-capable
  model can actually see them. The file's magic header has to agree with its
  extension; a file that only claims to be an image is attached as a project file
  instead of being rejected by the provider.
- **Any other file** is copied into `<project>/.dandy/attachments/` (a gitignored
  timestamped copy) and the agent is handed the saved path to read with its own
  `read_file` tool.

Media copies too: an attached image or audio file is copied into
`attachments/` and the conversation stores that *path*, encoding the payload
from disk when the request is built. A saved session therefore stays small no
matter how many screenshots you attach, and deleting the file you pointed at
never strands the conversation.

Empty files and anything over 25 MB are reported as `Not attached:` and skipped rather
than sent — the same limits the agent's own `view_image` and `listen_audio` tools
enforce. Every attachment prints a quiet grey line about what it did.

For example, drop a screenshot and a log into the prompt with a one-line request:
`"why is this failing? ./error.log ./shot.png"`.

## Where it keeps state

Everything lives under `<project>/.dandy/`, gitignored by default (while the webview
HTML interface is served in memory by `WebviewServer`):

```text
.dandy/
 ├── agent/sessions/<name>.json    one file per saved conversation
 ├── attachments/                  timestamped copies of files pasted into a turn
 ├── mcp/resources/                images, audio, and resource blobs a server returned
 ├── recordings/                   optional recording renders
 ├── logs/errors.log               failures as text entries with session/turn correlation (rotates at 1 MB)
 ├── logs/flight-*.json            recorder event dumps from failed turns (newest 20 kept)
 └── dandy.json                    optional project-scoped settings
```

Anything in those directories older than `ARTIFACT_MAX_AGE_DAYS` (14 days) is
pruned when the CLI starts, and the newest 20 flight dumps are the only ones
kept, so a project you drive for months does not accumulate every attachment
copy, browser profile, screenshot, and failure dump it ever made.

The coding agent also reads **skills** from `<project>/.dandy/skills/<name>/SKILL.md`
(project) and `~/.config/dandy/skills/<name>/SKILL.md` (global; project wins name
collisions) and folds them into its system prompt — see
[The CLI Agent - Skills](../user_guide/cli_agent.md#skills). It also consumes **MCP
servers** declared in the `MCP_SERVERS` setting, activating each one only when the model
asks — see [MCP Servers](../user_guide/mcp.md).
