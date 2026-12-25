from pathlib import Path
import re
import shutil
import subprocess
from typing import Annotated, Any

from dandy.application.agent.intelligence.tools.file.scan import (
    EXCLUDED_DIRECTORIES,
    read_text_lines,
    walk_project_files,
)
from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT, truncate_output

_MAX_LINE_CHARACTERS = 300
_RG_TIMEOUT_SECONDS = 15


class SearchFilesTool(BaseTool):
    name = 'search_files'
    description = (
        'Search text inside files for a query and return matching lines with their '
        'file paths and line numbers. Hidden directories, dependency folders, and '
        'binary or very large files are skipped.'
    )

    action_label = 'Searching'
    path_parameters = ('path',)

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
            bool, 'Set to True to treat the query as a regular expression.'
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
        case_sensitive: Annotated[
            bool, 'Set to True to require an exact case match (default False).'
        ] = False,
    ) -> str:
        search_path = resolve_path(path)

        if not search_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        if count and files_only:
            return 'Error: count and files_only cannot be combined.'

        regex = self._compile_query(query, use_regex, case_sensitive=case_sensitive)
        project_root = session.project_base_path.resolve()

        if not invert and context_lines <= 0:
            rg_output = self._try_ripgrep(
                query=query,
                search_path=search_path,
                project_root=project_root,
                use_regex=use_regex,
                include=include,
                count=count,
                files_only=files_only,
                case_sensitive=case_sensitive,
            )
            if rg_output is not None:
                return rg_output

        return self._search_python(
            query=query,
            search_path=search_path,
            project_root=project_root,
            regex=regex,
            include=include,
            context_lines=context_lines,
            count=count,
            files_only=files_only,
            invert=invert,
            case_sensitive=case_sensitive,
        )

    def _search_python(
        self,
        *,
        query: str,
        search_path: Path,
        project_root: Path,
        regex: re.Pattern[str] | None,
        include: str,
        context_lines: int,
        count: bool,
        files_only: bool,
        invert: bool,
        case_sensitive: bool,
    ) -> str:
        query_cmp = '' if regex is not None else (query if case_sensitive else query.lower())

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
                if self._line_matches(line, query_cmp, regex, invert, case_sensitive=case_sensitive)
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

    def _try_ripgrep(
        self,
        *,
        query: str,
        search_path: Path,
        project_root: Path,
        use_regex: bool,
        include: str,
        count: bool,
        files_only: bool,
        case_sensitive: bool,
    ) -> str | None:
        rg = shutil.which('rg')
        if rg is None:
            return None

        command = [
            rg,
            '--color=never',
            '--no-heading',
            '--sort=path',
            '--max-filesize=1M',
            '--hidden',
        ]
        for excluded in sorted(EXCLUDED_DIRECTORIES):
            command.extend(['--glob', f'!{excluded}/**', '--glob', f'!{excluded}'])
        if include and include != '*':
            command.extend(['--glob', include])
        if not use_regex:
            command.append('--fixed-strings')
        if not case_sensitive:
            command.append('--ignore-case')
        if files_only:
            command.append('--files-with-matches')
        elif count:
            command.append('--count-matches')
        else:
            command.extend(['--line-number', '--with-filename'])

        command.extend(['--', query, '.'])

        try:
            completed = subprocess.run(
                command,
                cwd=search_path,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                check=False,
                timeout=_RG_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

        if completed.returncode == 1:
            return f'No matches found for "{query}".'
        if completed.returncode != 0:
            return None

        return self._format_ripgrep_output(
            completed.stdout,
            search_path=search_path,
            project_root=project_root,
            count=count,
            files_only=files_only,
            query=query,
        )

    def _format_ripgrep_output(
        self,
        stdout: str,
        *,
        search_path: Path,
        project_root: Path,
        count: bool,
        files_only: bool,
        query: str,
    ) -> str:
        results: list[str] = []
        total_matches = 0
        output_chars = 0

        for raw_line in stdout.splitlines():
            if not raw_line:
                continue
            if files_only:
                rel = to_display_path(search_path / raw_line, root=project_root)
                results.append(rel)
                output_chars += len(rel) + 1
            elif count:
                file_part, sep, count_part = raw_line.rpartition(':')
                if not sep:
                    continue
                try:
                    matched = int(count_part.strip())
                except ValueError:
                    continue
                total_matches += matched
                rel = to_display_path(search_path / file_part, root=project_root)
                entry = f'{rel}: {matched}'
                results.append(entry)
                output_chars += len(entry) + 1
            else:
                parts = raw_line.split(':', 2)
                if len(parts) < 3:
                    continue
                file_part, line_no, text = parts
                rel = to_display_path(search_path / file_part, root=project_root)
                entry = f'{rel}:{line_no}: {self._clip(text)}'
                results.append(entry)
                output_chars += len(entry) + 1

            if not count and output_chars > OUTPUT_CHARACTER_LIMIT + 1:
                break

        if not results:
            return f'No matches found for "{query}".'
        if count:
            results.append(f'total: {total_matches}')
        return truncate_output('\n'.join(results))

    @staticmethod
    def _compile_query(
        query: str, use_regex: bool, *, case_sensitive: bool = False
    ) -> re.Pattern[str] | None:
        if not use_regex:
            return None

        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            return re.compile(query, flags)
        except re.error as error:
            error_message = f'invalid regex: {error}'
            raise ValueError(error_message) from error

    @staticmethod
    def _line_matches(
        line: str,
        query_cmp: str,
        regex: re.Pattern[str] | None,
        invert: bool,
        *,
        case_sensitive: bool = False,
    ) -> bool:
        if regex is not None:
            matched = regex.search(line) is not None
        else:
            haystack = line if case_sensitive else line.lower()
            matched = query_cmp in haystack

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
