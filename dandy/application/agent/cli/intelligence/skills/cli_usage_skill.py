from dandy.application.agent.cli.intelligence.prompts.cli_usage_prompt import cli_usage_prompt
from dandy.domain.skill.skill import BaseSkill


class CliUsageSkill(BaseSkill):
    """Built-in on-demand skill teaching the agent how to use and configure the CLI."""

    name = 'dandy_cli'
    description = (
        'How to use and configure the Dandy CLI: the REPL slash commands, the '
        'one-shot flags, session save/resume, settings (LLM_CONFIGS, CLI_CONFIG, '
        'the dandy.json fallback), skills, attachments, and logs. Use when the '
        'user asks how the dandy command itself works or how to set it up.'
    )
    active = False
    tools = []

    def __post_init__(self) -> None:
        self.prompt = cli_usage_prompt().to_str()


CLI_BUILTIN_SKILLS: list[type[BaseSkill]] = [CliUsageSkill]
