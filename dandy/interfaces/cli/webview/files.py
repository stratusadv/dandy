"""The read-only file-access policy for the webview server.

What may be indexed or served is a security concern on its own: paths must
stay strictly inside the project's ``.dandy`` folder, config and secret files
are never exposed, and served media is typed so executable payloads download
instead of rendering.
"""

import mimetypes
from pathlib import Path, PurePosixPath

_EXECUTABLE_MEDIA_TYPES = frozenset(
    {
        'application/javascript',
        'application/xhtml+xml',
        'application/xml',
        'image/svg+xml',
        'text/html',
        'text/javascript',
        'text/xml',
    }
)

_TEXT_MEDIA_TYPES: dict[str, str] = {
    '.cfg': 'text/plain; charset=utf-8',
    '.ini': 'text/plain; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.log': 'text/plain; charset=utf-8',
    '.md': 'text/plain; charset=utf-8',
    '.toml': 'text/plain; charset=utf-8',
    '.yaml': 'text/plain; charset=utf-8',
    '.yml': 'text/plain; charset=utf-8',
}


def is_sensitive_filename(name: str) -> bool:
    """Return True for config/secret files that must never be indexed or served."""
    lower = name.lower()
    return lower == 'dandy.json' or lower.endswith('.env') or lower.startswith('.env.')


def resolve_dandy_file(dandy_root: Path, relative_path: str) -> Path | None:
    """Resolve a POSIX relative path strictly inside ``dandy_root``."""
    if not relative_path or '\x00' in relative_path or '\\' in relative_path:
        return None

    posix_path = PurePosixPath(relative_path)

    if posix_path.is_absolute() or any(part in {'', '.', '..'} for part in posix_path.parts):
        return None

    if is_sensitive_filename(posix_path.name):
        return None

    root = dandy_root.resolve()
    candidate = (root / Path(*posix_path.parts)).resolve()

    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None

    if is_sensitive_filename(candidate.name):
        return None

    return candidate


def guess_content_type(file_path: Path) -> str:
    suffix = file_path.suffix.lower()

    if suffix in _TEXT_MEDIA_TYPES:
        return _TEXT_MEDIA_TYPES[suffix]

    media_type, _encoding = mimetypes.guess_type(file_path.name)

    if not media_type:
        return 'application/octet-stream'

    if media_type.startswith('text/') or media_type in {
        'application/javascript',
        'application/xml',
    }:
        return f'{media_type}; charset=utf-8'

    return media_type


def is_executable_media_type(content_type: str) -> bool:
    media_type = content_type.split(';', 1)[0].strip().lower()

    return media_type in _EXECUTABLE_MEDIA_TYPES
