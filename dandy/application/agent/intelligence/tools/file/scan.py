import fnmatch
import os
from collections.abc import Iterator
from pathlib import Path

EXCLUDED_DIRECTORIES = {'.git', '.dandy', 'node_modules', '.venv', '__pycache__'}

MAX_FILE_SIZE_BYTES = 1_000_000
_BINARY_SNIFF_BYTES = 8192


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
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in EXCLUDED_DIRECTORIES)
        filenames.sort()

        current_dir = Path(dirpath)
        for filename in filenames:
            file_path = current_dir / filename
            if not matches_glob(file_path, root, include):
                continue

            try:
                if file_path.stat().st_size > MAX_FILE_SIZE_BYTES:
                    continue
            except OSError:
                continue

            yield file_path


def _read_non_binary_bytes(file_path: Path) -> bytes | None:
    try:
        with open(file_path, 'rb') as file_handle:
            head = file_handle.read(_BINARY_SNIFF_BYTES)
            if b'\x00' in head:
                return None

            if len(head) < _BINARY_SNIFF_BYTES:
                return head

            return head + file_handle.read()
    except OSError:
        return None


def read_text(file_path: Path) -> str | None:
    """Read a file's raw text verbatim; None when binary or not UTF-8.

    Used by the replace path, which must write the file back byte-for-byte
    except for the replacements (a line round trip would drop the trailing
    newline).
    """
    raw = _read_non_binary_bytes(file_path)
    if raw is None:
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
    raw = _read_non_binary_bytes(file_path)
    if raw is None:
        return None

    return raw.decode('utf-8', errors='ignore').splitlines()
