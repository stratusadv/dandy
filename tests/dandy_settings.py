import atexit
import os
import shutil
from pathlib import Path

ALLOW_RECORDING_TO_FILE = True

BASE_PATH = Path.resolve(Path(__file__)).parent

# Each test process (every pytest-xdist worker is one) gets its own SQLite
# cache directory, so a worker's clear()/destroy_all() can never delete the
# database file another worker is mid-test using. Still inside the project's
# .dandy directory, so the cache-path test keeps proving that behavior.
CACHE_SQLITE_DATABASE_PATH = Path(BASE_PATH, '.dandy', 'cache', f'pid-{os.getpid()}')

# The per-process cache directory is transient; sweep it (with the database
# inside) when the test process exits, only ever touching this process's own
# directory so a still-running xdist worker never loses its database.
atexit.register(shutil.rmtree, CACHE_SQLITE_DATABASE_PATH, True)

DEBUG = bool(int(os.getenv('DEBUG', '0') or 0))

DESKTOP_NOTIFICATIONS = True

if DEBUG:
    # DEBUG mode installs the stack-trace warning handler; the star import is
    # deliberate and module-level by design (see dandy/shared/debug.py).
    from dandy.shared.debug import *  # noqa: F403

# These defaults keep the test suite hermetic: hermetic (mocked) tests can build
# LLM configs without a live endpoint, while live-LLM tests still skip unless a
# real AI_API_KEY is exported (see tests/consts.py). Real env vars override them.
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
