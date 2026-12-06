# Interfaces Layer

Interfaces are where the framework meets its users. Today there is one: the command-line
interface, a terminal REPL over the [CLI agent](../user_guide/cli_agent.md) built
on `blessed` (no other TUI dependencies).

The interfaces layer may depend on every other layer; nothing may depend on it. If you
build a new interface (an HTTP API, a notebook, a GUI), it goes here and talks to the
application layer through the same seams the CLI uses.

## Entry point

`dandy` on the command line. `dandy "do a thing"` runs one turn; `dandy -r
"do a thing"` runs one turn inside the latest saved session; `dandy -s` lists the
saved sessions, `dandy -s <name>` opens the REPL on that session, `dandy -r`
opens the REPL on the latest saved session, and
`dandy -s <name> "do a thing"` runs one turn inside it; `dandy` alone opens the
interactive REPL; `-h` and `-v` are handled before any settings load. Every
command has a long and a short one-shot flag (the `-h` table is generated from
the [command registry](#the-command-registry)).

::: dandy.interfaces.cli.main.main

## The CLI loop

`DandyCli` is the agent REPL: it owns the `CliAgent`, a `SessionStore`
(`SessionStore.for_project(...)`) over the project's `.dandy/agent/sessions/`, and the
TUI, and processes each typed message as an agent turn. The REPL auto-saves the
conversation after every turn; the commands are `/new [name]` (fresh conversation,
optionally pre-named), `/sessions [row|name]` (list the 30 most recent saved
sessions as a full-width numbered table with timestamps, `#1` (newest) on the bottom row, or load one by row
number or name), `/session-all [row|name]` (list every saved session — or load
one by row number or name, REPL-only),
`/resume [row|name]` (load one by row number or name, or the most recently
saved one if neither is given), `/delete <name>`, `/mcp [name]` (list the configured MCP
servers with their connection state, or activate one by name), and `/quit` (or `/exit`),
and every command also has a one-letter short (`/n`, `/s`, `/a`, `/r`, `/d`, `/m`, `/q` —
`/i` for `/init`); escape twice within one second stops a running turn and,
at the prompt, exits the REPL.
The welcome banner shows a `Config` line (the CLI's config name, its model,
and the settings source file), a `Project Dir` line with the `AGENTS.md` status,
a session-status line, and an `MCP Servers` line whenever any server is configured.

::: dandy.interfaces.cli.cli.DandyCli

::: dandy.interfaces.cli.tui.banner.session_banner_line

::: dandy.interfaces.cli.tui.banner.version_banner_line

::: dandy.interfaces.cli.tui.banner.config_banner_line

::: dandy.interfaces.cli.tui.banner.project_dir_banner_line

::: dandy.interfaces.cli.tui.banner.agents_md_status

::: dandy.interfaces.cli.tui.banner.mcp_banner_line

::: dandy.interfaces.cli.settings_bootstrap.check_or_create_settings

::: dandy.interfaces.cli.project_maintenance.ensure_dandy_gitignore

::: dandy.interfaces.cli.project_maintenance.prune_dandy_artifacts

### The .dandy folder browser

The REPL starts a read-only localhost [`WebviewServer`][dandy.interfaces.cli.webview.WebviewServer]
on an obscure high port and prints its URL on the welcome banner's `Version`
line (`<version> · Webview http://127.0.0.1:<port>`). `/webview` in the REPL
opens that running URL, and standalone `dandy --webview` (`-w`) serves `.dandy`
over localhost until Ctrl+C. Static file export helpers remain available for
writing a standalone `.dandy/dandy.html`.

::: dandy.interfaces.cli.webview.WebviewServer

::: dandy.interfaces.cli.webview.serve_webview

::: dandy.interfaces.cli.webview.webview_file_path

::: dandy.interfaces.cli.webview.write_webview_file

::: dandy.interfaces.cli.webview.open_webview

### The command registry

One table drives both surfaces: `CLI_COMMANDS` in `dandy/interfaces/cli/commands.py`
— a frozen `CliCommand` entry per command (name, one-letter short, long and
short one-shot flag, argument rule, description) — feeds the REPL dispatch (name
or short), tab completion, the one-shot flag parser (`parse_one_shot` in
`dandy/interfaces/cli/one_shot.py`), and the `-h` usage text, so the REPL and the
one-shot flags cannot drift.

::: dandy.interfaces.cli.commands.CliCommand

::: dandy.interfaces.cli.commands.CLI_COMMANDS

::: dandy.interfaces.cli.commands.resolve

::: dandy.interfaces.cli.commands.commands_matching_prefix

::: dandy.interfaces.cli.commands.flag_lookup

::: dandy.interfaces.cli.one_shot.parse_one_shot

::: dandy.interfaces.cli.one_shot.OneShotPlan

## The TUI

::: dandy.interfaces.cli.tui.tui.Tui

::: dandy.interfaces.cli.tui.printer.Printer

::: dandy.interfaces.cli.tui.story_progress.StoryProgress

::: dandy.interfaces.cli.tui.input_buffer.InputBuffer

::: dandy.interfaces.cli.tui.input_history.InputHistory

::: dandy.interfaces.cli.tui.input_keys.KeyRouter

::: dandy.interfaces.cli.tui.markdown.MarkdownRenderer
    options:
        members:
            - render
