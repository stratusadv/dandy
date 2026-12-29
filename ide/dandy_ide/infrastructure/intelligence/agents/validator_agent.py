from pathlib import Path

from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.defaults import default_guards
from dandy.shared.settings.load import has_agent_llm_config
from dandy_ide.domain.agent import GeneratedPlanDraft
from dandy_ide.infrastructure.intelligence.bots.validator_bot import IdeValidatorBot
from dandy_ide.infrastructure.intelligence.guards import ValidatorWrapUpGuard
from dandy_ide.infrastructure.intelligence.tools.scope import build_ide_tool_policy
from dandy_ide.infrastructure.intelligence.tools.validation_tools import build_validator_tools


class IdeValidatorAgent(CodingAgent):
    def __init__(
        self,
        project_root: Path,
        *,
        criteria_count: int,
        verified_sink: list[int],
        plan_sink: list[GeneratedPlanDraft],
        evidence_sink: dict[int, str] | None = None,
        config_name: str | None = None,
        max_tool_rounds: int | None = None,
    ) -> None:
        vision_enabled = bool(has_agent_llm_config('VISION'))
        bot = IdeValidatorBot(
            config_name=config_name,
            interactive=False,
            vision=vision_enabled,
            audio=False,
            project_base_path=project_root,
        )
        tools = build_validator_tools(
            vision_enabled=vision_enabled,
            criteria_count=criteria_count,
            verified_sink=verified_sink,
            plan_sink=plan_sink,
            evidence_sink=evidence_sink,
        )
        super().__init__(
            skills=None,
            guards=[*default_guards(), ValidatorWrapUpGuard()],
            project_base_path=project_root,
            bot=bot,
            tools=tools,
            max_tool_rounds=max_tool_rounds,
            tool_policy=build_ide_tool_policy(project_root, yolo=True),
            register_mcp=False,
        )
