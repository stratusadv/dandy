from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING, Callable, Sequence

from dandy.application.agent.agent import AGENT_MAX_TOOL_ROUNDS_DEFAULT, Agent
from dandy.application.coding.agents_md import read_agents_md
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy.application.coding.intelligence.bots.init_bot import InitBot
from dandy.application.coding.intelligence.prompts.init_prompts import init_prompt
from dandy.application.agent.intelligence.tools import (
    AGENT_TOOLS,
    AUDIO_TOOLS,
    BROWSER_TOOLS,
    VISION_TOOLS,
    WEB_TOOLS,
)
from dandy.application.agent.intelligence.tools.browser import browser_session
from dandy.application.agent.intelligence.tools.question import QuestionHandler, QuestionTool
from dandy.application.agent.session import session
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.message.content import MessageContent
from dandy.domain.prompt.prompt import Prompt
from dandy.shared.context import project_context_scope
from dandy.shared.jobs import job_registry
from dandy.shared.prompt_cache import prompt_cache_key
from dandy.shared.settings.load import has_agent_llm_config

if TYPE_CHECKING:
    from pathlib import Path

    from dandy.domain.guard.guard import Guard
    from dandy.domain.message.message import Message
    from dandy.domain.skill.skill import SkillType
    from dandy.domain.tool.beat import StoryBeat
    from dandy.domain.tool.policy import ToolPolicy
    from dandy.domain.tool.tool import ToolType
    from dandy.shared.cancellation import CancellationToken


