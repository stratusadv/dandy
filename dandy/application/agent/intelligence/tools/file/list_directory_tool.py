from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.shared.files import get_directory_listing
from dandy.shared.utils import truncate_output
from dandy.domain.tool.tool import BaseTool


class ListDirectoryTool(BaseTool):
    name = 'list_directory'
    description = (
        'List the files and directories inside a directory. '
        'Relative paths resolve against the project root (empty means the project root); '
        'absolute paths are accepted. '
        'Set recursive to True to include nested directories.'
    )

    action_label = 'Listing'

    def action_output(self, **kwargs: Any) -> str:
        path = kwargs.get('path') or '.'
        recursive = kwargs.get('recursive', False)

        return f'{path}{" recursively" if recursive else ""}'

    @tool_error('listing directory')
    def handle(self, path: str = '', recursive: bool = False) -> str:
        directory_path = resolve_path(path)

        if not directory_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        items = get_directory_listing(directory_path, max_depth=None if recursive else 1)

        relative_items = [to_display_path(Path(item)) for item in items]

        if not relative_items:
            return f'The directory "{path or "."}" is empty.'

        listing_output = '\n'.join(relative_items)

        return truncate_output(listing_output)
