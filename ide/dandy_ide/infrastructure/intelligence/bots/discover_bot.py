from dandy import Bot, Prompt
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy.shared.settings.load import get_agent_llm_config
from dandy_ide.infrastructure.intelligence.intel.discover import DiscoverTitleIntel
from dandy_ide.infrastructure.intelligence.prompts.discover_prompts import (
    DISCOVER_ROLE,
    DISCOVER_TASK,
    discover_guidelines_prompt,
    discover_title_prompt,
)


class IdeDiscoverBot(CodingBot):
    role = DISCOVER_ROLE
    task = DISCOVER_TASK

    def __init__(
        self,
        *,
        config_name: str | None = None,
        interactive: bool = False,
        vision: bool = False,
        audio: bool = False,
        challenge_level: str = 'balanced',
        **kwargs: object,
    ) -> None:
        self._config_override = config_name
        self._challenge_level = challenge_level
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
        return discover_guidelines_prompt(
            interactive=interactive,
            vision=vision,
            audio=audio,
            challenge_level=self._challenge_level,
        )


class DiscoverTitleBot(Bot):
    intel_class = DiscoverTitleIntel
    role = 'Concise Chat Title Summarizer'
    task = 'Summarize the latest Discover exchange into a short 6 to 10 word title.'

    def __init__(self, *, config_name: str | None = None, **kwargs: object) -> None:
        self._config_override = config_name
        super().__init__(**kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = (
            self._config_override
            if self._config_override is not None
            else get_agent_llm_config('SIMPLE')
        )

    def process(
        self, *, user_message: str, assistant_reply: str, current_title: str
    ) -> DiscoverTitleIntel:
        return self.llm.prompt_to_intel(
            prompt=discover_title_prompt(
                user_message=user_message,
                assistant_reply=assistant_reply,
                current_title=current_title,
            ),
            intel_class=DiscoverTitleIntel,
        )
