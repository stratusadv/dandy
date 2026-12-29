from pathlib import Path

from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.defaults import default_guards
from dandy.shared.settings.load import has_agent_llm_config
from dandy_ide.infrastructure.intelligence.bots.zero_state_bot import IdeZeroStateBot
from dandy_ide.infrastructure.intelligence.guards import ZeroStateWrapUpGuard
from dandy_ide.infrastructure.intelligence.tools.scope import build_ide_tool_policy
from dandy_ide.infrastructure.intelligence.tools.zero_state_tools import build_zero_state_tools


class IdeZeroStateAgent(CodingAgent):
    def __init__(
        self,
        project_root: Path,
        *,
        report_sink: dict[str, object],
        config_name: str | None = None,
        max_tool_rounds: int | None = None,
    ) -> None:
        vision_enabled = bool(has_agent_llm_config('VISION'))
        bot = IdeZeroStateBot(
            config_name=config_name,
            interactive=False,
            vision=vision_enabled,
            audio=False,
            project_base_path=project_root,
        )
        tools = build_zero_state_tools(
            project_root, vision_enabled=vision_enabled, report_sink=report_sink
        )
        super().__init__(
            skills=None,
            guards=[*default_guards(), ZeroStateWrapUpGuard()],
            project_base_path=project_root,
            bot=bot,
            tools=tools,
            max_tool_rounds=max_tool_rounds,
            tool_policy=build_ide_tool_policy(project_root, yolo=True),
            register_mcp=False,
        )
