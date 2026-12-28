from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.shared.files import remove_file
from dandy.domain.tool.tool import BaseTool


class DeleteFileTool(BaseTool):
    name = 'delete_file'
    description = (
        'Delete a file. Relative paths resolve against the project root; '
        'absolute paths are accepted.'
    )

    action_label = 'Deleting'
    can_mutate_state = True
    path_parameters = ('file_path',)

    def action_output(self, **kwargs: Any) -> str:
        return kwargs['file_path']

    @tool_error('deleting file')
    def handle(self, file_path: str) -> str:
        candidate = Path(file_path).expanduser()
        unresolved = candidate if candidate.is_absolute() else session.project_base_path / candidate

        if unresolved.is_symlink():
            unresolved.unlink()
            return f'Deleted file "{file_path}".'

        resolved_file_path = resolve_path(file_path)

        if not resolved_file_path.is_file():
            return f'Error: file "{file_path}" does not exist.'

        remove_file(resolved_file_path)

        return f'Deleted file "{file_path}".'
