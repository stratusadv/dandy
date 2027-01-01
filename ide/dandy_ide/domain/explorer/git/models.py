from dataclasses import dataclass
import re

_AHEAD_BEHIND_PATTERN = re.compile(r'^\s*(\d+)\s+(\d+)\s*$')
_BRANCH_TRACK_PATTERN = re.compile(r'ahead (\d+)|behind (\d+)')
_HUNK_HEADER_PATTERN = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')
_STASH_BRANCH_PATTERN = re.compile(r'^(?:WIP on|On)\s+([^:]+):\s*(.*)$')

OPERATION_LABELS: dict[str, str] = {
    'merge': 'MERGING',
    'rebase': 'REBASING',
    'cherry-pick': 'CHERRY-PICKING',
    'revert': 'REVERTING',
}


@dataclass(frozen=True)
class GitAheadBehind:
    ahead: int = 0
    behind: int = 0
    has_upstream: bool = False

    @property
    def badge_text(self) -> str:
        parts: list[str] = []
        if self.ahead > 0:
            parts.append(f'↑{self.ahead}')
        if self.behind > 0:
            parts.append(f'↓{self.behind}')
        return ' '.join(parts)


@dataclass(frozen=True)
class GitRepoState:
    operation: str = ''
    detached_sha: str | None = None
    head_exists: bool = True
    stash_count: int = 0

    @property
    def is_in_operation(self) -> bool:
        return bool(self.operation)

    @property
    def operation_label(self) -> str:
        return OPERATION_LABELS.get(self.operation, self.operation.upper())

    @property
    def is_detached(self) -> bool:
        return self.detached_sha is not None


@dataclass(frozen=True)
class GitBranch:
    name: str
    is_current: bool = False
    is_remote: bool = False
    upstream: str = ''
    ahead: int = 0
    behind: int = 0

    @property
    def badge_text(self) -> str:
        parts: list[str] = []
        if self.ahead > 0:
            parts.append(f'↑{self.ahead}')
        if self.behind > 0:
            parts.append(f'↓{self.behind}')
        return ' '.join(parts)


@dataclass(frozen=True)
class GitCommit:
    sha: str
    short_sha: str
    subject: str
    author: str
    relative_time: str
    unpushed: bool = False
    refs: tuple[str, ...] = ()
    is_merge: bool = False


@dataclass(frozen=True)
class GitCommitFile:
    path: str
    status_code: str = 'M'
    additions: int = 0
    deletions: int = 0
    old_path: str | None = None


@dataclass(frozen=True)
class GitStash:
    index: int
    ref: str
    branch: str
    message: str
    relative_time: str = ''


def parse_ahead_behind(output: str | None) -> GitAheadBehind:
    if not output:
        return GitAheadBehind()
    match = _AHEAD_BEHIND_PATTERN.match(output.strip())
    if not match:
        return GitAheadBehind()
    behind = int(match.group(1))
    ahead = int(match.group(2))
    return GitAheadBehind(ahead=ahead, behind=behind, has_upstream=True)


def parse_branch_list(output: str) -> tuple[GitBranch, ...]:
    r"""Parse local and optional remote branch listings.

    Supports both 4-column local lines (``HEAD\tname\tupstream\ttrack``) and
    5-column lines with a trailing ``refname`` column (``refs/heads/...`` or
    ``refs/remotes/...``).
    """
    local_branches: list[GitBranch] = []
    remote_branches: list[GitBranch] = []
    seen_local: set[str] = set()
    seen_remote: set[str] = set()

    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split('\t')
        if len(parts) < 2:
            continue
        is_current = parts[0].strip() == '*'
        name = parts[1].strip()
        if not name or name.startswith('(HEAD detached'):
            continue
        upstream = parts[2].strip() if len(parts) > 2 else ''
        track = parts[3].strip() if len(parts) > 3 else ''
        full_ref = parts[4].strip() if len(parts) > 4 else ''

        is_remote = full_ref.startswith('refs/remotes/') or name.startswith('remotes/')
        name = name.removeprefix('remotes/')
        if is_remote and (name.endswith('/HEAD') or '/' not in name):
            continue

        ahead = 0
        behind = 0
        for match in _BRANCH_TRACK_PATTERN.finditer(track):
            if match.group(1):
                ahead = int(match.group(1))
            if match.group(2):
                behind = int(match.group(2))

        branch = GitBranch(
            name=name,
            is_current=is_current and not is_remote,
            is_remote=is_remote,
            upstream=upstream,
            ahead=ahead,
            behind=behind,
        )
        if is_remote:
            if name not in seen_remote:
                seen_remote.add(name)
                remote_branches.append(branch)
        elif name not in seen_local:
            seen_local.add(name)
            local_branches.append(branch)

    local_branches.sort(key=lambda item: (not item.is_current, item.name.lower()))
    remote_branches.sort(key=lambda item: item.name.lower())
    return (*local_branches, *remote_branches)


