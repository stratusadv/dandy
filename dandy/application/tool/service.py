from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Sequence

from pydantic import ValidationError

from dandy.application.agent.compaction import summarize_and_compact_history
from dandy.domain.guard.defaults import default_guards
from dandy.domain.guard.guard import Guard, GuardChain, GuardEvent
from dandy.domain.intel.factory import IntelFactory
from dandy.domain.message.compaction import COMPACTION_TARGET_RATIO, DEFAULT_CONTEXT_WINDOW
from dandy.domain.request.exceptions import LlmExternalError, LlmUsageError
from dandy.domain.tool.beat import StoryBeat
from dandy.domain.tool.dynamic import DynamicToolSource
from dandy.domain.tool.intel import ToolCallIntel, ToolCallsIntel
from dandy.domain.tool.tool import BaseTool, ToolHandler, ToolResult, ToolType, to_tool_instances
from dandy.infrastructure.recorder.tool_events import recorder_add_tool_result_event
from dandy.shared.cancellation import stop_signal
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.shared.service.service import BaseService
from dandy.shared.utils import (
    pascal_to_title_case,
    pydantic_validation_error_to_str,
    truncate_output,
)

if TYPE_CHECKING:
    from pathlib import Path

    from dandy.domain.intel.typing import IntelType
    from dandy.domain.prompt.prompt import Prompt


def _tool_preview(text: str, limit: int = 240) -> str:
    """One-line preview of tool arguments or results for verbose tracing."""
    text = text.replace('\n', '\\n')
    return f'{text[:limit]}{"..." if len(text) > limit else ""}'


def _dynamic_tool_sources(*sources: DynamicToolSource | None) -> list[DynamicToolSource]:
    """The registries whose tools join the round's array as the conversation proceeds."""
    return [
        source for source in sources if source is not None and isinstance(source, DynamicToolSource)
    ]


def _dynamic_tool_version(sources: list[DynamicToolSource]) -> int:
    return sum(source.active_tools_version for source in sources)


def _dynamic_tool_names(sources: list[DynamicToolSource]) -> set[str]:
    return {name for source in sources for name in source.all_tool_names()}


