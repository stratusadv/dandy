from dataclasses import dataclass
import re

_AHEAD_BEHIND_PATTERN = re.compile(r'^\s*(\d+)\s+(\d+)\s*$')
_BRANCH_TRACK_PATTERN = re.compile(r'ahead (\d+)|behind (\d+)')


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
class GitBranch:
    name: str
    is_current: bool = False
    is_remote: bool = False
    upstream: str = ''
    ahead: int = 0
    behind: int = 0


@dataclass(frozen=True)
class GitCommit:
    sha: str
    short_sha: str
    subject: str
    author: str
    relative_time: str
    unpushed: bool = False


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
    """Parse `git branch --format=%(HEAD)%09%(refname:short)%09%(upstream:short)%09%(upstream:track)`."""
    branches: list[GitBranch] = []
    seen: set[str] = set()
    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split('\t')
        if len(parts) < 2:
            continue
        is_current = parts[0].strip() == '*'
        name = parts[1].strip()
        if not name or name in seen:
            continue
        seen.add(name)
        upstream = parts[2].strip() if len(parts) > 2 else ''
        track = parts[3].strip() if len(parts) > 3 else ''
        ahead = 0
        behind = 0
        for match in _BRANCH_TRACK_PATTERN.finditer(track):
            if match.group(1):
                ahead = int(match.group(1))
            if match.group(2):
                behind = int(match.group(2))
        branches.append(
            GitBranch(
                name=name,
                is_current=is_current,
                is_remote=False,
                upstream=upstream,
                ahead=ahead,
                behind=behind,
            )
        )
    branches.sort(key=lambda item: (not item.is_current, item.name.lower()))
    return tuple(branches)


def parse_commit_log(
    output: str, unpushed_shas: frozenset[str] = frozenset()
) -> tuple[GitCommit, ...]:
    """Parse `git log --format=%H%x1f%h%x1f%s%x1f%an%x1f%cr`."""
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
            )
        )
    return tuple(commits)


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
            if line.startswith(('diff --git ', '--- ', '+++ ')):
                break
            current_hunk.append(line)

    if hunk_ordinal >= len(hunks):
        return None
    if not any(h.startswith('--- ') for h in header_lines) or not any(
        h.startswith('+++ ') for h in header_lines
    ):
        return None
    patch = ''.join(header_lines) + ''.join(hunks[hunk_ordinal])
    if not patch.endswith('\n'):
        patch += '\n'
    return patch


def slugify_branch_name(title: str, *, prefix: str = 'spec/') -> str:
    cleaned = re.sub(r'[^a-zA-Z0-9]+', '-', title.strip().lower()).strip('-')
    slug = cleaned[:40].strip('-') or 'work'
    return f'{prefix}{slug}'
