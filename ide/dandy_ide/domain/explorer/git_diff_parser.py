from collections.abc import Mapping
from dataclasses import dataclass, field
import difflib
from pathlib import Path
import re

from dandy_ide.domain.explorer.git_models import GitAheadBehind, GitBranch, GitRepoState, GitStash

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
DIFF_KIND_FILE = 'file'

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
_DIFF_GIT_HEADER_PATTERN = re.compile(r'^diff --git (?:"?a/(.+?)"?) (?:"?b/(.+?)"?)$')
_WORD_TOKEN_PATTERN = re.compile(r'\w+|\s+|[^\w\s]')


def _unquote_git_path(raw_path: str) -> str:
    stripped = raw_path.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        return stripped[1:-1].replace('\\"', '"').replace('\\\\', '\\')
    return stripped


def _extract_diff_git_path(raw_line: str) -> str:
    match = _DIFF_GIT_HEADER_PATTERN.match(raw_line)
    if match is not None:
        return _unquote_git_path(match.group(2))
    return raw_line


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
    repo_state: GitRepoState = field(default_factory=GitRepoState)
    stashes: tuple[GitStash, ...] = ()
    branches: tuple[GitBranch, ...] | None = None


@dataclass(frozen=True)
class DiffLine:
    kind: str
    text: str
    old_line: int | None = None
    new_line: int | None = None
    word_spans: tuple[tuple[int, int], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class SideBySideRow:
    left: DiffLine | None
    right: DiffLine | None
    is_hunk: bool = False
    is_meta: bool = False
    hunk_ordinal: int | None = None
    left_index: int | None = None
    right_index: int | None = None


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


def _compute_word_diff_spans(
    old_text: str, new_text: str
) -> tuple[tuple[tuple[int, int], ...], tuple[tuple[int, int], ...]]:
    if not old_text or not new_text or old_text == new_text:
        return (), ()
    old_tokens = [
        (match.start(), match.end(), match.group(0))
        for match in _WORD_TOKEN_PATTERN.finditer(old_text)
    ]
    new_tokens = [
        (match.start(), match.end(), match.group(0))
        for match in _WORD_TOKEN_PATTERN.finditer(new_text)
    ]
    old_values = [token[2] for token in old_tokens]
    new_values = [token[2] for token in new_tokens]
    matcher = difflib.SequenceMatcher(None, old_values, new_values, autojunk=False)
    if matcher.ratio() < 0.35:
        return (), ()
    old_spans: list[tuple[int, int]] = []
    new_spans: list[tuple[int, int]] = []
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == 'equal':
            continue
        if old_start < old_end:
            old_spans.append((old_tokens[old_start][0], old_tokens[old_end - 1][1]))
        if new_start < new_end:
            new_spans.append((new_tokens[new_start][0], new_tokens[new_end - 1][1]))
    return tuple(old_spans), tuple(new_spans)


def _attach_word_diff_spans(diff_lines: list[DiffLine]) -> tuple[DiffLine, ...]:
    result = list(diff_lines)
    cursor = 0
    total = len(result)
    while cursor < total:
        if result[cursor].kind != DIFF_KIND_REMOVE:
            cursor += 1
            continue
        remove_start = cursor
        while cursor < total and result[cursor].kind == DIFF_KIND_REMOVE:
            cursor += 1
        remove_end = cursor
        add_start = cursor
        while cursor < total and result[cursor].kind == DIFF_KIND_ADD:
            cursor += 1
        add_end = cursor
        pair_count = min(remove_end - remove_start, add_end - add_start)
        for pair_offset in range(pair_count):
            old_line = result[remove_start + pair_offset]
            new_line = result[add_start + pair_offset]
            old_spans, new_spans = _compute_word_diff_spans(old_line.text, new_line.text)
            if old_spans:
                result[remove_start + pair_offset] = DiffLine(
                    kind=old_line.kind,
                    text=old_line.text,
                    old_line=old_line.old_line,
                    new_line=old_line.new_line,
                    word_spans=old_spans,
                )
            if new_spans:
                result[add_start + pair_offset] = DiffLine(
                    kind=new_line.kind,
                    text=new_line.text,
                    old_line=new_line.old_line,
                    new_line=new_line.new_line,
                    word_spans=new_spans,
                )
    return tuple(result)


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


def split_multi_file_diff(diff_text: str) -> list[tuple[str, str]]:
    """Split a multi-file `git diff`/`git show` patch into `(path, section_text)` pairs."""
    if not diff_text.strip():
        return []
    sections: list[tuple[str, list[str]]] = []
    current_path: str | None = None
    current_lines: list[str] = []
    for raw_line in diff_text.splitlines(keepends=True):
        if raw_line.startswith('diff --git '):
            if current_path is not None:
                sections.append((current_path, current_lines))
            current_path = _extract_diff_git_path(raw_line.rstrip('\r\n'))
            current_lines = [raw_line]
        elif current_path is not None:
            current_lines.append(raw_line)
    if current_path is not None:
        sections.append((current_path, current_lines))
    return [(path, ''.join(lines)) for path, lines in sections]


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
    file_header_count = 0

    raw_lines = diff_text.splitlines()
    multi_file = sum(1 for raw_line in raw_lines if raw_line.startswith('diff --git ')) > 1

    for raw_line in raw_lines:
        if raw_line.startswith('diff --git '):
            in_hunk = False
            file_header_count += 1
            if multi_file:
                file_path = _extract_diff_git_path(raw_line)
                diff_lines.append(DiffLine(kind=DIFF_KIND_FILE, text=file_path))
            continue

        if raw_line.startswith('Binary files ') or raw_line == 'GIT binary patch':
            is_binary = True
            if multi_file:
                diff_lines.append(DiffLine(kind=DIFF_KIND_META, text=raw_line))
            else:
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
                if multi_file:
                    diff_lines.append(DiffLine(kind=DIFF_KIND_META, text=raw_line))
                else:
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
        lines=_attach_word_diff_spans(diff_lines),
        additions=additions,
        deletions=deletions,
        hunk_indices=tuple(hunk_indices),
        is_binary=is_binary and file_header_count <= 1,
    )