class CodingAgent(Agent):
    """Multi-turn coding agent that keeps the conversation across turns."""

    bot: CodingBot

    mcp_issues: list[str] = []

    def __init__(
        self,
        ask_user: QuestionHandler | None = None,
        skills: list[SkillType] | None = None,
        guards: Sequence[Guard] | None = None,
        project_base_path: Path | str | None = None,
        cancellation_token: CancellationToken | None = None,
        *,
        bot: CodingBot | None = None,
        tools: Sequence[ToolType] | None = None,
        max_tool_rounds: int | None = AGENT_MAX_TOOL_ROUNDS_DEFAULT,
        tool_policy: ToolPolicy | None = None,
        register_mcp: bool = True,
    ) -> None:
        interactive = ask_user is not None
        vision_enabled = has_agent_llm_config('VISION')
        audio_enabled = has_agent_llm_config('AUDIO')

        if tools is None:
            resolved_tools: list[ToolType] = [*AGENT_TOOLS, *BROWSER_TOOLS, *WEB_TOOLS]

            if vision_enabled:
                resolved_tools.extend(VISION_TOOLS)

            if audio_enabled:
                resolved_tools.extend(AUDIO_TOOLS)

            if interactive:
                resolved_tools.append(QuestionTool(ask_user=ask_user))
        else:
            resolved_tools = list(tools)

        resolved_bot = (
            bot
            if bot is not None
            else CodingBot(
                interactive=interactive,
                vision=vision_enabled,
                audio=audio_enabled,
                project_base_path=project_base_path,
            )
        )

        super().__init__(
            bot=resolved_bot,
            tools=resolved_tools,
            skills=skills,
            max_tool_rounds=max_tool_rounds,
            intel_class=DefaultIntel,
            guards=guards,
            project_base_path=project_base_path,
            cancellation_token=cancellation_token,
            tool_policy=tool_policy,
        )

        if register_mcp:
            self.register_mcp_servers()

        if self.project_base_path is not None and self.bot.llm.config.prompt_cache_key is None:
            self.bot.llm.config.prompt_cache_key = prompt_cache_key(
                self.project_base_path, self.bot.llm.config.name
            )

    def register_mcp_servers(self) -> list[str]:
        """Tell the model which configured MCP servers exist.

        The bot's LLM service already registered `MCP_SERVERS` and folded the
        servers into its system prompt; the servers' own tools join the tool
        array only once the model activates one, so nothing here connects.
        Returns the configuration issues found, so hosts can surface them.
        """
        self.mcp_issues = self.bot.llm.mcp.issues

        return self.mcp_issues

    def _prepare_message(
        self,
        message: Prompt | str | None,
        _progress_callback: Callable[[StoryBeat], None] | None = None,
        _verbose_callback: Callable[[str], None] | None = None,
    ) -> Prompt | str | None:
        """Tell the model about an interrupted attempt before the next request.

        When the previous turn died mid tool round, the quarantined round is
        summarized into a one-time note prepended to the incoming message so
        the model knows work may be half-done instead of silently retrying
        from a rewound conversation.
        """
        if not self.interrupted_round:
            return message

        note = self._interrupted_round_note(self.interrupted_round)
        self.interrupted_round = []

        if message is None:
            return note

        message_text = message.to_str() if isinstance(message, Prompt) else message

        return f'{note}\n\n{message_text}'

    def _interrupted_round_note(self, interrupted_round: list[Message]) -> str:
        opening = (
            'The previous turn was interrupted before it finished. '
            'It had requested these tool calls:'
        )
        lines = [opening]
        call_lines = []

        for message in interrupted_round:
            for tool_call in message.tool_calls or []:
                function = tool_call.get('function', {})
                arguments = str(function.get('arguments', ''))

                if len(arguments) > 200:
                    arguments = f'{arguments[:200]}...'

                call_lines.append(f'- {function.get("name", "unknown")}({arguments})')

        lines.extend(call_lines[:8])

        if len(call_lines) > 8:
            lines.append(f'- ... and {len(call_lines) - 8} more')

        if self.last_turn_error is not None:
            lines.append(
                f'It ended with {self.last_turn_error.error_type}: {self.last_turn_error.message}'
            )

        lines.append(
            'Some results may be missing and work may be half-done; verify the current '
            'state before repeating or continuing that work.'
        )

        return '\n'.join(lines)

    def reload_agents_md(self) -> str:
        """Re-read the project AGENTS.md and sync it into the system prompt when changed.

        Skips mutating the system message when AGENTS.md is unchanged so
        provider KV-cache prefixes stay intact across turns in a session.
        Returns the active system prompt text.
        """
        scope = (
            project_context_scope(self.project_base_path)
            if self.project_base_path is not None
            else nullcontext()
        )
        with scope:
            changed = self.bot.refresh_system_prompt(only_if_agents_md_changed=True)
            if not changed and self.history.has_system_message:
                return self.bot.llm.build_system_prompt()
            system_prompt = self.bot.llm.rebuild_system_prompt()

        if self.history.has_system_message:
            self.history.messages[0].content = [MessageContent(type='text', text=system_prompt)]

        return system_prompt

    def run_init_pass(
        self,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
    ) -> str | None:
        """Run the AGENTS.md generation pass in a fresh InitBot conversation.

        The bot explores the project and writes (or refreshes) AGENTS.md at
        the project root, reading the existing file from the prompt when one
        exists. On success the coding agent's system prompt is reloaded from
        the file. Returns the bot's summary text, or None when the file was
        not written.
        """
        scope = (
            project_context_scope(self.project_base_path)
            if self.project_base_path is not None
            else nullcontext()
        )
        with scope:
            init_bot = InitBot()

            result_intel: DefaultIntel = init_bot.llm.tools.prompt_to_intel(
                prompt=init_prompt(read_agents_md(session.agents_md_path)),
                tools=AGENT_TOOLS,
                intel_class=DefaultIntel,
                progress_callback=progress_callback,
                verbose_callback=verbose_callback,
                max_tool_iterations=AGENT_MAX_TOOL_ROUNDS_DEFAULT,
                guards=self.guards,
                tool_policy=self.tool_policy,
            )

            if not session.agents_md_path.is_file():
                return None

            self.reload_agents_md()

            return result_intel.text

    def close(self) -> None:
        """Release external resources (MCP servers, browser session, background jobs)."""
        try:
            self.bot.llm.mcp.close()
        finally:
            browser_session.close()
            job_registry.kill_all()

    def clear(self) -> None:
        self.close()
        super().clear()
