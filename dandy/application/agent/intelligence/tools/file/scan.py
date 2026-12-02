import fnmatch
from collections.abc import Iterator
from pathlib import Path

EXCLUDED_DIRECTORIES = {'.git', '.dandy', 'node_modules', '.venv', '__pycache__'}

MAX_FILE_SIZE_BYTES = 1_000_000


def is_excluded(file_path: Path) -> bool:
    if any(part in EXCLUDED_DIRECTORIES for part in file_path.parts):
        return True

    try:
        if file_path.stat().st_size > MAX_FILE_SIZE_BYTES:
            return True
    except OSError:
        return True

    return False


def matches_glob(file_path: Path, root: Path, include: str) -> bool:
    if not include or include == '*':
        return True

    try:
        relative = str(file_path.relative_to(root))
    except ValueError:
        relative = str(file_path)

    return fnmatch.fnmatch(file_path.name, include) or fnmatch.fnmatch(relative, include)


def walk_project_files(root: Path, include: str = '') -> Iterator[Path]:
    for file_path in sorted(root.rglob('*')):
        if file_path.is_dir() or is_excluded(file_path):
            continue

        if not matches_glob(file_path, root, include):
            continue

        yield file_path


def read_text(file_path: Path) -> str | None:
    """Read a file's raw text verbatim; None when binary or not UTF-8.

    Used by the replace path, which must write the file back byte-for-byte
    except for the replacements (a line round trip would drop the trailing
    newline).
    """
    try:
        raw = file_path.read_bytes()
    except OSError:
        return None

    if b'\x00' in raw[:8192]:
        return None

    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        return None


def read_text_lines(file_path: Path) -> list[str] | None:
    """Read a file's text lines; None when it is binary or unreadable.

    Undecodable bytes are ignored so text search still reports partial
    content; the replace path uses `read_text` instead, which is strict.
    """
    try:
        raw = file_path.read_bytes()
    except OSError:
        return None

    if b'\x00' in raw[:8192]:
        return None

    return raw.decode('utf-8', errors='ignore').splitlines()
