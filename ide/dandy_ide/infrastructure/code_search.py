import os
from pathlib import Path
import re

from dandy_ide.domain.explorer.search import RepoSearchMatch, RepoSearchResult

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        '.git',
        '.venv',
        'venv',
        'node_modules',
        '__pycache__',
        '.pytest_cache',
        '.mypy_cache',
        '.ruff_cache',
        '.hypothesis',
        '.import_linter_cache',
        '.tox',
        '.nox',
        'htmlcov',
        '.next',
        '.nuxt',
        '.turbo',
        '.dandy-ide',
        '.dandy',
        'dist',
        'build',
        'screenshots',
    }
)
_SKIP_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        '.png',
        '.jpg',
        '.jpeg',
        '.gif',
        '.webp',
        '.ico',
        '.bmp',
        '.zip',
        '.gz',
        '.tar',
        '.xz',
        '.bz2',
        '.7z',
        '.pdf',
        '.ttf',
        '.otf',
        '.woff',
        '.woff2',
        '.pyc',
        '.pyo',
        '.so',
        '.dylib',
        '.dll',
        '.exe',
        '.db',
        '.sqlite',
        '.sqlite3',
        '.wasm',
        '.mp3',
        '.mp4',
        '.wav',
        '.ogg',
    }
)
_MAX_FILE_BYTES = 512 * 1024


class DiskCodeSearchRepository:
    """Fast pure-Python cross-file text search confined to a project root."""

    def search(
        self, root_path: str, query: str, *, case_sensitive: bool = False, max_matches: int = 200
    ) -> RepoSearchResult:
        if not query or not root_path:
            return RepoSearchResult()
        root = Path(root_path).resolve()
        if not root.is_dir():
            return RepoSearchResult()

        needle = query if case_sensitive else query.casefold()
        needle_len = len(query)
        raw_needle: bytes | None = query.encode('utf-8') if case_sensitive else None
        raw_ci_pattern: re.Pattern[bytes] | None = (
            re.compile(re.escape(query.encode('ascii')), re.IGNORECASE)
            if not case_sensitive and query.isascii()
            else None
        )
        matches: list[RepoSearchMatch] = []
        files_searched = 0
        truncated = False

        # measured: os.scandir + string rel_path avoids Path.relative_to() and extra stat() syscalls,
        # and C-level bytes prefiltering skips UTF-8 decode and per-line casefold() on non-matching files.
        stack: list[tuple[str, str]] = [(str(root), '')]
        while stack:
            current_dir, rel_prefix = stack.pop()
            try:
                with os.scandir(current_dir) as entries_iter:
                    entries = list(entries_iter)
            except OSError:
                continue

            subdirs: list[tuple[str, str]] = []
            files: list[os.DirEntry[str]] = []
            for entry in entries:
                name = entry.name
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    if (
                        name not in _SKIP_DIRS
                        and not name.startswith('.git')
                        and not name.endswith('.egg-info')
                    ):
                        child_rel = f'{rel_prefix}/{name}' if rel_prefix else name
                        subdirs.append((entry.path, child_rel))
                else:
                    dot_index = name.rfind('.')
                    if dot_index != -1 and name[dot_index:].lower() in _SKIP_BINARY_EXTENSIONS:
                        continue
                    files.append(entry)

            files.sort(key=lambda item: item.name)
            for entry in files:
                try:
                    file_size = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
                if file_size == 0 or file_size > _MAX_FILE_BYTES:
                    continue
                abs_path = entry.path
                try:
                    with open(abs_path, 'rb') as handle:
                        raw = handle.read()
                except OSError:
                    continue
                if b'\x00' in raw[:4096]:
                    continue
                if raw_needle is not None:
                    if raw_needle not in raw:
                        files_searched += 1
                        continue
                elif raw_ci_pattern is not None and raw_ci_pattern.search(raw) is None:
                    files_searched += 1
                    continue
                try:
                    text = raw.decode('utf-8')
                except UnicodeDecodeError:
                    continue
                files_searched += 1
                if raw_needle is None and raw_ci_pattern is None and needle not in text.casefold():
                    continue
                rel_path = f'{rel_prefix}/{entry.name}' if rel_prefix else entry.name
                for line_number, line in enumerate(text.splitlines(), start=1):
                    haystack = line if case_sensitive else line.casefold()
                    col_index = haystack.find(needle)
                    if col_index < 0:
                        continue
                    matches.append(
                        RepoSearchMatch(
                            path=abs_path,
                            relative_path=rel_path,
                            line_number=line_number,
                            column=col_index + 1,
                            line_text=line,
                            match_length=needle_len,
                        )
                    )
                    if len(matches) >= max_matches:
                        truncated = True
                        return RepoSearchResult(
                            matches=tuple(matches),
                            files_searched=files_searched,
                            truncated=truncated,
                        )

            subdirs.sort(key=lambda item: item[1], reverse=True)
            stack.extend(subdirs)

        return RepoSearchResult(
            matches=tuple(matches), files_searched=files_searched, truncated=truncated
        )