def _parse_refs_field(raw_refs: str) -> tuple[str, ...]:
    cleaned = raw_refs.strip()
    if not cleaned:
        return ()
    refs: list[str] = []
    for token in cleaned.split(','):
        entry = token.strip()
        if not entry:
            continue
        if '->' in entry:
            head_part, branch_part = (piece.strip() for piece in entry.split('->', 1))
            if head_part == 'HEAD' and branch_part:
                refs.append(branch_part)
                continue
        if entry.startswith('tag: '):
            refs.append(entry[len('tag: ') :].strip())
        elif entry != 'HEAD':
            refs.append(entry)
    deduped: list[str] = []
    for item in refs:
        if item and item not in deduped:
            deduped.append(item)
    return tuple(deduped)


def parse_commit_log(
    output: str, unpushed_shas: frozenset[str] = frozenset()
) -> tuple[GitCommit, ...]:
    r"""Parse `git log` rows separated by `\x1f` (5 columns, or 7 with refs & parents)."""
    commits: list[GitCommit] = []
    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split('\x1f')
        if len(parts) < 5:
            continue
        sha = parts[0].strip()
        short_sha = parts[1].strip() or sha[:7]
        subject = parts[2].strip() or '(no message)'
        author = parts[3].strip()
        relative_time = parts[4].strip()
        refs = _parse_refs_field(parts[5]) if len(parts) > 5 else ()
        parents_raw = parts[6].strip() if len(parts) > 6 else ''
        is_merge = len(parents_raw.split()) > 1
        if not sha:
            continue
        commits.append(
            GitCommit(
                sha=sha,
                short_sha=short_sha,
                subject=subject,
                author=author,
                relative_time=relative_time,
                unpushed=sha in unpushed_shas,
                refs=refs,
                is_merge=is_merge,
            )
        )
    return tuple(commits)


def parse_stash_list(output: str) -> tuple[GitStash, ...]:
    """Parse `git stash list --format=%gd%x1f%gs%x1f%cr`."""
    stashes: list[GitStash] = []
    for fallback_index, raw_line in enumerate(output.splitlines()):
        if not raw_line.strip():
            continue
        parts = raw_line.split('\x1f')
        ref = parts[0].strip()
        summary = parts[1].strip() if len(parts) > 1 else ''
        relative_time = parts[2].strip() if len(parts) > 2 else ''
        index_match = re.search(r'\{(\d+)\}', ref)
        stash_index = int(index_match.group(1)) if index_match else fallback_index
        branch = ''
        message = summary or ref
        branch_match = _STASH_BRANCH_PATTERN.match(summary)
        if branch_match is not None:
            branch = branch_match.group(1).strip()
            message = branch_match.group(2).strip() or summary
        stashes.append(
            GitStash(
                index=stash_index,
                ref=ref or f'stash@{{{stash_index}}}',
                branch=branch,
                message=message,
                relative_time=relative_time,
            )
        )
    return tuple(stashes)


def parse_commit_files_summary(
    name_status_output: str, numstat_output: str
) -> tuple[GitCommitFile, ...]:
    """Combine `git show --name-status` and `git show --numstat` into file entries."""
    stats_by_path: dict[str, tuple[int, int]] = {}
    for raw_line in numstat_output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split('\t')
        if len(parts) < 3:
            continue
        add_raw, del_raw = parts[0].strip(), parts[1].strip()
        additions = int(add_raw) if add_raw.isdigit() else 0
        deletions = int(del_raw) if del_raw.isdigit() else 0
        target_path = parts[-1].strip()
        if target_path:
            stats_by_path[target_path] = (additions, deletions)

    files: list[GitCommitFile] = []
    seen_paths: set[str] = set()
    for raw_line in name_status_output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split('\t')
        if len(parts) < 2:
            continue
        status_code = parts[0].strip()[:1] or 'M'
        old_path: str | None = None
        if status_code in ('R', 'C') and len(parts) >= 3:
            old_path = parts[1].strip()
            path = parts[2].strip()
        else:
            path = parts[1].strip()
        if not path or path in seen_paths:
            continue
        seen_paths.add(path)
        additions, deletions = stats_by_path.get(path, (0, 0))
        files.append(
            GitCommitFile(
                path=path,
                status_code=status_code,
                additions=additions,
                deletions=deletions,
                old_path=old_path,
            )
        )

    for path, (additions, deletions) in stats_by_path.items():
        if path not in seen_paths:
            files.append(GitCommitFile(path=path, additions=additions, deletions=deletions))

    return tuple(files)


