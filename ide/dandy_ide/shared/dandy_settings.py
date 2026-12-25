import os
from pathlib import Path
from typing import Any

from dandy.shared.paths import DandyPaths


# Dynamic seam: runtime settings dict injected into dandy.shared.settings.configure_settings.
def build_runtime_settings(base_path: Path | None = None) -> dict[str, Any]:
    """Build the runtime settings mapping injected into Dandy via ``configure_settings``."""
    ai_api = {
        'HOST': os.getenv('AI_API_HOST', ''),
        'PORT': int(os.getenv('AI_API_PORT', '443') or 443),
        'API_KEY': os.getenv('AI_API_KEY', ''),
    }
    default_model = os.getenv('LLM_DEFAULT_MODEL', '')
    thinking_model = os.getenv('LLM_THINKING_MODEL', '') or default_model

    # verified-live: frequency_penalty > 0 penalizes repeated JSON/XML tokens in tool calls
    # and causes vLLM Qwen4 tool-parser 500 errors, so all configs omit frequency_penalty.
    llm_configs = {
        'DEFAULT': {
            **ai_api,
            'MODEL': default_model,
            'CONTEXT_SIZE': int(os.getenv('LLM_DEFAULT_CONTEXT_SIZE', '65536') or 65536),
            'OPTIONS': {},
        },
        'THINKING': {
            'MODEL': thinking_model,
            'CONTEXT_SIZE': int(os.getenv('LLM_THINKING_CONTEXT_SIZE', '262144') or 262144),
            'OPTIONS': {'reasoning_effort': os.getenv('LLM_REASONING_EFFORT', 'medium')},
        },
        'AUDIO': {'MODEL': os.getenv('LLM_AUDIO_MODEL', '')},
        'VISION': {'MODEL': os.getenv('LLM_VISION_MODEL', '')},
    }

    return {
        'ALLOW_RECORDING_TO_FILE': True,
        'BASE_PATH': Path.cwd() if base_path is None else Path(base_path),
        'CACHE_SQLITE_DATABASE_PATH': DandyPaths.llm_cache_dir() / f'pid-{os.getpid()}',
        'DEBUG': bool(int(os.getenv('DEBUG', '0') or 0)),
        'AI_API': ai_api,
        'DEFAULT_MODEL': default_model,
        'THINKING_MODEL': thinking_model,
        'LLM_CONFIGS': llm_configs,
        'AGENT_CONFIG': {
            'AUDIO': 'AUDIO',
            'CODING': 'THINKING',
            'SIMPLE': 'DEFAULT',
            'THINKING': 'THINKING',
            'VISION': 'VISION',
        },
        'MCP_SERVERS': {},
        'MCP_STARTUP_TIMEOUT_SECONDS': 30,
    }
