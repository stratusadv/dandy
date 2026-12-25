"""A prompt-cache partition key derived from where a project lives.

Providers that shard or bill their prompt cache by a request key reuse a cached
entry only for requests carrying the same key, so a key that moves between
requests guarantees a miss. Deriving it from the project root (plus the LLM
config name, which selects the model the entry belongs to) keeps one project's
entries from displacing another's while staying identical for every turn,
resume, and restart. The path is digested rather than sent as written: an
outbound request body then carries no username or mount layout, and the value
stays short whatever the path looks like.
"""

import hashlib
from pathlib import Path

PROMPT_CACHE_KEY_PREFIX = 'dandy'
PROMPT_CACHE_KEY_DIGEST_LENGTH = 16


def prompt_cache_key(project_base_path: Path | str, config_name: str = '') -> str:
    """The prompt cache partition for a project, optionally for one config in it."""
    resolved = str(Path(str(project_base_path)).expanduser()).replace('\\', '/').rstrip('/')
    seed = f'{resolved}\n{config_name}' if config_name else resolved
    digest = hashlib.sha256(seed.encode('utf-8')).hexdigest()[:PROMPT_CACHE_KEY_DIGEST_LENGTH]

    return f'{PROMPT_CACHE_KEY_PREFIX}-{digest}'
