from pathlib import Path

from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.defaults import default_guards
from dandy_ide.infrastructure.intelligence.bots.scout_bot import IdeScoutBot
from dandy_ide.infrastructure.intelligence.guards import ScoutWrapUpGuard
from dandy_ide.infrastructure.intelligence.tools.scope import build_ide_tool_policy
from dandy_ide.infrastructure.intelligence.tools.scout_tools import build_scout_tools


class IdeScoutAgent(CodingAgent):
    def __init__(
        self,
        project_root: Path,
        *,
        brief_sink: dict[str, object],
        config_name: str | None = None,
        max_tool_rounds: int | None = None,
    ) -> None:
        bot = IdeScoutBot(
            config_name=config_name,
            interactive=False,
            vision=False,
            audio=False,
            project_base_path=project_root,
        )
        tools = build_scout_tools(project_root, brief_sink=brief_sink)
        super().__init__(
            skills=None,
            guards=[*default_guards(), ScoutWrapUpGuard()],
            project_base_path=project_root,
            bot=bot,
            tools=tools,
            max_tool_rounds=max_tool_rounds,
            tool_policy=build_ide_tool_policy(project_root, yolo=True),
            register_mcp=False,
        )
