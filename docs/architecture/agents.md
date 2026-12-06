# How Agents Work

The agent subsystem is where Dandy's single-shot [Bots](../user_guide/bots.md) become
stateful, looping, project-aware workers: a base `Agent` that owns a conversation and
drives the [tool-calling loop](../user_guide/tool_calling.md), and the CLI's
`CliAgent`, the framework's own built-in agent.

**Lives in:** `dandy/application/agent/` (the use case: the base `agent.py`, the
universal toolset in `intelligence/tools/`, sessions in `session.py` /
`session_store.py` / `intel.py`, and the CLI's `CliAgent` in `cli/` with its bots and
prompts in `cli/intelligence/`) and `dandy/interfaces/cli/` (the front end that drives
it). It is its own [bounded context](../domain_model/contexts.md#5-the-cli-agent-own-context)
that consumes the core LLM context — the core stays free of CLI concerns.

## The vocabulary

| Term | Meaning |
|---|---|
| **run** | one autonomous drive: a request in, turns until the request is complete, the final result out |
| **turn** | one exchange: a message in, the agent works (possibly across many tool rounds), a final answer out; the conversation persists |
| **tool round** | one cycle of the model calling tools and the framework feeding results back |

A `run` is made of `turn`s; a `turn` is made of `tool round`s. Interactive use — a
human feeding one message at a time, like the CLI REPL — is a sequence of `turn`s;
the [CLI agent](../user_guide/cli_agent.md)'s `turn` is one such interactive turn.

## Anatomy of a turn

`Agent.turn(message)` (`dandy/application/agent/agent.py`) is the whole exchange:

```text
turn(message)
  │  1. stop-signal check (double-escape) → RunStoppedError
  │  2. _prepare_message(message)          ← subclass hook (a plain pass-through
  │                                          for the coding agent)
  │  3. _compact_history_for_next_message  ← history over 80% of the window?
  │                                          compact down to 70% (minus the
  │                                          incoming message's tokens)
  │  4. _ensure_history_fits               ← still over the whole window?
  │                                          AgentExternalError, no request sent
  ▼
bot.llm.tools.prompt_to_intel(
    prompt=message,
    tools=self.tools,
    intel_class=self.intel_class,
    message_history=self.history,          ← the persistent conversation
    replace_message_history=True,          ← rounds accumulate into it
    max_tool_iterations=self.max_tool_rounds,
)
  │  5. the tool loop: model → tool calls → results → model → ...
  ▼
The turn's result Intel
```

The conversation accumulates in `self.history` across turns; the incoming message is
only sent on the first LLM call of the turn, and every tool round after that runs on
the conversation alone.

## The base Agent

`Agent` (exported from the `dandy` root) wraps a Bot and owns the conversation:

```python
Agent(
    bot,  # the Bot that performs the work
    tools=None,  # the tool set every turn may call
    skills=None,  # skills registered on the bot at construction
    max_turns=None,  # the run() budget; None = unbounded
    max_tool_rounds=None,  # AGENT_MAX_TOOL_ROUNDS_DEFAULT: unlimited; a finite int caps it
    intel_class=None,  # per-turn result model; default AgentTurnIntel
)
```

- **`turn(message)`** — one exchange, as diagrammed above. Returns the turn's result
  Intel (`AgentTurnIntel` by default: `text` + `done`).
- **`run(request)`** — drives turns until completion: the first turn receives the
  request, later turns receive a continuation nudge. A turn is done when its result's
  `done` field is true or an `is_done` callback says so. `max_turns` exhausted →
  `AgentExternalError`; no `done` field and no `is_done` → `AgentUsageError`
  (fail fast — an agent that cannot tell when it is finished should not be running).
- **`clear()`** — fresh `MessageHistory`, `last_request = None`, `bot.reset()`.
  Subclasses call `super().clear()` first and then reset their own extras.

### Context management

The agent resolves its window once at construction: the bot's LLM config
`CONTEXT_SIZE`, falling back to `DEFAULT_CONTEXT_WINDOW` (65536). Before
every turn it compacts the history with the shared `compact_message_history`
([Options and Context](../user_guide/options_and_context.md)):

- **Trigger:** the history's estimated token count exceeds 80% of the window
  (`COMPACTION_TRIGGER_RATIO`) minus the incoming message's estimate.
- **Target:** compact down to 70% of the window (`COMPACTION_TARGET_RATIO`)
  minus the incoming message's estimate — the incoming prompt is part of the next
  request, so its tokens are reserved up front.
- **Fit check:** if history plus message still exceeds the *whole* window after
  compaction, `turn` raises `AgentExternalError` instead of sending a request the
  provider would 400.

The trigger sits above the target on purpose: a loop whose rounds keep re-adding about
what compaction just dropped does not re-compact on every round. The tool loop
compacts its own accumulated conversation as well, whenever its guard chain requests
it (the `ContextPressureGuard` fires the request once the conversation's estimated
token count passes the trigger), so an uncapped tool-calling session can never
overflow the window from either side.

### The tool round

The mechanics of the loop itself — execute-and-loop, the guard chain (the repeat
guard and the context-pressure guard), the 20,000-character result cap, on-demand
compaction — belong to the core and are covered
in [Tool Calling](../user_guide/tool_calling.md). The agent's contribution is the
cap: `max_tool_rounds` (default `AGENT_MAX_TOOL_ROUNDS_DEFAULT = None`, unlimited)
is passed as `max_tool_iterations`, so by default a model that keeps requesting
tools is bounded only by its guards; pass a finite `max_tool_rounds` to a
specific agent to burn a bounded number of rounds instead. The agent is also the guard seam: the agent
builds its guard set once per conversation (`guards=`, or the shipped
`RepeatGuard` + `ContextPressureGuard` pair when it is `None`), runs it in place
of the loop's own defaults on every turn (the same instances persist across the
conversation; `clear()` resets them), and
fans the guards out on the turn boundaries — `on_turn_start` before any LLM spend
and `on_turn_end` with the final result, a failure surfacing as
`AgentExternalError` and a turn-end note riding the next `run()` continuation.