class ToolService(BaseService['dandy.application.tool.mixin.ToolServiceMixin']):
    def prompt_to_intel(
        self,
        prompt: Prompt | str | None = None,
        intel_class: type[IntelType] | None = None,
        intel_object: IntelType | None = None,
        tools: list[ToolType] | None = None,
        tool_functions: dict[str, ToolHandler] | None = None,
        max_tool_iterations: int | None = 5,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
        tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
        guards: Sequence[Guard] | None = None,
        **kwargs,
    ) -> IntelType:
        skill_service = self.owner.skills
        dynamic_sources = _dynamic_tool_sources(skill_service, getattr(self.owner, 'mcp', None))
        user_tools = to_tool_instances(tools)
        self._validate_no_tool_name_collision(user_tools, dynamic_sources)
        tool_functions = tool_functions or {}

        iteration_count = 0
        guard_chain = GuardChain(guards) if guards is not None else GuardChain(default_guards())
        cached_dynamic_tools_version: int | None = None
        offered_dynamic_tools: list[BaseTool] = []
        offered_dynamic_names: set[str] = set()
        round_tools: list[BaseTool] = list(user_tools)
        tools_by_name: dict[str, BaseTool] = {tool.name: tool for tool in round_tools}

        while True:
            if stop_signal.is_set():
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

            context_size = getattr(self.owner.config, 'context_size', 0) or DEFAULT_CONTEXT_WINDOW
            # measured: re-walking per tool call cost a full message sweep each
            # time and let guards in one round disagree about the size of the
            # conversation they watch, so the walk runs once per round and the
            # round-start guards and the tool-call events share it.
            history_token_count = self.owner.messages.estimated_token_count

            round_outcome = guard_chain.on_round_start(history_token_count, context_size)

            if round_outcome.compact:
                self._compact_history(progress_callback=progress_callback)
                history_token_count = self.owner.messages.estimated_token_count

            current_version = _dynamic_tool_version(dynamic_sources)
            if current_version != cached_dynamic_tools_version:
                self._offer_dynamic_tools(
                    dynamic_sources, offered_dynamic_tools, offered_dynamic_names
                )
                cached_dynamic_tools_version = current_version
                round_tools = [*user_tools, *offered_dynamic_tools]
                tools_by_name = {tool.name: tool for tool in round_tools}

            sends_tools = tools is not None or bool(offered_dynamic_tools)

            intel = self.owner.prompt_to_intel(
                prompt=prompt if iteration_count == 0 else None,
                intel_class=intel_class,
                intel_object=intel_object,
                tools=round_tools if sends_tools else None,
                **kwargs,
            )

            if not isinstance(intel, ToolCallsIntel):
                if verbose_callback is not None:
                    verbose_callback(
                        f'Round {iteration_count + 1}: model returned a final response'
                    )
                return intel

            if max_tool_iterations is not None and iteration_count >= max_tool_iterations:
                self._raise_iteration_limit(max_tool_iterations, verbose_callback)

            round_number = iteration_count + 1

            if verbose_callback is not None:
                verbose_callback(f'Round {round_number}: model requested {len(intel)} tool call(s)')

            if intel.summary and progress_callback is not None:
                progress_callback(StoryBeat(description=intel.summary, kind='narration'))

            pending_image_paths: list[Path] = []
            pending_audio_paths: list[Path] = []

            for tool_call in intel:
                if stop_signal.is_set():
                    raise RunStoppedError(RUN_STOPPED_MESSAGE)

                if verbose_callback is not None:
                    verbose_callback(
                        f'  - {tool_call.name} args: {_tool_preview(tool_call.arguments)}'
                    )

                image_paths, audio_paths = self._process_tool_call(
                    tool_call=tool_call,
                    tools_by_name=tools_by_name,
                    tool_functions=tool_functions,
                    guard_chain=guard_chain,
                    round_number=round_number,
                    context_size=context_size,
                    history_token_count=history_token_count,
                    progress_callback=progress_callback,
                    verbose_callback=verbose_callback,
                    tool_call_callback=tool_call_callback,
                )
                pending_image_paths.extend(image_paths)
                pending_audio_paths.extend(audio_paths)

            self._append_pending_media(pending_image_paths, pending_audio_paths)

            iteration_count += 1

    def _append_pending_media(self, image_paths: list[Path], audio_paths: list[Path]) -> None:
        if image_paths or audio_paths:
            self.owner.messages.add_message(
                role='user',
                text='Media loaded by the previous tool call(s).',
                image_file_paths=image_paths or None,
                audio_file_paths=audio_paths or None,
            )

    @staticmethod
    def _offer_dynamic_tools(
        dynamic_sources: list[DynamicToolSource],
        offered_tools: list[BaseTool],
        offered_names: set[str],
    ) -> None:
        """Grow the offered tool array by appending what a registry newly exposes.

        The provider renders the tool array ahead of the whole conversation and reuses
        its saved key-value state only for a prefix that matches byte for byte, so an
        entry removed mid-conversation costs the cache for every token behind it. A
        registry offering fewer tools than it did therefore keeps the earlier entries
        served (the conversation already believes they exist) and only new names append.
        """
        for source in dynamic_sources:
            for tool in source.active_tools():
                if tool.name not in offered_names:
                    offered_names.add(tool.name)
                    offered_tools.append(tool)

    @staticmethod
    def _validate_no_tool_name_collision(
        user_tools: list[BaseTool], dynamic_sources: list[DynamicToolSource]
    ) -> None:
        generated_names = _dynamic_tool_names(dynamic_sources)
        colliding = sorted({tool.name for tool in user_tools} & generated_names)

        if colliding:
            message = (
                f'The tool name(s) {colliding} collide with names generated by a skill '
                f'or an MCP server; rename the tool, the skill method, or the server.'
            )
            raise LlmUsageError(message)

    def _compact_history(
        self, progress_callback: Callable[[StoryBeat], None] | None = None
    ) -> None:
        """Trim the accumulated conversation before the next LLM round.

        Long-running tool loops append a tool-call request plus its results per
        round, which can overflow the provider's context window when the loop
        is unbounded. Compacts to a fraction of the resolved config's
        ``CONTEXT_SIZE`` (a default window when unset), keeping the system
        message and the newest exchange. The context-pressure guard decides
        when this runs, so a steady state where each round re-adds about what
        compaction just dropped does not compact every round.
        """
        context_size = getattr(self.owner.config, 'context_size', 0) or DEFAULT_CONTEXT_WINDOW
        target_token_count = max(1, int(context_size * COMPACTION_TARGET_RATIO))

        if progress_callback is not None:
            progress_callback(
                StoryBeat(
                    description='... Compacting my thoughts into a more manageable size',
                    kind='compaction',
                )
            )

        summarize_and_compact_history(self.owner.messages, target_token_count)

    @staticmethod
    def _raise_iteration_limit(
        max_tool_iterations: int, verbose_callback: Callable[[str], None] | None
    ) -> None:
        if verbose_callback is not None:
            verbose_callback(
                f'GAVE UP: reached {max_tool_iterations} tool iterations without a final response'
            )
        message = (
            f'LLM Tool Service gave up after {max_tool_iterations} tool '
            f'iterations without a final response.'
        )
        raise LlmExternalError(message)

    def _process_tool_call(
        self,
        tool_call: ToolCallIntel,
        tools_by_name: dict[str, BaseTool],
        tool_functions: dict[str, ToolHandler],
        *,
        guard_chain: GuardChain,
        round_number: int,
        context_size: int,
        history_token_count: int,
        progress_callback: Callable[[StoryBeat], None] | None = None,
        verbose_callback: Callable[[str], None] | None = None,
        tool_call_callback: Callable[[str, dict[str, object]], None] | None = None,
    ) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
        tool = tools_by_name.get(tool_call.name)

        if tool is None:
            # measured: raising on a hallucinated tool name aborted the whole
            # turn for what is a model mistake, not a wiring bug. It is corrected
            # the way invalid arguments are (reported as the tool result, listing
            # the real tools), and the call still passes the guard chain keyed on
            # the name alone — its arguments never validated — so a model that
            # keeps inventing the same tool gets steered and fails the loop fast.
            available = ', '.join(sorted(tools_by_name)) or '(none)'
            unknown_result = (
                f'Tool "{tool_call.name}" does not exist. The available tools are: '
                f'{available}. Call one of them or give your final answer.'
            )

            if verbose_callback is not None:
                verbose_callback(f'  - {tool_call.name} UNKNOWN tool (fed back to model)')

            recorder_add_tool_result_event(
                tool_name=tool_call.name, result=unknown_result, event_id=self.recorder_event_id
            )

            feedback_text = guard_chain.on_tool_call(
                GuardEvent(
                    tool_name=tool_call.name,
                    arguments={},
                    result_text=unknown_result,
                    round_number=round_number,
                    history_token_count=history_token_count,
                    context_window=context_size,
                ),
                verbose_callback=verbose_callback,
            )

            self.owner.messages.add_message(
                role='tool', tool_call_id=tool_call.id, text=feedback_text
            )
            return (), ()

        tool_function = tool_functions.get(tool_call.name)

        parameters_intel_class = tool.get_parameters_intel_class()

        try:
            arguments_intel = IntelFactory.json_str_to_intel_object(
                json_str=tool_call.arguments.strip() or '{}', intel=parameters_intel_class
            )
        except ValidationError as error:
            if verbose_callback is not None:
                verbose_callback(
                    f'  - {tool_call.name} args INVALID: '
                    f'{pydantic_validation_error_to_str(error)} (fed back to model)'
                )

            invalid_result = (
                f'Tool "{tool_call.name}" received arguments that could not '
                f'be validated: {pydantic_validation_error_to_str(error)}'
            )

            recorder_add_tool_result_event(
                tool_name=tool_call.name, result=invalid_result, event_id=self.recorder_event_id
            )

            feedback_text = guard_chain.on_tool_call(
                GuardEvent(
                    tool_name=tool_call.name,
                    arguments={},
                    result_text=invalid_result,
                    round_number=round_number,
                    history_token_count=history_token_count,
                    context_window=context_size,
                ),
                verbose_callback=verbose_callback,
            )

            self.owner.messages.add_message(
                role='tool', tool_call_id=tool_call.id, text=feedback_text
            )
            return (), ()

        arguments_kwargs = arguments_intel.model_dump()

        if progress_callback is not None and tool.emits_story_beat:
            label = tool.action_label or pascal_to_title_case(tool_call.name)
            description = tool.action_output(**arguments_kwargs) or ''
            progress_callback(
                StoryBeat(
                    label=label,
                    description=description,
                    can_mutate_state=tool.can_mutate_state,
                    is_dangerous=tool.is_dangerous,
                    can_affect_system=tool.can_affect_system,
                )
            )

        if tool_function is None:
            result = tool.handle(**arguments_kwargs)
        else:
            result = tool_function(arguments_intel)

        if tool_call_callback is not None:
            tool_call_callback(tool_call.name, arguments_kwargs)

        image_paths: tuple[Path, ...] = ()
        audio_paths: tuple[Path, ...] = ()

        if isinstance(result, ToolResult):
            result_text = result.text
            image_paths = result.image_file_paths
            audio_paths = result.audio_file_paths
        elif isinstance(result, str):
            result_text = result
        else:
            result_text = result.model_dump_json()

        result_text = truncate_output(result_text)

        if verbose_callback is not None:
            verbose_callback(f'  - {tool_call.name} result: {_tool_preview(result_text)}')

        recorder_add_tool_result_event(
            tool_name=tool_call.name, result=result_text, event_id=self.recorder_event_id
        )

        feedback_text = guard_chain.on_tool_call(
            GuardEvent(
                tool_name=tool_call.name,
                arguments=arguments_kwargs,
                result_text=result_text,
                round_number=round_number,
                history_token_count=history_token_count,
                context_window=context_size,
            ),
            verbose_callback=verbose_callback,
        )

        self.owner.messages.add_message(role='tool', tool_call_id=tool_call.id, text=feedback_text)

        return image_paths, audio_paths

    def reset(self) -> None:
        pass
