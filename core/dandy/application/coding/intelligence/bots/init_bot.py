from dandy.application.coding.intelligence.prompts.coding_prompts import coding_system_prompt
from dandy.application.coding.intelligence.prompts.init_prompts import init_guidelines_prompt
from dandy.application.agent.intelligence.tools import AGENT_TOOLS
from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.prompt.prompt import Prompt
from dandy.shared.settings.load import get_agent_llm_config


class InitBot(Bot):
    role = 'Project Documentation Engineer'
    task = (
        'Create or refresh the project AGENTS.md file: concise, factual guidance '
        'for AI coding agents working in this repository.'
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = get_agent_llm_config('CODING')
        self.guidelines = init_guidelines_prompt()
        self.system_override_prompt = coding_system_prompt(
            role=self.role, task=self.task, guidelines=self.guidelines
        )

    def process(self, user_input: Prompt | str) -> DefaultIntel:
        return self.llm.tools.prompt_to_intel(prompt=user_input, tools=AGENT_TOOLS)