### Sessions

Every agent can snapshot its conversation and restore it later, so a conversation can
outlive the process:

- **`save_session()`** returns an `AgentSession` — the full message history plus
  metadata (last request, model name, config name, estimated token count) and the
  turn audit trail (`last_turn_outcome`, `last_error`, a bounded `turn_log`, and
  the quarantined `interrupted_round`). Before
  snapshotting it drops an incomplete trailing tool round (a tool-call declaration
  whose results never arrived is invalid on the wire), so a crash mid-round never
  leaves a session that 400s at resume; the dropped messages are preserved in
  `interrupted_round` as evidence of the interrupted attempt.
- **`load_session(session)`** restores the history and the outcome metadata into a
  fresh `MessageHistory` and
  resets the bot, so the next `turn` continues exactly where the saved conversation
  left off.

The file side is `SessionStore` (`dandy/application/agent/session_store.py`): one JSON
record per named session under a directory, each record pairing the `AgentSession`
with a name and created/updated timestamps. `for_project(path)` targets
`<path>/.dandy/agent/sessions/` — agent-neutral, so any agent over the same project
shares the location. It also gives `list_sessions()`, `latest()`, `delete(name)`, and
`new_name(text)`, which derives a fresh non-colliding `YYYY-MM-DD-HH-MM-<slug>` name (40-char
slug, `-2`/`-3` on collision) from a piece of request text. The CLI keeps this state
out of version control: before any mode it ensures a git project's `.gitignore`
contains `.dandy/` (`ensure_dandy_gitignore` in `dandy/interfaces/cli/project_maintenance.py`),
appending the entry when missing; non-git directories are untouched.

## The CliAgent

`CliAgent` (`dandy/application/agent/cli/cli_agent.py`) is the CLI's child of
`Agent`: `bot=CodingBot()`, `tools=AGENT_TOOLS` plus the `question` tool,
`intel_class=DefaultIntel`. It is a plain child — the turn (compaction, the fit check,
the tool loop) and session save/load come from the base class unchanged. Two methods
manage the project's `AGENTS.md`:

- **`reload_agents_md()`** — re-reads the file and re-syncs it into the running
  conversation: rebuilds the bot's guidelines, the connector's system message, and the
  history's leading system message, so a regenerated file applies to the next turn
  without a `/new`.
- **`run_init_pass()`** — a fresh `InitBot` conversation that explores the project and
  writes (or refreshes) `AGENTS.md` at the project root, inlining the existing file
  into its prompt when one exists. It verifies the file was actually written (returns
  `None` otherwise) and, on success, calls `reload_agents_md()` so the new content is
  already in the system prompt.

## The bots

Three `Bot` subclasses in `dandy/application/agent/cli/intelligence/bots/`, each a plain class-attribute
configuration of the [service pattern](service_pattern.md):

| Bot | Role | LLM config | Purpose |
|---|---|---|---|
| `CodingBot` | Senior Software Engineer | `CODING` | the workhorse: implements the request with `AGENT_TOOLS` |
| `InitBot` | Project Documentation Engineer | `CODING` | the AGENTS.md generation pass |
| `SessionNamingBot` | Session Naming Assistant | `SIMPLE` | 8–10 word session titles (`SessionNameIntel`) |

