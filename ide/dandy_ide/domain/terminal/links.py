from dataclasses import dataclass
from pathlib import Path
import re

from dandy_ide.domain.terminal.cells import TerminalRow

_PYTHON_TRACEBACK_PATTERN = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+)')
_PATH_LINE_PATTERN = re.compile(
    r'(?P<path>(?:[A-Za-z]:[\\/]|[.~]?[\\/])?[A-Za-z0-9_.\-\\/]+\.[A-Za-z0-9_]{1,12})'
    r'(?::(?P<line>\d+)(?::(?P<col>\d+))?)?'
)
_URL_PATTERN = re.compile(r'https?://[^\s<>"\')]+')


@dataclass(frozen=True)
class TerminalLink:
    start_column: int
    end_column: int
    raw_text: str
    target_path: str | None = None
    line_number: int | None = None
    column_number: int | None = None
    url: str | None = None


def _resolve_candidate_path(raw_path: str, *, project_root: str, cwd: str) -> str | None:
    cleaned = raw_path.strip().strip('\'"()[]<>.,;')
    if not cleaned or '://' in cleaned:
        return None
    root_path = Path(project_root).resolve()
    base_dir = Path(cwd).resolve() if cwd else root_path
    candidate = Path(cleaned)
    search_targets = (
        (candidate,) if candidate.is_absolute() else (base_dir / candidate, root_path / candidate)
    )
    for target in search_targets:
        try:
            resolved = target.resolve()
        except OSError:
            continue
        if resolved.is_file() and resolved.is_relative_to(root_path):
            return str(resolved)
    return None


def find_links_in_row(row: TerminalRow, *, project_root: str, cwd: str = '') -> list[TerminalLink]:
    links: list[TerminalLink] = []
    occupied: list[tuple[int, int]] = []

    # 1. Explicit OSC 8 hyperlinks
    col = 0
    total_cols = len(row.cells)
    while col < total_cols:
        uri = row.cells[col].style.hyperlink
        if uri:
            start_col = col
            while col < total_cols and row.cells[col].style.hyperlink == uri:
                col += 1
            raw = ''.join(
                row.cells[index].character
                for index in range(start_col, col)
                if row.cells[index].width != 0
            )
            links.append(
                TerminalLink(start_column=start_col, end_column=col, raw_text=raw, url=uri)
            )
            occupied.append((start_col, col))
            continue
        col += 1

    text = row.plain_text(trim_trailing_spaces=False)

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= left or start >= right) for left, right in occupied)

    # 2. Python traceback pattern: File "path.py", line 42
    for match in _PYTHON_TRACEBACK_PATTERN.finditer(text):
        start, end = match.span()
        if _overlaps(start, end):
            continue
        resolved = _resolve_candidate_path(match.group('path'), project_root=project_root, cwd=cwd)
        if resolved is None:
            continue
        links.append(
            TerminalLink(
                start_column=start,
                end_column=end,
                raw_text=match.group(0),
                target_path=resolved,
                line_number=int(match.group('line')),
            )
        )
        occupied.append((start, end))

    # 3. Generic path[:line[:col]] links
    for match in _PATH_LINE_PATTERN.finditer(text):
        start, end = match.span()
        if _overlaps(start, end):
            continue
        resolved = _resolve_candidate_path(match.group('path'), project_root=project_root, cwd=cwd)
        if resolved is None:
            continue
        line_str = match.group('line')
        col_str = match.group('col')
        links.append(
            TerminalLink(
                start_column=start,
                end_column=end,
                raw_text=match.group(0),
                target_path=resolved,
                line_number=int(line_str) if line_str else None,
                column_number=int(col_str) if col_str else None,
            )
        )
        occupied.append((start, end))

    # 4. Plain HTTP(S) URLs
    for match in _URL_PATTERN.finditer(text):
        start, end = match.span()
        if _overlaps(start, end):
            continue
        links.append(
            TerminalLink(
                start_column=start, end_column=end, raw_text=match.group(0), url=match.group(0)
            )
        )
        occupied.append((start, end))

    links.sort(key=lambda item: item.start_column)
    return links


def link_at_column(
    row: TerminalRow, column: int, *, project_root: str, cwd: str = ''
) -> TerminalLink | None:
    for link in find_links_in_row(row, project_root=project_root, cwd=cwd):
        if link.start_column <= column < link.end_column:
            return link
    return None
