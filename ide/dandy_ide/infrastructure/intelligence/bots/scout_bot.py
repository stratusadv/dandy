from dandy import Prompt
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy.shared.settings.load import get_agent_llm_config
from dandy_ide.infrastructure.intelligence.prompts.scout_prompts import (
    SCOUT_ROLE,
    SCOUT_TASK,
    scout_guidelines_prompt,
)


class IdeScoutBot(CodingBot):
    role = SCOUT_ROLE
    task = SCOUT_TASK

    def __init__(
        self,
        *,
        config_name: str | None = None,
        interactive: bool = False,
        vision: bool = False,
        audio: bool = False,
        **kwargs: object,
    ) -> None:
        self._config_override = config_name
        super().__init__(interactive=interactive, vision=vision, audio=audio, **kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = (
            self._config_override
            if self._config_override is not None
            else get_agent_llm_config('DEFAULT')
        )

    def build_guidelines(
        self, *, interactive: bool = False, vision: bool = False, audio: bool = False
    ) -> Prompt:
        return scout_guidelines_prompt(interactive=interactive, vision=vision, audio=audio)
