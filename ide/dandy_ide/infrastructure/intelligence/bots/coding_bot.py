from dandy import Prompt
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy_ide.infrastructure.intelligence.prompts.coding_prompts import (
    AGENT_ROLE,
    EXECUTION_MODE_FULL,
    EXECUTION_MODE_QUICK,
    coding_task_prompt,
    ide_coding_guidelines_prompt,
)


class IdeCodingBot(CodingBot):
    role = AGENT_ROLE

    def __init__(
        self,
        *,
        execution_mode: str = EXECUTION_MODE_FULL,
        config_name: str | None = None,
        interactive: bool = False,
        vision: bool = False,
        audio: bool = False,
        **kwargs: object,
    ) -> None:
        self.execution_mode = (
            EXECUTION_MODE_QUICK if execution_mode == EXECUTION_MODE_QUICK else EXECUTION_MODE_FULL
        )
        self._config_override = config_name
        self.task = coding_task_prompt(execution_mode=self.execution_mode)
        super().__init__(interactive=interactive, vision=vision, audio=audio, **kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self._config_override is not None:
            self.llm_config = self._config_override

    def build_guidelines(
        self, *, interactive: bool = False, vision: bool = False, audio: bool = False
    ) -> Prompt:
        return ide_coding_guidelines_prompt(
            execution_mode=self.execution_mode, interactive=interactive, vision=vision, audio=audio
        )
