from typing import Any

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.shared.files import write_to_file
from dandy.domain.tool.tool import BaseTool


class WriteFileTool(BaseTool):
    name = 'write_file'
    description = (
        'Write content to a file, creating the file and any missing parent directories, '
        'or overwriting an existing file entirely. Relative paths resolve against the '
        'project root; absolute paths are accepted.'
    )

    action_label = 'Writing'
    can_mutate_state = True
    path_parameters = ('file_path',)

    def action_output(self, **kwargs: Any) -> str:
        return kwargs['file_path']

    @tool_error('writing file')
    def handle(self, file_path: str, content: str) -> str:
        resolved_file_path = resolve_path(file_path)

        write_to_file(resolved_file_path, content)

        line_count = len(content.splitlines())
        byte_count = len(content.encode('utf-8'))

        return f'Successfully wrote {line_count} line(s) ({byte_count} bytes) to "{file_path}".'
