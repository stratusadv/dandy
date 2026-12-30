import contextlib
from datetime import datetime
import json
import os
from pathlib import Path
import re
from typing import Any

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy_ide.domain.diagnostics.models import DebugSnapshot
from dandy_ide.domain.diagnostics.report import serialize_debug_bundle

EXPORT_DIRECTORY_NAME = 'export'
DEBUG_EXPORT_PREFIX = 'debug-export-'

_SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    'api_key',
    'authorization',
    'bearer_token',
    'password',
    'secret',
    'token',
    'cookie',
    'private_key',
)
_SAFE_KEY_ALLOWLIST: frozenset[str] = frozenset(
    {'token_usage', 'input_tokens', 'output_tokens', 'tokens'}
)
_SECRET_VALUE_PATTERN = re.compile(
    r'(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}'
    r'|(sk-[A-Za-z0-9_-]{12,})'
    r'|(AIza[0-9A-Za-z\-_]{20,})'
    r'|(gh[pousr]_[A-Za-z0-9_]{20,})',
    re.IGNORECASE,
)


def redact_debug_value(value: Any, *, key_hint: str = '') -> Any:
    """Recursively strip secrets, API keys, and Bearer tokens from diagnostic payloads."""
    lowered_key = key_hint.lower()
    if lowered_key not in _SAFE_KEY_ALLOWLIST and any(
        token in lowered_key for token in _SENSITIVE_KEY_SUBSTRINGS
    ):
        return '<redacted>'
    if isinstance(value, str):
        return _SECRET_VALUE_PATTERN.sub(
            lambda match: f'{match.group(1)}<redacted>' if match.group(1) else '<redacted>', value
        )
    if isinstance(value, dict):
        return {str(key): redact_debug_value(val, key_hint=str(key)) for key, val in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_debug_value(item) for item in value]
    return value


def debug_export_directory(project_root: Path) -> Path:
    return project_root / DANDY_LOCAL_DIRECTORY_NAME / EXPORT_DIRECTORY_NAME


def export_debug_bundle(project_root: Path, snapshot: DebugSnapshot) -> Path:
    """Write a redacted JSON diagnostics bundle to ``<project>/.dandy/export/``."""
    export_dir = debug_export_directory(project_root)
    export_dir.mkdir(parents=True, exist_ok=True)
    if os.name == 'posix':
        with contextlib.suppress(OSError):
            export_dir.chmod(0o700)

    stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')
    target_path = export_dir / f'{DEBUG_EXPORT_PREFIX}{stamp}.json'
    if target_path.exists():
        suffix = 1
        while (export_dir / f'{DEBUG_EXPORT_PREFIX}{stamp}-{suffix}.json').exists():
            suffix += 1
        target_path = export_dir / f'{DEBUG_EXPORT_PREFIX}{stamp}-{suffix}.json'

    redacted = redact_debug_value(serialize_debug_bundle(snapshot))
    target_path.write_text(json.dumps(redacted, indent=2, default=str), encoding='utf-8')
    if os.name == 'posix':
        with contextlib.suppress(OSError):
            target_path.chmod(0o600)
    return target_path
