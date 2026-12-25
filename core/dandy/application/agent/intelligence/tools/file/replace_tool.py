from typing import Any

from dandy.application.agent.intelligence.tools.file.scan import read_text, walk_project_files
from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.files import write_to_file
from dandy.shared.utils import truncate_output


class SearchAndReplaceTool(BaseTool):
    name = 'search_and_replace'
    description = (
        'Replace every occurrence of a text string across many files at once '
        '(repo-wide symbol renames, marker swaps). By default it is a dry '
        'run: it reports how many occurrences each file holds and changes '
        'nothing. Set dry_run to False to actually apply the replacement, '
        'and the report then counts what changed. Use include (a glob such '
        "as '*.py') to scope which files are considered, and path to limit "
        'the search to one directory (empty means the project root). '
        'Hidden directories, dependency folders, and binary or very large '
        'files are skipped. Prefer this over looping edit_file calls or '
        'shell sed for bulk replacements.'
    )

    action_label = 'Replacing'
    can_mutate_state = True
    path_parameters = ('path',)

    def action_output(self, **kwargs: Any) -> str:
        query = kwargs['query']
        replacement = kwargs.get('replacement', '')
        include = kwargs.get('include') or ''

        detail = f'"{query}" -> "{replacement}"'

        if include:
            detail += f' in {include} files'

        if kwargs.get('dry_run', True):
            detail += ' (dry run)'

        return detail

    @tool_error('replacing text across files')
    def handle(
        self,
        query: str,
        replacement: str = '',
        path: str = '',
        include: str = '*',
        dry_run: bool = True,
    ) -> str:
        if not query:
            return 'Error: query must not be empty.'

        search_path = resolve_path(path)

        if not search_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        project_root = session.project_base_path.resolve()
        reports: list[str] = []
        total_files = 0
        total_replacements = 0

        for file_path in walk_project_files(search_path, include):
            content = read_text(file_path)

            if content is None:
                continue

            match_count = content.count(query)

            if not match_count:
                continue

            total_files += 1
            total_replacements += match_count
            relative_path = to_display_path(file_path, root=project_root)

            if dry_run:
                reports.append(f'{relative_path}: {match_count}')
            else:
                write_to_file(file_path, content.replace(query, replacement))
                reports.append(f'{relative_path}: {match_count} replaced')

        verb = 'would change' if dry_run else 'changed'

        if not reports:
            return f'No occurrences of "{query}" found. Nothing {verb}.'

        reports.append(
            f'total: {total_replacements} occurrence(s) in {total_files} file(s)'
            + ('' if dry_run else ' replaced')
        )

        header = (
            f'Dry run: {total_replacements} occurrence(s) of "{query}" in '
            f'{total_files} file(s). Re-run with dry_run=False to apply.'
            if dry_run
            else f'Applied "{query}" -> "{replacement}" across the project:'
        )

        return truncate_output('\n'.join([header, *reports]))
