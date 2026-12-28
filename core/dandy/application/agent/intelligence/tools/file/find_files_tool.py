import fnmatch
import os
from pathlib import Path
from typing import Annotated, Any

from dandy.application.agent.intelligence.tools.file.scan import EXCLUDED_DIRECTORIES
from dandy.application.agent.intelligence.tools.paths import resolve_path, to_display_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import check_cancelled
from dandy.shared.utils import truncate_output

_DEFAULT_MAX_RESULTS = 200
_MAX_RESULTS_CAP = 2000
_MAX_EXTRA_COUNT = 1000
_MAX_WALK_ENTRIES = 100_000


def _normalize_pattern(pattern: str) -> str:
    cleaned = pattern.strip()
    if not cleaned:
        return '*'
    if cleaned.startswith('**/'):
        return cleaned[3:]
    return cleaned


def _matches_file_pattern(file_path: Path, root: Path, pattern: str) -> bool:
    if pattern == '*':
        return True
    try:
        relative = file_path.relative_to(root).as_posix()
    except ValueError:
        relative = file_path.as_posix()

    lowered = pattern.lower()
    if fnmatch.fnmatch(file_path.name.lower(), lowered) or fnmatch.fnmatch(
        relative.lower(), lowered
    ):
        return True
    if '/' not in lowered and '*' not in lowered and '?' not in lowered:
        return lowered in file_path.name.lower() or lowered in relative.lower()
    return False


class FindFilesTool(BaseTool):
    name = 'find_files'
    description = (
        'Recursively find files by name or glob pattern (e.g. "*.py", "*renderer*", '
        '"tests/**/test_*.py") without reading their contents. Skips .git, .dandy, '
        'node_modules, .venv, and __pycache__. Prefer this over nested list_directory '
        'calls when locating files by name.'
    )

    action_label = 'Finding files'
    path_parameters = ('path',)

    def action_output(self, **kwargs: Any) -> str:
        pattern = kwargs.get('pattern') or '*'
        path = kwargs.get('path') or ''
        return f'matching "{pattern}" in {path}' if path else f'matching "{pattern}"'

    @tool_error('finding files')
    def handle(
        self,
        pattern: Annotated[
            str,
            'Glob or filename substring (case-insensitive), e.g. "*.py", "*agent*", "docs/*.md".',
        ] = '*',
        path: Annotated[
            str, 'Optional directory to search under (defaults to the project root).'
        ] = '',
        max_results: Annotated[
            int, 'Maximum number of matching file paths to return (default 200).'
        ] = _DEFAULT_MAX_RESULTS,
    ) -> str:
        search_path = resolve_path(path)
        if not search_path.is_dir():
            return f'Error: "{path or "."}" is not a directory.'

        normalized = _normalize_pattern(pattern)
        limit = max(1, min(int(max_results or _DEFAULT_MAX_RESULTS), _MAX_RESULTS_CAP))
        project_root = session.project_base_path.resolve()

        matches: list[str] = []
        extra_count = 0
        visited_entries = 0
        truncated_walk = False

        for dirpath, dirnames, filenames in os.walk(search_path):
            check_cancelled()
            dirnames[:] = sorted(name for name in dirnames if name not in EXCLUDED_DIRECTORIES)
            filenames.sort()

            current_dir = Path(dirpath)
            for filename in filenames:
                visited_entries += 1
                if visited_entries > _MAX_WALK_ENTRIES:
                    truncated_walk = True
                    break
                file_path = current_dir / filename
                if not _matches_file_pattern(file_path, search_path, normalized):
                    continue
                if len(matches) < limit:
                    matches.append(to_display_path(file_path, root=project_root))
                else:
                    extra_count += 1
                    if extra_count >= _MAX_EXTRA_COUNT:
                        truncated_walk = True
                        break
            if truncated_walk:
                break

        if not matches:
            return f'No files matching "{pattern}".'

        if extra_count > 0:
            suffix = '+' if truncated_walk else ''
            matches.append(
                f'... ({extra_count}{suffix} more matching file(s); narrow pattern or path)'
            )

        return truncate_output('\n'.join(matches))
