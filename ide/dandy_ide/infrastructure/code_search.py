import os
from pathlib import Path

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
        '.dandy-ide',
        '.dandy',
        'dist',
        'build',
        'screenshots',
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
        matches: list[RepoSearchMatch] = []
        files_searched = 0
        truncated = False

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                name for name in dirnames if name not in _SKIP_DIRS and not name.startswith('.git')
            )
            for filename in sorted(filenames):
                file_path = Path(dirpath) / filename
                try:
                    file_stat = file_path.stat()
                except OSError:
                    continue
                if file_stat.st_size == 0 or file_stat.st_size > _MAX_FILE_BYTES:
                    continue
                try:
                    raw = file_path.read_bytes()
                except OSError:
                    continue
                if b'\x00' in raw[:4096]:
                    continue
                try:
                    text = raw.decode('utf-8')
                except UnicodeDecodeError:
                    continue
                files_searched += 1
                try:
                    rel_path = file_path.relative_to(root).as_posix()
                except ValueError:
                    rel_path = filename
                abs_path = str(file_path)
                for line_number, line in enumerate(text.splitlines(), start=1):
                    haystack = line if case_sensitive else line.casefold()
                    idx = haystack.find(needle)
                    if idx < 0:
                        continue
                    matches.append(
                        RepoSearchMatch(
                            path=abs_path,
                            relative_path=rel_path,
                            line_number=line_number,
                            column=idx + 1,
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

        return RepoSearchResult(
            matches=tuple(matches), files_searched=files_searched, truncated=truncated
        )