def build_hunk_patch(diff_text: str, hunk_ordinal: int) -> str | None:
    """Extract a single apply-able unified diff patch for the Nth `@@` hunk."""
    if not diff_text or hunk_ordinal < 0:
        return None
    lines = diff_text.splitlines(keepends=True)
    header_lines: list[str] = []
    hunks: list[list[str]] = []
    current_hunk: list[str] | None = None

    for line in lines:
        if line.startswith('@@ '):
            current_hunk = [line]
            hunks.append(current_hunk)
        elif current_hunk is None:
            header_lines.append(line)
        else:
            if line.startswith('diff --git '):
                break
            current_hunk.append(line)

    if hunk_ordinal >= len(hunks):
        return None
    if not any(header.startswith('--- ') for header in header_lines) or not any(
        header.startswith('+++ ') for header in header_lines
    ):
        return None
    patch = ''.join(header_lines) + ''.join(hunks[hunk_ordinal])
    if not patch.endswith('\n'):
        patch += '\n'
    return patch


def build_selected_lines_patch(
    diff_text: str, selected_line_indices: set[int], *, reverse: bool = False
) -> str | None:
    """Build a unified diff patch containing only the selected parsed-diff line indices.

    Indices correspond to ``ParsedDiff.lines`` produced by ``parse_unified_diff``.
    When ``reverse=False`` (staging unstaged lines), unselected ``-`` lines become
    context and unselected ``+`` lines are dropped. When ``reverse=True`` (unstaging
    staged lines), unselected ``+`` lines become context and unselected ``-`` lines
    are dropped so ``git apply --cached --reverse`` cleanly reverses only the chosen
    lines.
    """
    if not diff_text or not selected_line_indices:
        return None

    raw_lines = diff_text.splitlines()
    header_lines: list[str] = []
    hunks: list[tuple[str, list[tuple[int, str]]]] = []
    current_header: str | None = None
    current_body: list[tuple[int, str]] = []
    parsed_index = 0
    in_hunk = False

    for raw_line in raw_lines:
        if raw_line.startswith('diff --git ') and in_hunk:
            break
        if _HUNK_HEADER_PATTERN.match(raw_line) is not None:
            if current_header is not None:
                hunks.append((current_header, current_body))
            in_hunk = True
            current_header = raw_line
            current_body = []
            parsed_index += 1
            continue
        if not in_hunk:
            header_lines.append(raw_line)
            continue
        if raw_line.startswith(('+', '-', ' ', '\\')) or raw_line == '':
            current_body.append((parsed_index, raw_line))
            parsed_index += 1

    if current_header is not None:
        hunks.append((current_header, current_body))

    if not any(line.startswith('--- ') for line in header_lines) or not any(
        line.startswith('+++ ') for line in header_lines
    ):
        return None

    output_hunks: list[str] = []
    delta_offset = 0
    for hunk_header, body in hunks:
        match = _HUNK_HEADER_PATTERN.match(hunk_header)
        if match is None:
            continue
        old_start = int(match.group(1))
        new_start = int(match.group(3))
        trailer = match.group(5) or ''

        rebuilt_lines: list[str] = []
        old_count = 0
        new_count = 0
        has_selected_change = False

        for line_index, raw_line in body:
            is_selected = line_index in selected_line_indices
            if raw_line.startswith('+'):
                if is_selected:
                    rebuilt_lines.append(raw_line)
                    new_count += 1
                    has_selected_change = True
                elif reverse:
                    rebuilt_lines.append(' ' + raw_line[1:])
                    old_count += 1
                    new_count += 1
            elif raw_line.startswith('-'):
                if is_selected:
                    rebuilt_lines.append(raw_line)
                    old_count += 1
                    has_selected_change = True
                elif not reverse:
                    rebuilt_lines.append(' ' + raw_line[1:])
                    old_count += 1
                    new_count += 1
            elif raw_line.startswith(' '):
                rebuilt_lines.append(raw_line)
                old_count += 1
                new_count += 1
            elif raw_line == '':
                rebuilt_lines.append(' ')
                old_count += 1
                new_count += 1
            elif raw_line.startswith('\\'):
                rebuilt_lines.append(raw_line)

        if not has_selected_change:
            continue

        adjusted_new_start = new_start if reverse else max(0, old_start + delta_offset)
        if not reverse:
            delta_offset += new_count - old_count
        header_str = f'@@ -{old_start},{old_count} +{adjusted_new_start},{new_count} @@{trailer}'
        output_hunks.append(header_str + '\n' + '\n'.join(rebuilt_lines) + '\n')

    if not output_hunks:
        return None
    return '\n'.join(header_lines) + '\n' + ''.join(output_hunks)


def slugify_branch_name(title: str, *, prefix: str = 'spec/') -> str:
    cleaned = re.sub(r'[^a-zA-Z0-9]+', '-', title.strip().lower()).strip('-')
    slug = cleaned[:40].strip('-') or 'work'
    return f'{prefix}{slug}'
