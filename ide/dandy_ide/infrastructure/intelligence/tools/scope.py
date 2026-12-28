from collections.abc import Callable
from pathlib import Path

from dandy.application.coding.toolset import build_coding_toolset
from dandy.application.skill.loader import (
    load_project_skills as load_dandy_project_skills,
    load_skill_files,
)
from dandy.domain.tool.policy import ToolPolicy
from dandy.domain.tool.tool import ToolType, is_read_only_tool as core_is_read_only_tool

DANGEROUS_TOOLS: frozenset[str] = frozenset({'run_command', 'run_tests', 'delete_file'})
EXCLUDED_READ_ONLY_TOOLS: frozenset[str] = frozenset({'job_output'})


def is_read_only_tool(tool: object) -> bool:
    tool_class = tool if isinstance(tool, type) else type(tool)
    tool_name = str(getattr(tool_class, 'name', '') or '')
    if not tool_name or tool_name in EXCLUDED_READ_ONLY_TOOLS or tool_name in DANGEROUS_TOOLS:
        return False
    return core_is_read_only_tool(tool)


def build_ide_tool_policy(
    project_root: Path,
    *,
    yolo: bool = True,
    confirm_dangerous: Callable[[str], bool] | None = None,
    temp_root: Path | None = None,
) -> ToolPolicy:
    """Build a native core ``ToolPolicy`` confining paths to the project and temp directories."""
    return ToolPolicy.for_project(
        project_root,
        allow_temp_dir=True,
        temp_root=temp_root,
        dangerous_tools=DANGEROUS_TOOLS,
        confirm_dangerous=(
            None
            if yolo
            else (
                (lambda tool, _args: confirm_dangerous(tool.name))
                if confirm_dangerous is not None
                else (lambda _tool, _args: False)
            )
        ),
    )


def build_coding_tools(
    *, vision_enabled: bool = False, audio_enabled: bool = False
) -> list[ToolType]:
    return build_coding_toolset(
        read_only=False,
        include_web=True,
        include_browser=True,
        include_vision=vision_enabled,
        include_audio=audio_enabled,
    )


def build_read_only_tools(
    *, include_web: bool = False, vision_enabled: bool = False, audio_enabled: bool = False
) -> list[ToolType]:
    return build_coding_toolset(
        read_only=True,
        include_web=include_web,
        include_browser=False,
        include_vision=vision_enabled,
        include_audio=audio_enabled,
    )


def load_project_skills(project_root: Path) -> list[object]:
    project_skills, _project_issues = load_dandy_project_skills(project_root)
    merged: dict[str, object] = {str(getattr(skill, 'name', '')): skill for skill in project_skills}
    extra_directories = [
        candidate
        for candidate in (project_root / 'skills', project_root / 'skills' / 'system')
        if candidate.is_dir()
    ]
    if extra_directories:
        extra_skills, _extra_issues = load_skill_files(extra_directories)
        for skill in extra_skills:
            skill_name = str(getattr(skill, 'name', ''))
            if skill_name and skill_name not in merged:
                merged[skill_name] = skill
    return sorted(merged.values(), key=lambda skill: str(getattr(skill, 'name', '')))
