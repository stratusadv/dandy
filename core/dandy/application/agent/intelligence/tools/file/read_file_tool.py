from pathlib import Path
from typing import IO, Annotated, Any

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.domain.tool.tool import BaseTool
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT, truncate_output

_BINARY_SNIFF_BYTES = 8192
_MAX_LINE_COUNT_SCAN_BYTES = 20 * 1024 * 1024
_MAX_SINGLE_LINE_READ_CHARS = OUTPUT_CHARACTER_LIMIT + 1024
_LINE_COUNT_CHUNK_BYTES = 65536


class ReadFileTool(BaseTool):
    name = 'read_file'
    description = (
        'Read the contents of a file with line numbers. '
        'Relative paths resolve against the project root; absolute paths are accepted. '
        'Long files are returned truncated; page through them with start_line and '
        'end_line. To read several small files in one call pass file_paths instead of '
        "file_path. Set count_lines to True to only report each file's line count "
        '(like wc -l).'
    )

    action_label = 'Viewing'
    path_parameters = ('file_path',)
    batch_path_parameters = ('file_paths',)

    def action_output(self, **kwargs: Any) -> str:
        file_path = kwargs.get('file_path') or ''
        file_paths = kwargs.get('file_paths') or ''
        start_line = kwargs.get('start_line')
        end_line = kwargs.get('end_line')

        if kwargs.get('count_lines'):
            target = file_paths or file_path

            return f'line counts for {target}'

        if file_paths:
            listed = [path.strip() for path in file_paths.split(',') if path.strip()]

            if len(listed) > 2:
                return f'{len(listed)} files'

            return ', '.join(listed)

        if start_line or end_line:
            return f'{file_path} lines {start_line or 1}-{end_line or "end"}'

        return file_path

    @tool_error('reading file')
    def handle(
        self,
        file_path: Annotated[str, 'Path of the file to read.'] = '',
        start_line: Annotated[
            int | None, 'Optional 1-based first line to read (inclusive).'
        ] = None,
        end_line: Annotated[int | None, 'Optional 1-based last line to read (inclusive).'] = None,
        file_paths: Annotated[
            str,
            (
                'Comma-separated list of file paths to read in one batch instead of '
                'file_path; each file gets its own header and is truncated independently.'
            ),
        ] = '',
        count_lines: Annotated[
            bool, "Set to True to only report each file's line count (like wc -l)."
        ] = False,
    ) -> str:
        if file_paths:
            requested = [path.strip() for path in file_paths.split(',') if path.strip()]

            if not requested:
                return 'Error: file_paths is empty after trimming.'

            sections = [
                self._read_one(path, start_line, end_line, count_lines) for path in requested
            ]

            if len(requested) == 1:
                return sections[0]

            return truncate_output(
                '\n'.join(
                    f'--- {path} ---\n{body}'
                    for path, body in zip(requested, sections, strict=True)
                )
            )

        if not file_path:
            return 'Error: provide file_path or file_paths.'

        return self._read_one(file_path, start_line, end_line, count_lines)

    def _read_one(  # noqa: PLR0911, PLR0912
        self, file_path: str, start_line: int | None, end_line: int | None, count_lines: bool
    ) -> str:
        resolved_file_path = resolve_path(file_path)

        if not resolved_file_path.is_file():
            return f'Error: file "{file_path}" does not exist.'

        file_size = resolved_file_path.stat().st_size

        with open(resolved_file_path, 'rb') as binary_handle:
            if b'\x00' in binary_handle.read(_BINARY_SNIFF_BYTES):
                return f'Error: file "{file_path}" appears to be binary.'

        if count_lines:
            if file_size > _MAX_LINE_COUNT_SCAN_BYTES:
                counted = self._count_lines_bounded(resolved_file_path)
                size_mb = file_size / (1024 * 1024)
                return (
                    f'{file_path}: >={counted} lines '
                    f'(file is {size_mb:.1f} MB; line count capped at 20 MB)'
                )

            with open(resolved_file_path, encoding='utf-8') as file_handle:
                total_lines = sum(1 for _ in file_handle)

            return f'{file_path}: {total_lines} lines'

        first_line = max(1, start_line or 1)
        resolved_end_line = None if end_line in (None, 0) else end_line

        if file_size == 0:
            if first_line > 1:
                return f'Error: start_line {first_line} is after end_line 0. The file has 0 lines.'
            return f'File "{file_path}" is empty (0 lines).'

        numbered_lines: list[str] = []
        collected_chars = 0
        total_lines = 0
        total_lines_exact = True
        can_scan_full = file_size <= _MAX_LINE_COUNT_SCAN_BYTES

        with open(resolved_file_path, encoding='utf-8') as file_handle:
            if resolved_end_line is not None and first_line > resolved_end_line:
                if can_scan_full:
                    total_lines = sum(1 for _ in file_handle)
                else:
                    total_lines_exact = False
            else:
                line_number = 0
                while True:
                    raw_line = file_handle.readline(_MAX_SINGLE_LINE_READ_CHARS)
                    if not raw_line:
                        break

                    line_number += 1
                    total_lines = line_number
                    was_partial_line = (
                        not raw_line.endswith('\n') and len(raw_line) >= _MAX_SINGLE_LINE_READ_CHARS
                    )

                    if line_number < first_line:
                        if was_partial_line:
                            self._drain_line(file_handle)
                        continue

                    if resolved_end_line is not None and line_number > resolved_end_line:
                        break

                    line = raw_line.rstrip('\r\n')
                    formatted = f'{line_number:>6} | {line}'
                    numbered_lines.append(formatted)
                    collected_chars += len(formatted) + 1

                    if was_partial_line or collected_chars > OUTPUT_CHARACTER_LIMIT + 1:
                        if can_scan_full:
                            if was_partial_line:
                                self._drain_line(file_handle)
                            total_lines += sum(1 for _ in file_handle)
                        else:
                            total_lines_exact = False
                        break

        if not total_lines_exact and not numbered_lines:
            size_mb = file_size / (1024 * 1024)
            return (
                f'Error: start_line {first_line} is after end_line {resolved_end_line}. '
                f'The file is {size_mb:.1f} MB.'
            )

        if total_lines_exact:
            last_line = (
                min(total_lines, resolved_end_line)
                if resolved_end_line is not None
                else total_lines
            )

            if first_line > last_line:
                return (
                    f'Error: start_line {first_line} is after end_line {last_line}. '
                    f'The file has {total_lines} lines.'
                )

        numbered_output = '\n'.join(numbered_lines)
        if total_lines_exact:
            marker = (
                f'\n... (truncated; the file has {total_lines} lines, '
                'use start_line and end_line to read more)'
            )
        else:
            size_mb = file_size / (1024 * 1024)
            marker = (
                f'\n... (truncated; the file is {size_mb:.1f} MB, '
                'use start_line and end_line to read more)'
            )

        return truncate_output(numbered_output, marker=marker)

    @staticmethod
    def _drain_line(file_handle: IO[str]) -> None:
        while True:
            piece = file_handle.readline(_MAX_SINGLE_LINE_READ_CHARS)
            if not piece or piece.endswith('\n'):
                return

    @staticmethod
    def _count_lines_bounded(file_path: Path) -> int:
        line_count = 0
        bytes_read = 0
        with open(file_path, 'rb') as binary_handle:
            while bytes_read < _MAX_LINE_COUNT_SCAN_BYTES:
                to_read = min(_LINE_COUNT_CHUNK_BYTES, _MAX_LINE_COUNT_SCAN_BYTES - bytes_read)
                chunk = binary_handle.read(to_read)
                if not chunk:
                    break
                line_count += chunk.count(b'\n')
                bytes_read += len(chunk)
        return line_count
