from dandy.domain.prompt.prompt import Prompt


def cli_usage_prompt() -> Prompt:
    """The full usage and configuration guide served by the dandy_cli skill."""
    return (
        Prompt(
            'You are answering questions about the Dandy CLI itself (the `dandy` '
            'command the user is talking to right now). Use the guide below; when a '
            'detail is not covered here, read the relevant source file named in the '
            'guide rather than guessing.'
        )
        .sub_heading('Running the CLI')
        .list(
            [
                (
                    '`dandy` opens the interactive REPL: every message you type goes to '
                    'the coding agent, which answers or edits the project with its tools.'
                ),
                (
                    '`dandy "<request>"` runs exactly one agent turn and exits with code 1 '
                    'when the turn failed or was stopped (so scripts can detect it).'
                ),
                (
                    'Press escape twice within one second to leave the REPL; mid-turn the '
                    'same double-escape stops the running turn. `/quit` (`/q`, or `/exit`) '
                    'also leaves.'
                ),
                (
                    'The agent can ask a question on screen with the `question` tool; type '
                    'the choice number or free text to answer, or double-escape to stop.'
                ),
                (
                    'Each keystroke shows inline `/` command suggestions and tab completes '
                    'the command word.'
                ),
                (
                    'A desktop notification fires when a request completes or a question '
                    'waits (opt out with `DESKTOP_NOTIFICATIONS = False`, or the env var '
                    '`DANDY_DESKTOP_NOTIFICATIONS=0`).'
                ),
            ]
        )
        .sub_heading('REPL Commands (each also has a one-letter short)')
        .list(
            [
                (
                    '`/init` (`/i`) - explore the project and write (or refresh) the '
                    'AGENTS.md instructions file at the project root.'
                ),
                (
                    '`/new [name]` (`/n`) - start a fresh conversation, optionally '
                    'pre-naming the session that will be saved.'
                ),
                (
                    '`/sessions [row|name]` (`/s`) - list the 30 most recent saved '
                    'sessions, or resume one by its table row number or name.'
                ),
                (
                    '`/session-all [row|name]` (`/a`) - the same table over every saved '
                    'session (REPL only).'
                ),
                (
                    '`/resume [row|name]` (`/r`) - resume the most recently saved session '
                    '(or one given by row/name).'
                ),
                '`/delete <name>` (`/d`) - delete a saved session.',
                (
                    '`/webview` (`/w`) - open the live local browser viewer (also shown '
                    "on the welcome banner) for the project's `.dandy` folder "
                    '(sessions, logs, skills).'
                ),
                (
                    '`/paste` (`/p`) - read multi-line text from stdin until Ctrl-D and '
                    'submit it as one message (fallback for terminals without bracketed '
                    'paste; real pastes land as one unit marked `⤶ N lines pasted`).'
                ),
            ]
        )
        .sub_heading('One-Shot Flags')
        .list(
            [
                (
                    'Every command except paste and quit has a long/short flag form: '
                    '`dandy --sessions` / `-s` prints the table; `-s <row|name>` opens '
                    'the REPL on that session; `-s <row|name> "<request>"` (or `-r '
                    '"<request>"` for the latest) runs one turn inside it and re-saves; '
                    '`--new [name]` / `-n` starts fresh; `--delete <name>` / `-d <name>` '
                    'deletes; `--webview` / `-w` opens the browser view; `--init` / `-i` '
                    'runs the AGENTS.md pass and exits 1 when the file was not written.'
                ),
                '`-h`/`--help` prints usage; `-v`/`--version` prints the version.',
            ]
        )
        .sub_heading('Sessions')
        .list(
            [
                (
                    'Every turn auto-saves the conversation to '
                    '`<project>/.dandy/agent/sessions/` as one JSON file per session; the '
                    'first turn auto-names it `YYYY-MM-DD-HH-MM-<slug>` from the request.'
                ),
                (
                    'Session files carry the last turn outcome (`success`/`error`/'
                    '`stopped`), the last error, a bounded turn log, and any quarantined '
                    'interrupted tool round; `/sessions` marks errored or stopped ones.'
                ),
                '`.dandy/` is added to the project .gitignore automatically.',
                (
                    'A failed turn also appends to `.dandy/logs/errors.log` and dumps the '
                    'recorder flight buffer to `.dandy/logs/flight-*.json`.'
                ),
            ]
        )
        .sub_heading('Settings & Configuration')
        .list(
            [
                (
                    'Config lives in a settings module named by the `DANDY_SETTINGS_MODULE` '
                    'env var (default `dandy_settings.py` in the project root; the CLI '
                    'creates one from its template when missing). It must define '
                    '`BASE_PATH`; everything else has defaults.'
                ),
                (
                    '`LLM_CONFIGS` is a dict of named configs with a required `DEFAULT`; '
                    'others inherit `HOST`/`PORT`/`API_KEY`/`CONTEXT_SIZE` from it. '
                    'Providers must be OpenAI-compatible chat completions. Keys: `HOST`, '
                    '`PORT`, `API_KEY`, `MODEL`, `CONTEXT_SIZE` (the compaction window), '
                    '`PROMPT_RETRY_COUNT`, and an `OPTIONS` dict of OpenAI request options '
                    '(`temperature`, `reasoning_effort`, `max_completion_tokens`, ...).'
                ),
                (
                    '`CLI_CONFIG` maps CLI roles to config names - `CODING` picks the '
                    'model the agent talks to you with right now (the welcome banner '
                    '`Config` line shows the resolved name and model).'
                ),
                (
                    'Other settings: `DEBUG = True` prints verbose tool-round tracing; '
                    '`LLM_STREAM_RESPONSES` (default True) toggles streaming; '
                    '`HTTP_CONNECTION_TIMEOUT_SECONDS` (read gap, default 300), '
                    '`HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS` (default 10), '
                    '`HTTP_CONNECTION_RETRY_COUNT`, `ALLOW_RECORDING_TO_FILE`.'
                ),
                (
                    'When no settings module is usable, settings fall back to JSON: first '
                    '`.dandy/dandy.json` in the project, then `~/.config/dandy/dandy.json` '
                    '(keys like `llm_configs`, `cli_config`, `base_path`).'
                ),
                (
                    'Env is loaded from `dandy.env` / `development.env` / `dev.env` / '
                    '`.env` beside the project; `AI_API_HOST`, `AI_API_KEY`, and '
                    '`AI_API_MODEL` feed the default template.'
                ),
            ]
        )
        .sub_heading('Skills')
        .list(
            [
                (
                    'Prompt-only skills are folders holding a `SKILL.md` in '
                    '`~/.config/dandy/skills/` (global) or `<project>/.dandy/skills/` '
                    '(project, which wins by name).'
                ),
                (
                    '`SKILL.md` is a `key: value` frontmatter block between `---` fences '
                    '(`name` defaulting to the folder, `description` required, `active` '
                    'defaulting true — a deprecated gate that only controls whether the '
                    "skill's tools are pre-wired) followed by a markdown body that is "
                    'the skill prompt.'
                ),
                (
                    'No skill prompt sits in the system prompt: every skill shows only '
                    'name and description until you call the `activate_skill` tool with '
                    'its name, which delivers its full prompt.'
                ),
                (
                    'This guide is itself the built-in `dandy_cli` skill; a user '
                    'SKILL.md named `dandy_cli` replaces it.'
                ),
            ]
        )
        .sub_heading('Extras')
        .list(
            [
                (
                    'A path mentioned in a message is attached to the turn when it is '
                    'written as a path (contains a slash, or starts with `/`, `./`, `../` '
                    'or `~/`) and the file exists: images and audio go natively into the '
                    'user message, other files are copied to `.dandy/attachments/` for you '
                    'to read. A bare filename is left as prose, so write `./notes.txt` or '
                    '`src/a.py` when you mean the file.'
                ),
                (
                    'The project AGENTS.md is folded into your system prompt; `/init` (or '
                    'the file being edited) updates it and the running conversation picks '
                    'the new content up without `/new`.'
                ),
            ]
        )
    )