def build_side_by_side_rows(parsed_diff: ParsedDiff) -> tuple[SideBySideRow, ...]:
    """Convert unified diff lines into aligned left/right rows for side-by-side rendering."""
    rows: list[SideBySideRow] = []
    lines = parsed_diff.lines
    total = len(lines)
    cursor = 0
    hunk_ordinal = 0

    while cursor < total:
        current = lines[cursor]
        if current.kind == DIFF_KIND_HUNK:
            rows.append(
                SideBySideRow(
                    left=current,
                    right=current,
                    is_hunk=True,
                    hunk_ordinal=hunk_ordinal,
                    left_index=cursor,
                    right_index=cursor,
                )
            )
            hunk_ordinal += 1
            cursor += 1
            continue
        if current.kind in (DIFF_KIND_META, DIFF_KIND_FILE):
            rows.append(
                SideBySideRow(
                    left=current, right=current, is_meta=True, left_index=cursor, right_index=cursor
                )
            )
            cursor += 1
            continue
        if current.kind == DIFF_KIND_CONTEXT:
            rows.append(
                SideBySideRow(left=current, right=current, left_index=cursor, right_index=cursor)
            )
            cursor += 1
            continue

        removes: list[tuple[int, DiffLine]] = []
        while cursor < total and lines[cursor].kind == DIFF_KIND_REMOVE:
            removes.append((cursor, lines[cursor]))
            cursor += 1
        adds: list[tuple[int, DiffLine]] = []
        while cursor < total and lines[cursor].kind == DIFF_KIND_ADD:
            adds.append((cursor, lines[cursor]))
            cursor += 1
        row_span = max(len(removes), len(adds))
        for offset in range(row_span):
            left_pair = removes[offset] if offset < len(removes) else None
            right_pair = adds[offset] if offset < len(adds) else None
            rows.append(
                SideBySideRow(
                    left=left_pair[1] if left_pair is not None else None,
                    right=right_pair[1] if right_pair is not None else None,
                    left_index=left_pair[0] if left_pair is not None else None,
                    right_index=right_pair[0] if right_pair is not None else None,
                )
            )

    return tuple(rows)


def source_line_for_diff_index(parsed_diff: ParsedDiff, diff_line_index: int) -> int | None:
    """Resolve a 1-based source file line number for a position in ``parsed_diff``."""
    lines = parsed_diff.lines
    if not lines:
        return None
    clamped = max(0, min(diff_line_index, len(lines) - 1))
    for offset in range(len(lines)):
        for candidate_index in (clamped + offset, clamped - offset):
            if 0 <= candidate_index < len(lines):
                candidate = lines[candidate_index]
                if candidate.new_line is not None:
                    return candidate.new_line
                if candidate.old_line is not None:
                    return candidate.old_line
    return None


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
