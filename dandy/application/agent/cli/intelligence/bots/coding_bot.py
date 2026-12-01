from dandy.application.agent.cli.agents_md import agents_md_section, read_agents_md
from dandy.application.agent.cli.environment import environment_section
from dandy.application.agent.cli.intelligence.prompts.coding_prompts import (
    cli_system_prompt,
    coding_guidelines_prompt,
    coding_task_prompt,
)
from dandy.application.agent.intelligence.tools import AGENT_TOOLS
from dandy.application.agent.session import session
from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.prompt.prompt import Prompt
from dandy.shared.settings.load import get_cli_llm_config


class CodingBot(Bot):
    role = (
        'You are Dandy, an autonomous software engineering CLI agent working in the '
        "user's local repository."
    )
    task = coding_task_prompt()
    interactive: bool = True
    vision: bool = False
    audio: bool = False

    def __init__(
        self, *, interactive: bool = True, vision: bool = False, audio: bool = False, **kwargs
    ) -> None:
        self.interactive = interactive
        self.vision = vision
        self.audio = audio
        super().__init__(**kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = get_cli_llm_config('CODING')
        self.refresh_system_prompt()

    def refresh_system_prompt(self) -> None:
        """Rebuild guidelines and system override prompt from current project state."""
        self.guidelines = self.build_guidelines(
            interactive=self.interactive, vision=self.vision, audio=self.audio
        )
        self.system_override_prompt = cli_system_prompt(
            role=self.role, task=self.task, guidelines=self.guidelines
        )

    @staticmethod
    def build_guidelines(
        *, interactive: bool = True, vision: bool = False, audio: bool = False
    ) -> Prompt:
        agents_md = read_agents_md(session.agents_md_path)
        agents_md_prompt = agents_md_section(agents_md) if agents_md is not None else None

        return coding_guidelines_prompt(
            environment=environment_section(),
            agents_md=agents_md_prompt,
            interactive=interactive,
            vision=vision,
            audio=audio,
        )

    def process(self, user_input: Prompt | str) -> DefaultIntel:
        return self.llm.tools.prompt_to_intel(prompt=user_input, tools=AGENT_TOOLS)