Config names resolve through `get_cli_llm_config` (the settings `CLI_CONFIG` map,
falling back to `DEFAULT`). The CLI system prompt is a fixed six-section document —
`## Role`, `## Task`, `## Guidelines`, `## Project Instructions`, `## Environment`,
then the `## Skills` section appended by `LlmService.build_system_prompt`.
`CodingBot` folds the project's `AGENTS.md` into that template as the
**Project Instructions** section (`dandy/application/agent/cli/agents_md.py`:
`read_agents_md` + `agents_md_section`, which strips the document's leading H1
title and demotes its headings two levels — fence-aware — so the embedded tree can
only nest under its section). `InitBot` deliberately does not
— it is the bot that *writes* the file.

## The toolset

`AGENT_TOOLS` (`dandy/application/agent/intelligence/tools/`) is the core tool-calling machinery
pointed at a project-aware toolset:

```python
AGENT_TOOLS = [
    *CODE_EDITING_TOOLS,
    *SEARCH_TOOLS,
    *COMMAND_TOOLS,
    *GIT_TOOLS,
    *TESTING_TOOLS,
    *CLOCK_TOOLS,
]
```

| Group | Tools |
|---|---|
| `CODE_EDITING_TOOLS` | `list_directory`, `read_file` (single path, a batched `file_paths` list with per-file sections, or `count_lines`), `write_file`, `edit_file`, `delete_file`, `create_directory`, `search_and_replace` (repo-wide replacement; dry-run by default, `include` glob scoping) |
| `SEARCH_TOOLS` | `search_files` (grep-style with grep ergonomics: `include` glob, `context_lines`, `count`, `files_only`, `invert`; skips `.git`/`.dandy`/`node_modules`/`.venv`/`__pycache__`, 1 MB file and 300-char line caps, 20,000-char result cap) |
| `COMMAND_TOOLS` | `run_command` (shell, 120 s default timeout, no user confirmation; output keeps its first and last lines around an omission marker so failure summaries survive; `background: true` returns a job id), `job_output` / `kill_job` (poll or stop a background job) |
| `GIT_TOOLS` | `git_status` (`git status --short`), `git_diff`, `git_log` (`--oneline` history with `limit`/`path`/`since`), `git_show` (a commit, or `revision:path` file contents — read-only) |
| `TESTING_TOOLS` | `run_tests` (runs the project's `test`/`lint`/`docs` checks: the `TEST_COMMANDS` setting, a justfile recipe, pytest detection, then an npm test script; `target` appends a path or test id; failing-test ids are listed up front) |
| `CLOCK_TOOLS` | `get_time` (local date and time, or a named IANA timezone such as `UTC`) |

Groups beyond `AGENT_TOOLS` stay opt-in so a library agent (and the `InitBot`
pass) gets exactly the set above: `CliAgent` adds `BROWSER_TOOLS` and
`WEB_TOOLS` (`web_fetch` — plain-HTTP page reads with the chrome scrubbed out,
markdown or text, optional `select` element filter) to its own tool list, and
`VISION_TOOLS`/`AUDIO_TOOLS` only when a `VISION`/`AUDIO` CLI config resolves.
The HTML extraction `web_fetch` uses lives in
`intelligence/tools/web/extract/`, and the browser tool's no-browser fallback
is a thin caller of it, so the repo has one HTML reader.

Three rules make the toolset safe to run unattended:

- **Project-relative paths.** Every path resolves against the session's `project_base_path`
  via `resolve_path` (`intelligence/tools/paths.py`); absolute (and `~`) paths are honoured
  as given, and results are reported project-relative when they are inside the project,
  absolute otherwise (`to_display_path`).
- **No raises.** Every `handle()` is wrapped in the `tool_error` decorator
  (`intelligence/tools/tool_errors.py`), so an unexpected error comes back to the model as an
  `Error ...: ...` string it can react to instead of killing the loop.
- **Shared subprocess primitive.** `run_command` and the git tools call
  `self.run_subprocess(...)` (the shared kernel's subprocess helper): exit-code line,
  a 20,000-character output cap that keeps the first and last lines around an
  omission marker (failure summaries live at the end of long output), and
  `stop_signal` polling so a double-escape interrupts a
  running command.

Every tool also sets an `action_label` plus an
`action_output(**args)` override, which is what the TUI's story renders — "Reading
src/foo.py lines 1-10", "Executing pytest -q" — so the user sees exactly what each
round is doing.

## Sessions on disk

The pieces, from `dandy/application/agent/intel.py` and `session.py`:

- **`AgentSession`** — the snapshot: `messages`, `last_request`, `model`, `config`,
  `token_count`, plus the audit trail: `last_turn_outcome`, `last_error`,
  `turn_log`, `interrupted_round`.
- **`TurnErrorIntel`** — what went wrong in a turn: exception type, message, capped
  traceback, turn number, phase, timestamp.
- **`TurnOutcomeIntel`** — one entry in the session's bounded log of turn outcomes.
- **`SessionRecord`** — the on-disk shape: a named, timestamped `AgentSession`
  (one JSON file per session under `.dandy/agent/sessions/`, written atomically).
- **`SessionNameIntel`** — the AI-generated title used to name a new session.
- **`DandyCliSession`** (`session.py`) — the module-level `session` singleton holding
  `project_base_path` (set by the CLI entry point from the working directory) and
  derived paths (`agents_md_path`, the `.dandy` directory). This is the sandbox root
  the tools resolve against.

## The CLI wiring

`DandyCli` (`dandy/interfaces/cli/cli.py`) is the front end: it owns a `CliAgent`,
a `SessionNamingBot`, and a `SessionStore.for_project(session.project_base_path)`.
Every non-command message is exactly one `agent.turn`:

```text
user input
  │  '/' → command handler
  ▼
process_agent_input
  │  stop_signal.clear()
  │  agent.turn(user_input, progress_callback=story update, verbose_callback=DEBUG)
  │      success → final answer through MarkdownRenderer
  │      RunStoppedError → "Run stopped."
  │      other error → printed, turn marked failed
  ▼
finally: _save_session_after_turn
  │  first turn: name the session — SessionNamingBot title (falls back to the
  │  request text), then SessionStore.new_name → YYYY-MM-DD-HH-MM-<slug>
  │  every turn: store.save(active_name, agent.save_session())
  ▼
next prompt
```

The save is in a `finally` block on purpose: a turn saves regardless of outcome
(success, stop, or error), so the conversation always survives the process.

- **Commands:** `/init` (the AGENTS.md generation pass), `/new [name]` (fresh
  conversation, optionally pre-naming its session), `/sessions [name]` (a
  numbered table of session names, most recently updated last so the newest
  session is on the bottom row, or — with a name — loads that session),
  `/resume [name]` (the most recently saved session if no name is given),
  `/delete <name>`,
  `/quit`/`/exit` (anything else reports "Unknown command"); every command also
  has a one-letter short (`/i`, `/n`, `/s`, `/r`, `/d`, `/q`), all read from the
  shared `CLI_COMMANDS` registry in `dandy/interfaces/cli/commands.py`.
- **One-shot mode:** `dandy "<request>"` runs the same `process_user_input` path for a
  single turn (auto-saving a new session named from the request); the process exits
  with code 1 when the turn failed. `dandy -r "<request>"` loads the most
  recently saved session, runs the one turn inside it, and re-saves it under the same
  name. `dandy -s` lists the saved sessions, `dandy -s <name>` opens the REPL on that
  session, `dandy -r` opens the REPL on the most recently saved session, and
  `dandy -s <name> "<request>"` runs the one turn inside it (the other
  commands have long and short flags too: `--new`/`-n`, `--resume`/`-r`,
  `--delete`/`-d`, `--init`/`-i`). `dandy --init` runs the AGENTS.md pass and exits 1 when the file was not
  written.
- **Stopping:** pressing **escape twice within one second** sets the shared
  `stop_signal`; the agent, the tool loop, the LLM connector, and any running
  subprocess all poll it at safe checkpoints and stop (a request already on the
  wire runs to its next checkpoint). At the prompt, the same gesture exits the REPL.
- **The TUI:** story beats from the `progress_callback` render the running narrative
  (compaction, each tool execution); the final answer renders through the
  dependency-free `MarkdownRenderer`. `DEBUG = True` in settings adds one verbose line
  per tool-round event.

## Where to read next

- [Agent](../user_guide/agent.md) — the user-facing API for `turn`, `run`, and
  sessions.
- [The CLI Agent](../user_guide/cli_agent.md) — the CLI from the user's side:
  commands, the TUI, sessions.
- [Tool Calling](../user_guide/tool_calling.md) — the execute-and-loop mechanics the
  agent's tool rounds run on.
- [Options and Context](../user_guide/options_and_context.md) — `CONTEXT_SIZE`,
  token estimation, and compaction.
- [Anatomy of an LLM Call](data_flow.md) — what happens inside each LLM call of a
  tool round.
- [Bounded Contexts](../domain_model/contexts.md#5-the-cli-agent-own-context) —
  why the CLI agent is its own context.
