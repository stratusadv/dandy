from typing import Any

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.shared.files import read_from_file, write_to_file
from dandy.domain.tool.tool import BaseTool


class EditFileTool(BaseTool):
    name = 'edit_file'
    description = (
        'Apply a targeted text replacement inside an existing file. '
        'Relative paths resolve against the project root; absolute paths are accepted. '
        'Provide the exact old_string (including whitespace) that exists in the file. '
        'Set replace_all to True to replace every occurrence instead of just one.'
    )

    action_label = 'Editing'
    can_mutate_state = True

    def action_output(self, **kwargs: Any) -> str:
        file_path = kwargs['file_path']
        replace_all = kwargs.get('replace_all', False)

        return f'{file_path}{" everywhere" if replace_all else ""}'

    @tool_error('editing file')
    def handle(
        self, file_path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> str:
        resolved_file_path = resolve_path(file_path)

        if not resolved_file_path.is_file():
            return f'Error: file "{file_path}" does not exist.'

        content = read_from_file(resolved_file_path)

        occurrence_count = content.count(old_string)

        if occurrence_count == 0:
            return (
                f'Error: the text to replace was not found in "{file_path}". '
                f'The file has {len(content.splitlines())} line(s); '
                f'provide the exact text including whitespace.'
            )

        if occurrence_count > 1 and not replace_all:
            return (
                f'Error: the text to replace was found {occurrence_count} times '
                f'in "{file_path}". Provide more surrounding context '
                f'or set replace_all to True.'
            )

        write_to_file(resolved_file_path, content.replace(old_string, new_string))

        match_start = content.find(old_string)
        match_end = match_start + len(old_string)
        start_line = content.count('\n', 0, match_start) + 1
        end_line = content.count('\n', 0, match_end) + 1

        if match_end > 0 and content[match_end - 1] == '\n':
            end_line -= 1

        snippet = next((line.strip() for line in old_string.splitlines() if line.strip()), '')[:40]

        if start_line == end_line:
            location = f'line {start_line}'
        else:
            location = f'lines {start_line}-{end_line}'

        return (
            f'Applied {occurrence_count} replacement(s) to "{file_path}" ({location}: "{snippet}").'
        )
