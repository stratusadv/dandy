from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.application.agent.intelligence.tools import (
    AGENT_TOOLS,
    AUDIO_TOOLS,
    BROWSER_TOOLS,
    VISION_TOOLS,
    WEB_TOOLS,
)
from dandy.application.agent.intelligence.tools.testing.run_tests_tool import RunTestsTool
from dandy.domain.tool.tool import is_read_only_tool

if TYPE_CHECKING:
    from dandy.domain.tool.tool import ToolType

_EXCLUDED_READ_ONLY_TOOL_NAMES: frozenset[str] = frozenset({'job_output'})


def build_coding_toolset(
    *,
    read_only: bool = False,
    include_web: bool = True,
    include_browser: bool = True,
    include_vision: bool = False,
    include_audio: bool = False,
    include_run_tests: bool = False,
    allow_custom_test_command: bool = True,
) -> list[ToolType]:
    """Assemble a standard coding or read-only toolset from Dandy's built-in tools."""
    raw_tools: list[ToolType] = list(AGENT_TOOLS)
    if include_browser and not read_only:
        raw_tools.extend(BROWSER_TOOLS)
    if include_web:
        raw_tools.extend(WEB_TOOLS)
    if include_vision:
        raw_tools.extend(VISION_TOOLS)
    if include_audio:
        raw_tools.extend(AUDIO_TOOLS)

    if read_only:
        tools: list[ToolType] = [
            tool
            for tool in raw_tools
            if is_read_only_tool(tool)
            and getattr(tool, 'name', '') not in _EXCLUDED_READ_ONLY_TOOL_NAMES
        ]
        if include_run_tests:
            tools.append(RunTestsTool(allow_custom_command=allow_custom_test_command))
        return tools

    if not allow_custom_test_command:
        return [
            RunTestsTool(allow_custom_command=False)
            if (tool is RunTestsTool or isinstance(tool, RunTestsTool))
            else tool
            for tool in raw_tools
        ]

    return raw_tools
