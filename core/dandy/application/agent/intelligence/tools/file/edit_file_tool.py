import json
from pathlib import Path
from typing import Any

from typing_extensions import NotRequired, TypedDict

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.domain.tool.tool import BaseTool
from dandy.shared.files import read_from_file, write_to_file

_MAX_EDIT_FILE_BYTES = 20 * 1024 * 1024


class FileEdit(TypedDict):
    """One targeted replacement inside a single file."""

    old_string: str
    new_string: str
    replace_all: NotRequired[bool]


class EditFileTool(BaseTool):
    name = 'edit_file'
    description = (
        'Apply targeted text replacements inside an existing file. '
        'Relative paths resolve against the project root; absolute paths are accepted. '
        'Provide the exact old_string (including whitespace) that exists in the file. '
        'Set replace_all to True to replace every occurrence instead of just one. '
        'To change several places in one file in a single call, pass edits (a list of '
        '{old_string, new_string, replace_all} objects) instead of the single '
        'old_string/new_string; they are applied in order, each against the file as '
        'the earlier edits left it. An edit that is not found, or matches more than '
        'once without replace_all, fails and the file is left untouched.'
    )

    action_label = 'Editing'
    can_mutate_state = True
    path_parameters = ('file_path',)

    def action_output(self, **kwargs: Any) -> str:
        file_path = kwargs['file_path']
        edits = kwargs.get('edits')
        replace_all = kwargs.get('replace_all', False)

        if edits:
            return f'{file_path} ({len(edits)} edits)'

        return f'{file_path}{" everywhere" if replace_all else ""}'

    @tool_error('editing file')
    def handle(
        self,
        file_path: str,
        old_string: str = '',
        new_string: str = '',
        replace_all: bool = False,
        edits: list[FileEdit] | None = None,
    ) -> str:
        requested_edits = self._requested_edits(old_string, new_string, replace_all, edits)

        if isinstance(requested_edits, str):
            return requested_edits

        resolved_file_path = resolve_path(file_path)

        if not resolved_file_path.is_file():
            return f'Error: file "{file_path}" does not exist.'

        size_bytes = resolved_file_path.stat().st_size
        if size_bytes > _MAX_EDIT_FILE_BYTES:
            size_mb = size_bytes / (1024 * 1024)
            return f'Error: file "{file_path}" is too large to edit ({size_mb:.1f} MB; max 20 MB).'

        content = read_from_file(resolved_file_path)

        # Every edit is validated against the running content before anything is
        # written, so a bad edit late in the list can never leave the file half
        # applied (which a separate call per edit never could).
        pending_content = content
        reports: list[str] = []

        for position, edit in enumerate(requested_edits, start=1):
            edit_old_string = edit.get('old_string') or ''
            edit_new_string = edit.get('new_string') or ''
            edit_replace_all = bool(edit.get('replace_all', False))

            failure = self._apply_edit(
                pending_content, file_path, edit_old_string, edit_new_string, edit_replace_all
            )

            if isinstance(failure, str):
                return self._numbered_failure(
                    position, edit_old_string, failure, len(requested_edits)
                )

            updated_content, report = failure
            pending_content = updated_content
            reports.append(report)

        if pending_content != content:
            write_to_file(resolved_file_path, pending_content)

        syntax_warning = self._check_syntax(resolved_file_path, pending_content)
        success = self._success_message(file_path, reports, pending_content)
        if syntax_warning:
            return f'{success}\n{syntax_warning}'
        return success

    @staticmethod
    def _requested_edits(
        old_string: str, new_string: str, replace_all: bool, edits: list[FileEdit] | None
    ) -> list[FileEdit] | str:
        if edits:
            if old_string or new_string:
                return 'Error: provide either edits or old_string/new_string, not both.'

            return list(edits)

        if not old_string:
            return 'Error: old_string must not be empty.'

        return [{'old_string': old_string, 'new_string': new_string, 'replace_all': replace_all}]

    @staticmethod
    def _apply_edit(
        content: str, file_path: str, old_string: str, new_string: str, replace_all: bool
    ) -> tuple[str, str] | str:
        if not old_string:
            return 'edit old_string must not be empty.'

        match_start = content.find(old_string)

        if match_start == -1:
            hint = EditFileTool._near_miss_hint(content, old_string)
            return (
                f'the text to replace was not found in "{file_path}". '
                f'The file has {len(content.splitlines())} line(s); '
                f'provide the exact text including whitespace.{hint}'
            )

        match_end = match_start + len(old_string)

        if replace_all:
            occurrence_count = content.count(old_string)
            updated_content = content.replace(old_string, new_string)
        else:
            if content.find(old_string, match_end) != -1:
                occurrence_count = content.count(old_string)
                return (
                    f'the text to replace was found {occurrence_count} times in "{file_path}". '
                    f'Provide more surrounding context or set replace_all to True.'
                )
            occurrence_count = 1
            updated_content = content[:match_start] + new_string + content[match_end:]

        start_line = content.count('\n', 0, match_start) + 1
        end_line = start_line + content.count('\n', match_start, match_end)

        if match_end > 0 and content[match_end - 1] == '\n':
            end_line -= 1

        return updated_content, EditFileTool._edit_report(
            occurrence_count, start_line, end_line, old_string
        )

    @staticmethod
    def _near_miss_hint(content: str, old_string: str) -> str:
        anchor = next((line.strip() for line in old_string.splitlines() if line.strip()), '')
        if not anchor or len(anchor) < 3:
            return ''
        matches: list[str] = []
        for line_number, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if stripped == anchor or (len(anchor) >= 8 and anchor in stripped):
                matches.append(f'line {line_number}: {stripped[:80]!r}')
                if len(matches) >= 3:
                    break
        if not matches:
            return ''
        return f' Closest matching line(s): {"; ".join(matches)}.'

    @staticmethod
    def _check_syntax(file_path: Path, content: str) -> str:
        suffix = file_path.suffix.lower()
        if suffix == '.py':
            try:
                compile(content, str(file_path), 'exec')
            except SyntaxError as error:
                line_info = f' at line {error.lineno}' if error.lineno else ''
                return (
                    f'Warning: Python syntax error after edit{line_info}: '
                    f'{error.msg}. Fix it before running tests.'
                )
        elif suffix == '.json':
            try:
                json.loads(content)
            except json.JSONDecodeError as error:
                return (
                    f'Warning: JSON syntax error after edit at line {error.lineno}, '
                    f'column {error.colno}: {error.msg}. Fix it before finishing.'
                )
        return ''

    @staticmethod
    def _edit_report(occurrence_count: int, start_line: int, end_line: int, old_string: str) -> str:
        if start_line == end_line:
            location = f'line {start_line}'
        else:
            location = f'lines {start_line}-{end_line}'

        snippet = next((line.strip() for line in old_string.splitlines() if line.strip()), '')[:40]

        return f'{occurrence_count} replacement(s) ({location}: "{snippet}")'

    @staticmethod
    def _numbered_failure(position: int, old_string: str, failure: str, edit_count: int) -> str:
        snippet = next((line.strip() for line in old_string.splitlines() if line.strip()), '')[:40]
        prefix = (
            f'Error: edit {position} of {edit_count} ("{snippet}") failed with: {failure}'
            if edit_count > 1
            else f'Error: {failure}'
        )

        return f'{prefix} The file was left unchanged.'

    @staticmethod
    def _success_message(file_path: str, reports: list[str], content: str) -> str:
        line_count = len(content.splitlines())
        byte_count = len(content.encode('utf-8'))
        size_summary = f'file now {line_count} lines, {byte_count} bytes'
        if len(reports) == 1:
            count_and_location, _, snippet = reports[0].partition(' (')
            snippet = snippet.rstrip(')')

            return f'Applied {count_and_location} to "{file_path}" ({snippet}; {size_summary}).'

        total_replacements = sum(int(report.split(' ')[0]) for report in reports)
        detail = '; '.join(f'edit {index}: {report}' for index, report in enumerate(reports, 1))

        return (
            f'Applied {len(reports)} edits ({total_replacements} replacements) to '
            f'"{file_path}" \u2014 {detail} ({size_summary}).'
        )
