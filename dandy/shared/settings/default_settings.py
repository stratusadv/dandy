import os
from pathlib import Path

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME

ALLOW_RECORDING_TO_FILE: bool = False

BASE_PATH: Path | str = Path.cwd()

# Show the agent's browser window instead of running headless.
BROWSER_HEADED: bool = False

# Absolute path to a Chrome/Chromium/Edge/Brave executable; when unset the
# CLI searches PATH and the per-OS install locations (the DANDY_BROWSER_PATH
# environment variable wins over this setting).
BROWSER_PATH: str | None = None

CACHE_MEMORY_LIMIT: int = 1000
CACHE_SQLITE_DATABASE_PATH: Path | str = Path(BASE_PATH, DANDY_LOCAL_DIRECTORY_NAME)
CACHE_SQLITE_LIMIT: int = 10000

DEBUG: bool = False

# Ask the terminal for a desktop notification when a request completes or
# the agent parks a question. Even when true, the sequences are only sent
# after the terminal answers the OSC 633 support probe, so a terminal that
# breaks on them (e.g. Konsole) never receives them; set False to disable.
DESKTOP_NOTIFICATIONS: bool = True

FUTURES_MAX_WORKERS: int = 10

HTTP_CONNECTION_RETRY_COUNT: int = 4

# The first retry pause, doubling with each attempt up to the
# HTTP_RETRY_BACKOFF_MAX_SECONDS cap. Set to 0 to retry immediately again.
HTTP_CONNECTION_RETRY_BACKOFF_SECONDS: int = 2

# The read gap: seconds to wait for the next byte once the connection is open.
# With a streamed completion this only has to cover the gap between chunks; a
# provider that cannot stream spends its whole generation inside this number.
HTTP_CONNECTION_TIMEOUT_SECONDS: int | None = 300

# How long to wait for the connection to open. Kept short on purpose, so an
# unreachable host fails in seconds instead of waiting out the read timeout.
HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS: int | None = 10

# Stream the chat completion so the read timeout covers the gap between chunks
# instead of the whole generation. Set False for a provider whose chat
# completions endpoint does not support `stream: true`.
LLM_STREAM_RESPONSES: bool = True

LLM_CONFIGS = {
    'DEFAULT': {
        'HOST': os.getenv('AI_API_HOST'),
        'PORT': int(os.getenv('AI_API_PORT', '443') or 443),
        'API_KEY': os.getenv('AI_API_KEY'),
        'MODEL': os.getenv('AI_API_MODEL'),
        'CONTEXT_SIZE': 65536,
        'PROMPT_RETRY_COUNT': 2,
        'OPTIONS': {
            'frequency_penalty': None,
            'presence_penalty': None,
            'temperature': None,
            'top_p': None,
        },
    }
}

CLI_CONFIG = {
    'AUDIO': None,
    'CODING': 'DEFAULT',
    'SIMPLE': 'DEFAULT',
    'THINKING': 'DEFAULT',
    'VISION': None,
}

# MCP servers the CLI agent can consume, keyed by server name. An entry with
# "command" is a stdio server Dandy launches ("args", "env", "cwd" optional);
# an entry with "url" is a remote server ("transport": "http" (default) or
# "sse", "headers" optional). "description" tells the model what the server is
# for, "active: true" connects it at startup instead of on activation, and
# "disabled: true" keeps it unlisted. Values in "env" and "headers" expand
# "{env:NAME}" from the process environment so tokens stay out of the file.
# Example: MCP_SERVERS = {'docs': {'url': 'https://mcp.example.com/mcp',
#                                  'headers': {'Authorization': 'Bearer {env:DOC_TOKEN}'}}}
MCP_SERVERS: dict[str, dict] = {}

# How long a server gets to answer the handshake and its capability lists
# before Dandy gives up on it (a stdio server that never responds would
# otherwise hold the turn open).
MCP_STARTUP_TIMEOUT_SECONDS: int = 30

# Shell commands the run_tests tool runs per preset ('test', 'lint', 'docs'),
# taking precedence over auto-discovery (justfile recipe, pytest, npm test).
# Example: TEST_COMMANDS = {'test': 'just test', 'lint': 'just lint'}
TEST_COMMANDS: dict[str, str] = {}
