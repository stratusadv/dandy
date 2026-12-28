from dataclasses import dataclass, field
import re

GUTTER_ADDED = 'added'
GUTTER_MODIFIED = 'modified'
GUTTER_DELETED = 'deleted'

_HUNK_HEADER_PATTERN = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


@dataclass(frozen=True)
class GutterHunk:
    new_start: int
    new_end: int
    old_lines: tuple[str, ...]
    new_lines: tuple[str, ...]
    kind: str
    raw_patch: str = ''

    def contains_line(self, line_number: int) -> bool:
        if self.kind == GUTTER_DELETED:
            anchor = max(1, self.new_start)
            return line_number in (anchor, anchor + 1)
        return self.new_start <= line_number <= self.new_end


@dataclass(frozen=True)
class FileGutterChanges:
    line_kinds: dict[int, str] = field(default_factory=dict)
    deleted_after: frozenset[int] = frozenset()
    hunks: tuple[GutterHunk, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.line_kinds and not self.deleted_after

    @property
    def added_count(self) -> int:
        return sum(1 for kind in self.line_kinds.values() if kind == GUTTER_ADDED)

    @property
    def modified_count(self) -> int:
        return sum(1 for kind in self.line_kinds.values() if kind == GUTTER_MODIFIED)

    @property
    def deletion_marker_count(self) -> int:
        return len(self.deleted_after)

    def kind_for_line(self, line_number: int) -> str | None:
        return self.line_kinds.get(line_number)

    def has_deletion_at_top(self) -> bool:
        return 0 in self.deleted_after

    def has_deletion_after(self, line_number: int) -> bool:
        return line_number > 0 and line_number in self.deleted_after

    def hunk_at_line(self, line_number: int) -> GutterHunk | None:
        for hunk in self.hunks:
            if hunk.contains_line(line_number):
                return hunk
        return None

    def next_hunk_line(self, current_line: int, direction: int) -> int | None:
        if not self.hunks:
            return None
        anchors = sorted({max(1, hunk.new_start) for hunk in self.hunks})
        if direction > 0:
            for anchor in anchors:
                if anchor > current_line:
                    return anchor
            return anchors[0]
        for anchor in reversed(anchors):
            if anchor < current_line:
                return anchor
        return anchors[-1]


def build_untracked_gutter_changes(line_count: int) -> FileGutterChanges:
    if line_count <= 0:
        return FileGutterChanges()
    return FileGutterChanges(line_kinds=dict.fromkeys(range(1, line_count + 1), GUTTER_ADDED))


def parse_gutter_changes(diff_text: str) -> FileGutterChanges:
    if not diff_text.strip():
        return FileGutterChanges()

    line_kinds: dict[int, str] = {}
    deleted_after: set[int] = set()
    hunks: list[GutterHunk] = []
    file_header_lines: list[str] = []
    in_hunk = False
    current_new_line = 1
    removed_lines: list[str] = []
    added_entries: list[tuple[int, str]] = []
    current_hunk_raw_lines: list[str] = []
    current_hunk_old_lines: list[str] = []
    current_hunk_new_lines: list[str] = []
    current_hunk_new_start = 1
    current_hunk_new_count = 0

    def finalize_hunk() -> None:
        if not current_hunk_raw_lines:
            return
        if current_hunk_old_lines and current_hunk_new_lines:
            kind = GUTTER_MODIFIED
        elif current_hunk_new_lines:
            kind = GUTTER_ADDED
        else:
            kind = GUTTER_DELETED
        hunk_start = max(1, current_hunk_new_start)
        hunk_end = (
            hunk_start + max(0, current_hunk_new_count - 1)
            if current_hunk_new_count > 0
            else hunk_start
        )
        raw_patch = ''
        if any(line.startswith('--- ') for line in file_header_lines) and any(
            line.startswith('+++ ') for line in file_header_lines
        ):
            raw_patch = '\n'.join([*file_header_lines, *current_hunk_raw_lines]) + '\n'
        hunks.append(
            GutterHunk(
                new_start=hunk_start,
                new_end=hunk_end,
                old_lines=tuple(current_hunk_old_lines),
                new_lines=tuple(current_hunk_new_lines),
                kind=kind,
                raw_patch=raw_patch,
            )
        )
        current_hunk_raw_lines.clear()
        current_hunk_old_lines.clear()
        current_hunk_new_lines.clear()

    def flush_block() -> None:
        if not removed_lines and not added_entries:
            return
        removed_count = len(removed_lines)
        if removed_count > 0 and not added_entries:
            deleted_after.add(max(0, current_new_line - 1))
        elif removed_count == 0:
            for line_number, _text in added_entries:
                line_kinds[line_number] = GUTTER_ADDED
        else:
            modified_span = min(removed_count, len(added_entries))
            for line_number, _text in added_entries[:modified_span]:
                line_kinds[line_number] = GUTTER_MODIFIED
            for line_number, _text in added_entries[modified_span:]:
                line_kinds[line_number] = GUTTER_ADDED
        removed_lines.clear()
        added_entries.clear()

    for raw_line in diff_text.splitlines():
        if raw_line.startswith('Binary files ') or raw_line == 'GIT binary patch':
            flush_block()
            return FileGutterChanges()

        hunk_match = _HUNK_HEADER_PATTERN.match(raw_line)
        if hunk_match is not None:
            flush_block()
            finalize_hunk()
            in_hunk = True
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            current_hunk_new_start = new_start
            current_hunk_new_count = new_count
            current_hunk_raw_lines.append(raw_line)
            if new_count == 0 and new_start > 0:
                current_new_line = new_start + 1
            else:
                current_new_line = max(1, new_start)
            continue

        if not in_hunk:
            file_header_lines.append(raw_line)
            continue

        if raw_line.startswith('-'):
            if added_entries:
                flush_block()
            removed_lines.append(raw_line[1:])
            current_hunk_old_lines.append(raw_line[1:])
            current_hunk_raw_lines.append(raw_line)
        elif raw_line.startswith('+'):
            added_entries.append((current_new_line, raw_line[1:]))
            current_hunk_new_lines.append(raw_line[1:])
            current_hunk_raw_lines.append(raw_line)
            current_new_line += 1
        elif raw_line.startswith(' ') or raw_line == '':
            flush_block()
            current_hunk_raw_lines.append(raw_line)
            current_new_line += 1
        elif raw_line.startswith('\\'):
            current_hunk_raw_lines.append(raw_line)
            continue
        else:
            flush_block()
            finalize_hunk()
            in_hunk = False

    flush_block()
    finalize_hunk()
    return FileGutterChanges(
        line_kinds=line_kinds, deleted_after=frozenset(deleted_after), hunks=tuple(hunks)
    )
