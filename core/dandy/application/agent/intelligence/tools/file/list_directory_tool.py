from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.file.scan import EXCLUDED_DIRECTORIES
from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.files import get_directory_listing
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT, truncate_output

_MAX_LISTING_ITEMS = 2000


class ListDirectoryTool(BaseTool):
    name = 'list_directory'
    description = (
        'List the files and directories inside a directory. '
        'Relative paths resolve against the project root (empty means the project root); '
        'absolute paths are accepted. '
        'Set recursive to True to include nested directories.'
    )

    action_label = 'Listing'
    path_parameters = ('path',)

    def action_output(self, **kwargs: Any) -> str:
        path = kwargs.get('path') or '.'
        recursive = kwargs.get('recursive', False)

        return f'{path}{" recursively" if recursive else ""}'

    @tool_error('listing directory')
    def handle(self, path: str = '', recursive: bool = False) -> str:
        directory_path = resolve_path(path)

        if not directory_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        items = get_directory_listing(
            directory_path,
            max_depth=None if recursive else 1,
            exclude_dirs=EXCLUDED_DIRECTORIES if recursive else None,
            max_items=_MAX_LISTING_ITEMS + 1,
        )

        if not items:
            return f'The directory "{path or "."}" is empty.'

        project_root = session.project_base_path.resolve()
        relative_items: list[str] = []
        total_chars = 0
        was_capped = len(items) > _MAX_LISTING_ITEMS

        for item in items[:_MAX_LISTING_ITEMS]:
            display_item = to_display_path(Path(item), root=project_root)
            relative_items.append(display_item)
            total_chars += len(display_item) + 1
            if total_chars > OUTPUT_CHARACTER_LIMIT + 1:
                break

        listing_output = '\n'.join(relative_items)
        if was_capped and len(listing_output) <= OUTPUT_CHARACTER_LIMIT:
            return listing_output + '\n... (truncated)'

        return truncate_output(listing_output)
