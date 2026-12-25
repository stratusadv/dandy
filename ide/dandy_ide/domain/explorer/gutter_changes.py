import re
from dataclasses import dataclass, field

GUTTER_ADDED = 'added'
GUTTER_MODIFIED = 'modified'

_HUNK_HEADER_PATTERN = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$')


@dataclass(frozen=True)
class FileGutterChanges:
    line_kinds: dict[int, str] = field(default_factory=dict)
    deleted_after: frozenset[int] = frozenset()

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


def build_untracked_gutter_changes(line_count: int) -> FileGutterChanges:
    if line_count <= 0:
        return FileGutterChanges()
    return FileGutterChanges(line_kinds=dict.fromkeys(range(1, line_count + 1), GUTTER_ADDED))


def parse_gutter_changes(diff_text: str) -> FileGutterChanges:
    if not diff_text.strip():
        return FileGutterChanges()

    line_kinds: dict[int, str] = {}
    deleted_after: set[int] = set()
    in_hunk = False
    current_new_line = 1
    removed_count = 0
    added_lines: list[int] = []

    def flush_block() -> None:
        nonlocal removed_count
        if removed_count == 0 and not added_lines:
            return
        if removed_count > 0 and not added_lines:
            deleted_after.add(max(0, current_new_line - 1))
        elif removed_count == 0:
            for line_number in added_lines:
                line_kinds[line_number] = GUTTER_ADDED
        else:
            modified_span = min(removed_count, len(added_lines))
            for line_number in added_lines[:modified_span]:
                line_kinds[line_number] = GUTTER_MODIFIED
            for line_number in added_lines[modified_span:]:
                line_kinds[line_number] = GUTTER_ADDED
        removed_count = 0
        added_lines.clear()

    for raw_line in diff_text.splitlines():
        if raw_line.startswith('Binary files ') or raw_line == 'GIT binary patch':
            flush_block()
            return FileGutterChanges()

        hunk_match = _HUNK_HEADER_PATTERN.match(raw_line)
        if hunk_match is not None:
            flush_block()
            in_hunk = True
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
            if new_count == 0 and new_start > 0:
                current_new_line = new_start + 1
            else:
                current_new_line = max(1, new_start)
            continue

        if not in_hunk:
            continue

        if raw_line.startswith('-'):
            if added_lines:
                flush_block()
            removed_count += 1
        elif raw_line.startswith('+'):
            added_lines.append(current_new_line)
            current_new_line += 1
        elif raw_line.startswith(' ') or raw_line == '':
            flush_block()
            current_new_line += 1
        elif raw_line.startswith('\\'):
            continue
        else:
            flush_block()
            in_hunk = False

    flush_block()
    return FileGutterChanges(line_kinds=line_kinds, deleted_after=frozenset(deleted_after))
