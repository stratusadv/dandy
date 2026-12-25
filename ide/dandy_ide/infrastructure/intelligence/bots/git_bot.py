from dandy import Bot
from dandy.shared.settings.load import get_agent_llm_config
from dandy_ide.infrastructure.intelligence.intel.git import CommitMessageIntel
from dandy_ide.infrastructure.intelligence.prompts.git_prompts import commit_message_prompt


class CommitMessageBot(Bot):
    intel_class = CommitMessageIntel
    role = 'Concise Git Commit Writer'
    task = 'Summarize a git diff into a clear imperative commit subject line under 72 characters.'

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

    def process(self, *, diff_text: str, context: str = '') -> CommitMessageIntel:
        return self.llm.prompt_to_intel(
            prompt=commit_message_prompt(diff_text=diff_text, context=context),
            intel_class=CommitMessageIntel,
        )
