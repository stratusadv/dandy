# Configuration

All runtime configuration flows from one place: the **settings module**, loaded once at
import time by the `DandySettings` singleton (`dandy/shared/settings/settings.py`).

## The settings module

The module named by `DANDY_SETTINGS_MODULE` (default: `dandy_settings` in the working
directory) must define `BASE_PATH`; everything else falls back to
`dandy/shared/settings/default_settings.py`.

```python title="dandy_settings.py"
import os
from pathlib import Path

BASE_PATH = Path.resolve(Path(__file__)).parent

LLM_CONFIGS = {
    'DEFAULT': {
        'HOST': 'https://api.openai.com',
        'PORT': 443,
        'API_KEY': os.getenv('OPENAI_API_KEY'),
        'MODEL': 'gpt-6-luna',
        'CONTEXT_SIZE': 1050000,  # GPT-6 Luna's 1.05M-token window (cap lower to control cost)
    },
    'THINKING': {
        'MODEL': 'gpt-6-sol'
        # HOST / PORT / API_KEY inherited from DEFAULT
    },
}

AGENT_CONFIG = {'CODING': 'DEFAULT'}
ALLOW_RECORDING_TO_FILE = True
DEBUG = False
```

| Setting | Required | Meaning |
|---|---|---|
| `BASE_PATH` | yes | Project root, as a `Path`. |
| `LLM_CONFIGS` | yes (`DEFAULT` entry) | Named endpoint configs: `HOST`, `PORT`, `API_KEY`, `MODEL`, optional `CONTEXT_SIZE`, `OPTIONS` (the OpenAI chat-completion parameters), and `PROMPT_RETRY_COUNT`. Non-`DEFAULT` entries inherit missing credentials from `DEFAULT`. |
| `CONTEXT_SIZE` | no | The model's context window in tokens. Drives agent history compaction (70% target). See [Options and Context](../user_guide/options_and_context.md). |
| `AGENT_CONFIG` | no | Maps agent task names (`CODING`, `SIMPLE`, `THINKING`, `VISION`, `AUDIO`) to `LLM_CONFIGS` entries. Resolved via `get_agent_llm_config()` / `has_agent_llm_config()`. |
| `MCP_SERVERS` | no | MCP servers the agent can consume, keyed by server name: a `command` entry is a stdio server Dandy spawns, a `url` entry is a remote one. See [MCP Servers](../user_guide/mcp.md). |
| `MCP_STARTUP_TIMEOUT_SECONDS` | no (`30`) | How long an MCP server gets to answer the handshake and its capability lists. |
| `ALLOW_RECORDING_TO_FILE` | no (`False`) | Persist recordings to `{BASE_PATH}/.dandy/recordings/`. |
| `DEBUG` | no (`False`) | Installs a warning handler that prints full stack traces for LLM retry/validation issues. |
| `CACHE_SQLITE_DATABASE_PATH` | no | Where `SqliteCache` stores its database. |

## Provider requirements

`LlmConfig` fixes the request path to `v1/chat/completions`: **OpenAI-compatible chat
completions only**. Any host implementing that endpoint works — OpenAI, vLLM, litellm,
local gateways. Response parsing reads `choices[0].message.content` (and
`choices[0].message.tool_calls` when tools are in play).

## The `dandy.json` fallback

If no usable settings module imports, the framework falls back to JSON:
`.dandy/dandy.json` in the working directory, then `~/.config/dandy/dandy.json` in the
user's home directory (resolved with `expanduser`, so on Windows it is
`%USERPROFILE%\.config\dandy\dandy.json`). Top-level keys, config names, config fields,
and `AGENT_CONFIG` entries are read case-insensitively (upper-cased on load); `OPTIONS`
sub-keys stay lowercase because they are `LlmOptions` field names; `BASE_PATH` /
`CACHE_SQLITE_DATABASE_PATH` strings become absolute paths; a missing `BASE_PATH`
defaults to the working directory.

Hosts such as **Dandy IDE** (`dandy-ide`) can also supply settings programmatically via
`configure_settings(...)` without mutating `sys.path`.

## Environment variables

The settings module conventionally reads secrets from the environment (see above).
`load_dandy_env()` (`dandy/shared/env.py`) loads `<project>/.dandy/.env`,
`dandy.env`, `development.env`, `dev.env`, `.env`, and `~/.config/dandy/.env` in
precedence order without overriding variables already set in the process environment.

!!! note

    The settings singleton loads once per process. Call `configure_settings(...)` or
    restart the process after changing environment variables.
