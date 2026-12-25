from pathlib import Path

from dandy.domain.tool.tool import BaseTool, ToolType
from dandy_ide.infrastructure.intelligence.tools.scope import build_read_only_tools


def stamp_project_files(
    project_root: Path, relative_paths: list[str]
) -> tuple[tuple[str, int, int], ...]:
    resolved_root = project_root.resolve()
    stamps: list[tuple[str, int, int]] = []
    seen: set[str] = set()
    for raw in relative_paths:
        cleaned = str(raw or '').strip()
        if not cleaned:
            continue
        candidate = Path(cleaned)
        resolved = (candidate if candidate.is_absolute() else resolved_root / candidate).resolve()
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            continue
        rel = resolved.relative_to(resolved_root).as_posix()
        if rel in seen:
            continue
        seen.add(rel)
        try:
            stat = resolved.stat()
        except OSError:
            continue
        stamps.append((rel, int(stat.st_mtime_ns), int(stat.st_size)))
    return tuple(stamps)


def build_scout_report_tool(project_root: Path, brief_sink: dict[str, object]) -> type:
    class SubmitTaskBriefTool(BaseTool):
        name = 'submit_task_brief'
        description = (
            'Submit the concise read-only reconnaissance briefing for the upcoming task. '
            'Include `summary` (concise bullet points with file paths, line ranges, and symbols), '
            '`files` (relative paths of files inspected), and `suggested_tests` (targeted test paths).'
        )
        action_label = 'Scout Brief Ready'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            files = kwargs.get('files') or []
            count = len(files) if isinstance(files, list) else 0
            return f'{count} file(s) mapped'

        def handle(
            self,
            summary: str,
            files: list[str] | None = None,
            suggested_tests: list[str] | None = None,
        ) -> str:
            cleaned_summary = str(summary or '').strip()
            if not cleaned_summary:
                return 'Error: summary must be non-empty.'
            file_list = (
                [str(item).strip() for item in files if str(item).strip()]
                if isinstance(files, list)
                else []
            )
            test_list = tuple(
                dict.fromkeys(
                    str(item).strip()
                    for item in (suggested_tests or [])
                    if isinstance(item, str) and str(item).strip()
                )
            )
            stamps = stamp_project_files(project_root, file_list)
            brief_sink['summary'] = cleaned_summary
            brief_sink['file_stamps'] = stamps
            brief_sink['suggested_tests'] = test_list
            return f'Brief recorded ({len(stamps)} file(s), {len(test_list)} test target(s)).'

    return SubmitTaskBriefTool


def build_scout_tools(project_root: Path, *, brief_sink: dict[str, object]) -> list[ToolType]:
    tools = build_read_only_tools()
    tools.append(build_scout_report_tool(project_root, brief_sink))
    return tools
