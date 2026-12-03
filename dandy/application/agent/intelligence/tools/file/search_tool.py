import re
from typing import Annotated, Any

from dandy.application.agent.intelligence.tools.file.scan import read_text_lines, walk_project_files
from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT, truncate_output

_MAX_LINE_CHARACTERS = 300


class SearchFilesTool(BaseTool):
    name = 'search_files'
    description = (
        'Search text inside files for a query and return matching lines with their '
        'file paths and line numbers. Hidden directories, dependency folders, and '
        'binary or very large files are skipped.'
    )

    action_label = 'Searching'

    def action_output(self, **kwargs: Any) -> str:
        query = kwargs['query']
        path = kwargs.get('path') or ''
        include = kwargs.get('include') or ''

        detail = f'for "{query}"'

        if include:
            detail += f' in {include} files'

        if path:
            detail += f' in {path}'

        if kwargs.get('count'):
            detail += ' (counts)'

        if kwargs.get('files_only'):
            detail += ' (files only)'

        if kwargs.get('invert'):
            detail += ' (inverted)'

        return detail

    @tool_error('searching files')
    def handle(
        self,
        query: Annotated[
            str,
            (
                'Text to search for; by default a plain, case-insensitive match '
                'against every scanned line.'
            ),
        ],
        path: Annotated[
            str,
            (
                'Directory to search. Relative paths resolve against the project '
                'root (empty means the project root); absolute paths are accepted.'
            ),
        ] = '',
        use_regex: Annotated[
            bool, 'Set to True to treat the query as a regular expression (also case-insensitive).'
        ] = False,
        include: Annotated[
            str, "Glob (e.g. '*.py' or 'docs/*.md') limiting the search to matching files."
        ] = '',
        context_lines: Annotated[
            int,
            (
                'Lines to also return before and after each match (adjacent windows '
                'merge and groups are separated by a line of -- like grep).'
            ),
        ] = 0,
        count: Annotated[
            bool, 'Set to list just a per-file match count (grep -c style) ending with a total.'
        ] = False,
        files_only: Annotated[bool, 'Set to list just the matching file paths.'] = False,
        invert: Annotated[
            bool,
            'Set to return the lines that do NOT match (grep -v style; '
            'context_lines is ignored then).',
        ] = False,
    ) -> str:
        search_path = resolve_path(path)

        if not search_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        if count and files_only:
            return 'Error: count and files_only cannot be combined.'

        regex = self._compile_query(query, use_regex)
        query_lower = '' if regex is not None else query.lower()
        project_root = session.project_base_path.resolve()

        results: list[str] = []
        total_matches = 0
        output_chars = 0

        for file_path in walk_project_files(search_path, include):
            lines = read_text_lines(file_path)

            if lines is None:
                continue

            matched_lines = [
                number
                for number, line in enumerate(lines, start=1)
                if self._line_matches(line, query_lower, regex, invert)
            ]

            if not matched_lines:
                continue

            total_matches += len(matched_lines)
            relative_path = to_display_path(file_path, root=project_root)

            if files_only:
                results.append(relative_path)
                output_chars += len(relative_path) + 1
            elif count:
                entry = f'{relative_path}: {len(matched_lines)}'
                results.append(entry)
                output_chars += len(entry) + 1
            elif context_lines > 0 and not invert:
                block_lines = self._context_blocks(
                    lines, matched_lines, context_lines, relative_path
                )
                results.extend(block_lines)
                output_chars += sum(len(entry) + 1 for entry in block_lines)
            else:
                file_lines = [
                    f'{relative_path}:{number}: {self._clip(lines[number - 1])}'
                    for number in matched_lines
                ]
                results.extend(file_lines)
                output_chars += sum(len(entry) + 1 for entry in file_lines)

            if not count and output_chars > OUTPUT_CHARACTER_LIMIT + 1:
                break

        if not results:
            return f'No matches found for "{query}".'

        if count:
            results.append(f'total: {total_matches}')

        return truncate_output('\n'.join(results))

    @staticmethod
    def _compile_query(query: str, use_regex: bool) -> re.Pattern[str] | None:
        if not use_regex:
            return None

        try:
            return re.compile(query, re.IGNORECASE)
        except re.error as error:
            error_message = f'invalid regex: {error}'
            raise ValueError(error_message) from error

    @staticmethod
    def _line_matches(
        line: str, query_lower: str, regex: re.Pattern[str] | None, invert: bool
    ) -> bool:
        if regex is not None:
            matched = regex.search(line) is not None
        else:
            matched = query_lower in line.lower()

        return not matched if invert else matched

    @staticmethod
    def _clip(line: str) -> str:
        if len(line) > _MAX_LINE_CHARACTERS:
            return line[:_MAX_LINE_CHARACTERS] + '...'

        return line

    def _context_blocks(
        self, lines: list[str], matched_lines: list[int], context: int, relative_path: str
    ) -> list[str]:
        num_lines = len(lines)
        ranges: list[list[int]] = []

        for match in matched_lines:
            start = max(1, match - context)
            end = min(num_lines, match + context)
            if ranges and start <= ranges[-1][1] + 1:
                ranges[-1][1] = max(ranges[-1][1], end)
            else:
                ranges.append([start, end])

        joined: list[str] = []

        for index, (start, end) in enumerate(ranges):
            if index:
                joined.append('--')

            joined.extend(
                f'{relative_path}:{number}: {self._clip(lines[number - 1])}'
                for number in range(start, end + 1)
            )

        return joined
