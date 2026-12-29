from contextlib import nullcontext
from pathlib import Path

from dandy.application.coding.agents_md import agents_md_section, read_agents_md
from dandy.application.coding.environment import environment_section
from dandy.application.coding.intelligence.prompts.coding_prompts import (
    coding_guidelines_prompt,
    coding_system_prompt,
    coding_task_prompt,
)
from dandy.application.agent.intelligence.tools import AGENT_TOOLS
from dandy.application.agent.session import session
from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.prompt.prompt import Prompt
from dandy.shared.context import project_context_scope
from dandy.shared.settings.load import get_agent_llm_config


class CodingBot(Bot):
    role = (
        'You are Dandy, an autonomous agent for hands-on technical work, operating '
        "in the user's local environment."
    )
    task = coding_task_prompt()
    interactive: bool = True
    vision: bool = False
    audio: bool = False
    project_base_path: Path | None = None

    def __init__(
        self,
        *,
        interactive: bool = True,
        vision: bool = False,
        audio: bool = False,
        project_base_path: Path | str | None = None,
        **kwargs,
    ) -> None:
        self.interactive = interactive
        self.vision = vision
        self.audio = audio
        self.project_base_path = Path(project_base_path) if project_base_path is not None else None
        self._environment_prompt: Prompt | None = None
        self._agents_md_content: str | None = None
        self._system_prompt_initialized: bool = False
        super().__init__(**kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = get_agent_llm_config('CODING')
        self.refresh_system_prompt()

    def refresh_system_prompt(self, *, only_if_agents_md_changed: bool = False) -> bool:
        """Rebuild guidelines and system override prompt from current project state.

        Captures the environment snapshot once per bot instance so volatile git
        dirty counts never mutate the system message and invalidate provider
        KV-cache prefixes between turns. Returns whether the prompt was rebuilt.
        """
        scope = (
            project_context_scope(self.project_base_path)
            if self.project_base_path is not None
            else nullcontext()
        )
        with scope:
            current_agents_md = read_agents_md(session.agents_md_path)
            if (
                only_if_agents_md_changed
                and self._system_prompt_initialized
                and current_agents_md == self._agents_md_content
            ):
                return False
            self._agents_md_content = current_agents_md
            if self._environment_prompt is None:
                self._environment_prompt = environment_section()
            self.guidelines = self.build_guidelines(
                interactive=self.interactive, vision=self.vision, audio=self.audio
            )
            self.system_override_prompt = coding_system_prompt(
                role=self.role,
                task=self.task,
                guidelines=self.guidelines,
                project_instructions=(
                    agents_md_section(current_agents_md) if current_agents_md is not None else None
                ),
                environment=self._environment_prompt,
            )
            self._system_prompt_initialized = True
            return True

    @staticmethod
    def build_guidelines(
        *, interactive: bool = True, vision: bool = False, audio: bool = False
    ) -> Prompt:
        return coding_guidelines_prompt(interactive=interactive, vision=vision, audio=audio)

    @staticmethod
    def build_project_instructions() -> Prompt | None:
        """The project's AGENTS.md as the Project Instructions body, or None when missing."""
        agents_md = read_agents_md(session.agents_md_path)

        return agents_md_section(agents_md) if agents_md is not None else None

    def process(self, user_input: Prompt | str) -> DefaultIntel:
        return self.llm.tools.prompt_to_intel(prompt=user_input, tools=AGENT_TOOLS)
