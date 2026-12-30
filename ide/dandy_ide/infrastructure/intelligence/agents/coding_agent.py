from pathlib import Path

from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.defaults import default_guards
from dandy.shared.settings.load import has_agent_llm_config
from dandy_ide.infrastructure.intelligence.bots.coding_bot import IdeCodingBot
from dandy_ide.infrastructure.intelligence.guards import CodingChurnGuard, EditVerificationGuard
from dandy_ide.infrastructure.intelligence.prompts.coding_prompts import EXECUTION_MODE_FULL
from dandy_ide.infrastructure.intelligence.tools.scope import (
    build_coding_tools,
    build_ide_tool_policy,
    load_project_skills,
)


class IdeCodingAgent(CodingAgent):
    def __init__(
        self,
        project_root: Path,
        *,
        config_name: str | None = None,
        max_tool_rounds: int | None = None,
        yolo: bool = True,
        execution_mode: str = EXECUTION_MODE_FULL,
    ) -> None:
        vision_enabled = bool(has_agent_llm_config('VISION'))
        audio_enabled = bool(has_agent_llm_config('AUDIO'))
        bot = IdeCodingBot(
            execution_mode=execution_mode,
            config_name=config_name,
            interactive=False,
            vision=vision_enabled,
            audio=audio_enabled,
            project_base_path=project_root,
        )
        tools = build_coding_tools(vision_enabled=vision_enabled, audio_enabled=audio_enabled)
        skills = load_project_skills(project_root)
        self._edit_verification_guard = EditVerificationGuard()
        self._churn_guard = CodingChurnGuard()
        super().__init__(
            skills=skills,
            guards=[*default_guards(), self._churn_guard, self._edit_verification_guard],
            project_base_path=project_root,
            bot=bot,
            tools=tools,
            max_tool_rounds=max_tool_rounds,
            tool_policy=build_ide_tool_policy(project_root, yolo=yolo),
            register_mcp=True,
        )

    def set_edit_verification_enabled(self, enabled: bool) -> None:
        self._edit_verification_guard.set_enabled(enabled)
