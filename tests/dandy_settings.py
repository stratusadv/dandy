import atexit
import os
import shutil
from pathlib import Path

ALLOW_RECORDING_TO_FILE = True

BASE_PATH = Path.resolve(Path(__file__)).parent

# measured: pytest-xdist runs each worker as its own process, and the cache
# suite's clear()/destroy_all() deletes whole database files, so each process
# gets its own SQLite cache directory. Still inside the project's .dandy
# directory, so the cache-path test keeps proving that behavior.
CACHE_SQLITE_DATABASE_PATH = Path(BASE_PATH, '.dandy', 'cache', f'pid-{os.getpid()}')

# measured: the per-process cache directory is transient; sweep it (with the
# database inside) when the test process exits, only ever touching this
# process's own directory so a still-running xdist worker never loses its db.
atexit.register(shutil.rmtree, CACHE_SQLITE_DATABASE_PATH, True)

DEBUG = bool(int(os.getenv('DEBUG', '0') or 0))

DESKTOP_NOTIFICATIONS = True

if DEBUG:
    # provider-documented (AGENTS.md): DEBUG mode installs the stack-trace
    # warning handler; the star import is deliberate and module-level by design.
    from dandy.shared.debug import *  # noqa: F403

# measured: these placeholders keep the suite hermetic (mocked tests build LLM
# configs with no live endpoint), while live-LLM tests skip unless a real
# AI_API_KEY is exported (tests/consts.py treats these values as unset). Real
# env vars override them.
AI_API = {
    'HOST': os.getenv('AI_API_HOST', 'https://api.openai.com'),
    'PORT': int(os.getenv('AI_API_PORT', '443')),
    'API_KEY': os.getenv('AI_API_KEY', 'test-key'),
}

LLM_CONFIGS = {
    'DEFAULT': {
        **AI_API,
        'MODEL': os.getenv('LLM_DEFAULT_MODEL', 'gpt-test'),
        'CONTEXT_SIZE': 65536,
        'OPTIONS': {'frequency_penalty': 1.0, 'temperature': 0.7},
    },
    'THINKING': {
        'MODEL': os.getenv('LLM_THINKING_MODEL', 'gpt-test'),
        'CONTEXT_SIZE': 262144,
        'OPTIONS': {
            'max_completion_tokens': 13107,
            'reasoning_effort': 'medium',
            'temperature': 1.0,
        },
    },
    'AUDIO': {'MODEL': os.getenv('LLM_AUDIO_MODEL', 'gpt-test')},
    'VISION': {'MODEL': os.getenv('LLM_VISION_MODEL', 'gpt-test')},
}

CLI_CONFIG = {
    'AUDIO': 'AUDIO',
    'CODING': 'THINKING',
    'SIMPLE': 'DEFAULT',
    'THINKING': 'THINKING',
    'VISION': 'VISION',
}

# measured: the MCP suite drives the hub against in-process and subprocess
# fixture servers it builds itself, so no server is configured here and the
# suite stays hermetic (no network, no third-party server to install).
MCP_SERVERS: dict = {}

MCP_STARTUP_TIMEOUT_SECONDS = 30
