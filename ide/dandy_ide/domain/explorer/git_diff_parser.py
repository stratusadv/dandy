from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
import re

from dandy_ide.domain.explorer.git_models import GitAheadBehind

EXPLORE_MODE_FILES = 'files'
EXPLORE_MODE_CHANGES = 'changes'
EXPLORE_MODE_HISTORY = 'history'
EXPLORE_MODES: tuple[str, ...] = (EXPLORE_MODE_FILES, EXPLORE_MODE_CHANGES, EXPLORE_MODE_HISTORY)

CHANGE_SCOPE_STAGED = 'staged'
CHANGE_SCOPE_UNSTAGED = 'unstaged'
CHANGE_SCOPE_UNTRACKED = 'untracked'
CHANGE_SCOPES: tuple[str, ...] = (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNSTAGED,
    CHANGE_SCOPE_UNTRACKED,
)

SCOPE_TITLES: dict[str, str] = {
    CHANGE_SCOPE_STAGED: 'STAGED',
    CHANGE_SCOPE_UNSTAGED: 'UNSTAGED',
    CHANGE_SCOPE_UNTRACKED: 'UNTRACKED',
}

DIFF_KIND_CONTEXT = 'context'
DIFF_KIND_ADD = 'add'
DIFF_KIND_REMOVE = 'remove'
DIFF_KIND_HUNK = 'hunk'
DIFF_KIND_META = 'meta'

STATUS_LABELS: dict[str, str] = {
    'M': 'Modified',
    'A': 'Added',
    'D': 'Deleted',
    'R': 'Renamed',
    'C': 'Copied',
    'T': 'Type Changed',
    'U': 'Conflicted',
    '?': 'Untracked',
}

_DIRECTORY_STATUS_PRIORITY: dict[str, int] = {
    'U': 4,
    'D': 3,
    'M': 2,
    'R': 2,
    'T': 2,
    'A': 1,
    'C': 1,
    '?': 1,
}


def aggregate_directory_statuses(status_by_path: Mapping[str, str]) -> dict[str, str]:
    directory_status: dict[str, str] = {}
    for raw_path, status_code in status_by_path.items():
        normalized = raw_path.replace('\\', '/').strip('/')
        if not normalized:
            continue
        priority = _DIRECTORY_STATUS_PRIORITY.get(status_code, 2)
        parts = normalized.split('/')
        ancestor_end = len(parts) if raw_path.endswith(('/', '\\')) else len(parts) - 1
        for depth in range(1, ancestor_end + 1):
            ancestor = '/'.join(parts[:depth])
            existing = directory_status.get(ancestor)
            if existing is None or priority > _DIRECTORY_STATUS_PRIORITY.get(existing, 0):
                directory_status[ancestor] = status_code
    return directory_status


UNMERGED_PAIRS: frozenset[str] = frozenset({'DD', 'AU', 'UD', 'UA', 'DU', 'AA', 'UU'})

_HUNK_HEADER_PATTERN = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


def _unquote_git_path(raw_path: str) -> str:
    stripped = raw_path.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        return stripped[1:-1].replace('\\"', '"').replace('\\\\', '\\')
    return stripped


@dataclass(frozen=True)
class GitChangeItem:
    path: str
    status_code: str
    scope: str
    original_path: str | None = None
    modified_at: float | None = None

    @property
    def key(self) -> str:
        return f'{self.scope}:{self.path}'

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def directory(self) -> str:
        parent = Path(self.path).parent
        if str(parent) in ('', '.'):
            return ''
        return parent.as_posix()

    @property
    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status_code, 'Changed')


@dataclass(frozen=True)
class GitStatusResult:
    sequence: int
    timestamp: float
    changes: tuple[GitChangeItem, ...]
    root: str
    is_git_repo: bool = True
    branch: str | None = None
    ahead_behind: GitAheadBehind = field(default_factory=GitAheadBehind)
    ignored_paths: frozenset[str] = frozenset()
    indexed_files: tuple[str, ...] | None = None


@dataclass(frozen=True)
class DiffLine:
    kind: str
    text: str
    old_line: int | None = None
    new_line: int | None = None


@dataclass(frozen=True)
class ParsedDiff:
    lines: tuple[DiffLine, ...] = ()
    additions: int = 0
    deletions: int = 0
    hunk_indices: tuple[int, ...] = ()
    is_binary: bool = False

    @property
    def max_line_length(self) -> int:
        return max((len(diff_line.text) for diff_line in self.lines), default=0)


def parse_porcelain_status(status_output: str) -> tuple[GitChangeItem, ...]:
    staged_items: list[GitChangeItem] = []
    unstaged_items: list[GitChangeItem] = []
    untracked_items: list[GitChangeItem] = []

    for raw_line in status_output.splitlines():
        if len(raw_line) < 4:
            continue
        index_code = raw_line[0]
        worktree_code = raw_line[1]
        pair_code = index_code + worktree_code
        payload = raw_line[3:]

        if pair_code == '!!':
            continue
        if pair_code == '??':
            clean_path = _unquote_git_path(payload)
            if clean_path:
                untracked_items.append(
                    GitChangeItem(path=clean_path, status_code='?', scope=CHANGE_SCOPE_UNTRACKED)
                )
            continue

        original_path: str | None = None
        if ' -> ' in payload and (index_code in ('R', 'C') or worktree_code in ('R', 'C')):
            source_part, target_part = payload.split(' -> ', 1)
            original_path = _unquote_git_path(source_part)
            clean_path = _unquote_git_path(target_part)
        else:
            clean_path = _unquote_git_path(payload)

        if not clean_path:
            continue

        if pair_code in UNMERGED_PAIRS:
            unstaged_items.append(
                GitChangeItem(
                    path=clean_path,
                    status_code='U',
                    scope=CHANGE_SCOPE_UNSTAGED,
                    original_path=original_path,
                )
            )
            continue

        if index_code not in (' ', '?'):
            staged_items.append(
                GitChangeItem(
                    path=clean_path,
                    status_code=index_code,
                    scope=CHANGE_SCOPE_STAGED,
                    original_path=original_path,
                )
            )
        if worktree_code not in (' ', '?'):
            unstaged_items.append(
                GitChangeItem(
                    path=clean_path,
                    status_code=worktree_code,
                    scope=CHANGE_SCOPE_UNSTAGED,
                    original_path=original_path,
                )
            )

    staged_items.sort(key=lambda change_item: change_item.path.lower())
    unstaged_items.sort(key=lambda change_item: change_item.path.lower())
    untracked_items.sort(key=lambda change_item: change_item.path.lower())
    return (*staged_items, *unstaged_items, *untracked_items)


def attach_modified_times(
    root_path: Path, items: tuple[GitChangeItem, ...]
) -> tuple[GitChangeItem, ...]:
    if not items:
        return items
    enriched: list[GitChangeItem] = []
    for item in items:
        try:
            modified_at: float | None = (root_path / item.path).stat().st_mtime
        except OSError:
            modified_at = None
        if modified_at is not None:
            enriched.append(
                GitChangeItem(
                    path=item.path,
                    status_code=item.status_code,
                    scope=item.scope,
                    original_path=item.original_path,
                    modified_at=modified_at,
                )
            )
        else:
            enriched.append(item)
    return tuple(enriched)


def parse_unified_diff(diff_text: str) -> ParsedDiff:
    if not diff_text.strip():
        return ParsedDiff()

    diff_lines: list[DiffLine] = []
    meta_preamble: list[DiffLine] = []
    hunk_indices: list[int] = []
    additions = 0
    deletions = 0
    is_binary = False
    in_hunk = False
    current_old_line = 0
    current_new_line = 0

    for raw_line in diff_text.splitlines():
        if raw_line.startswith('Binary files ') or raw_line == 'GIT binary patch':
            is_binary = True
            meta_preamble.append(DiffLine(kind=DIFF_KIND_META, text=raw_line))
            continue

        hunk_match = _HUNK_HEADER_PATTERN.match(raw_line)
        if hunk_match is not None:
            in_hunk = True
            current_old_line = int(hunk_match.group(1))
            current_new_line = int(hunk_match.group(3))
            hunk_indices.append(len(diff_lines))
            diff_lines.append(DiffLine(kind=DIFF_KIND_HUNK, text=raw_line))
            continue

        if not in_hunk:
            if raw_line.startswith(
                (
                    'rename from ',
                    'rename to ',
                    'old mode ',
                    'new mode ',
                    'new file mode ',
                    'deleted file mode ',
                )
            ):
                meta_preamble.append(DiffLine(kind=DIFF_KIND_META, text=raw_line))
            continue

        if raw_line.startswith('+'):
            diff_lines.append(
                DiffLine(
                    kind=DIFF_KIND_ADD, text=raw_line[1:], old_line=None, new_line=current_new_line
                )
            )
            current_new_line += 1
            additions += 1
        elif raw_line.startswith('-'):
            diff_lines.append(
                DiffLine(
                    kind=DIFF_KIND_REMOVE,
                    text=raw_line[1:],
                    old_line=current_old_line,
                    new_line=None,
                )
            )
            current_old_line += 1
            deletions += 1
        elif raw_line.startswith(' '):
            diff_lines.append(
                DiffLine(
                    kind=DIFF_KIND_CONTEXT,
                    text=raw_line[1:],
                    old_line=current_old_line,
                    new_line=current_new_line,
                )
            )
            current_old_line += 1
            current_new_line += 1
        elif raw_line.startswith('\\'):
            diff_lines.append(DiffLine(kind=DIFF_KIND_META, text=raw_line))
        elif raw_line == '':
            diff_lines.append(
                DiffLine(
                    kind=DIFF_KIND_CONTEXT,
                    text='',
                    old_line=current_old_line,
                    new_line=current_new_line,
                )
            )
            current_old_line += 1
            current_new_line += 1

    if not diff_lines and meta_preamble:
        diff_lines = meta_preamble

    return ParsedDiff(
        lines=tuple(diff_lines),
        additions=additions,
        deletions=deletions,
        hunk_indices=tuple(hunk_indices),
        is_binary=is_binary,
    )


def build_untracked_diff(content: str) -> ParsedDiff:
    source_lines = content.splitlines()
    if not source_lines:
        return ParsedDiff(
            lines=(DiffLine(kind=DIFF_KIND_META, text='New empty untracked file'),),
            additions=0,
            deletions=0,
            hunk_indices=(),
        )
    diff_lines: list[DiffLine] = [
        DiffLine(kind=DIFF_KIND_HUNK, text=f'@@ -0,0 +1,{len(source_lines)} @@ New untracked file')
    ]
    for line_number, line_text in enumerate(source_lines, start=1):
        diff_lines.append(
            DiffLine(kind=DIFF_KIND_ADD, text=line_text, old_line=None, new_line=line_number)
        )
    return ParsedDiff(
        lines=tuple(diff_lines), additions=len(source_lines), deletions=0, hunk_indices=(0,)
    )
