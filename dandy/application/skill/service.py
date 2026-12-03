from __future__ import annotations

from typing import TYPE_CHECKING

from dandy.application.skill.tools import ActivateSkillTool, SkillMethodTool
from dandy.domain.skill.exceptions import SkillUsageError
from dandy.domain.skill.prompts import skill_system_prompt_section
from dandy.domain.skill.skill import BaseSkill, SkillType, to_skill_instances
from dandy.shared.service.service import BaseService

if TYPE_CHECKING:
    from dandy.domain.tool.tool import BaseTool

_ACTIVATE_TOOL_NAME = 'activate_skill'


class SkillService(BaseService['dandy.application.skill.mixin.SkillServiceMixin']):
    """Registry for the skills attached to a bot's LLM service.

    No skill prompt is inlined in the system message: every skill contributes
    only its name and description, and the model loads a skill's full
    instructions on demand through the activate_skill tool. Skills marked
    active (the deprecated tools-exposure gate on BaseSkill) have their
    method tools wired in from the first request; the rest expose their tools
    only after activation. A loaded skill stays loaded and its activation is
    one-way until reset.
    """

    def __post_init__(self) -> None:
        self._skills: list[BaseSkill] = []
        self._registered_skill_names: set[str] = set()
        self._registered_tool_names: set[str] = set()
        self._activated: set[str] = set()
        self._skill_tools: dict[str, list[BaseTool]] = {}
        self._activate_tool: ActivateSkillTool | None = None
        self._active_tools_cache: tuple[BaseTool, ...] | None = None
        self._active_tools_version: int = 0

    @property
    def active_tools_version(self) -> int:
        """Monotonic counter bumped whenever the active tool set changes."""
        return self._active_tools_version

    def _invalidate_active_tools(self) -> None:
        self._active_tools_cache = None
        self._active_tools_version += 1

    def register(self, skills: list[SkillType] | None) -> None:
        """Normalize, validate, and add skills to the registry."""
        for skill in to_skill_instances(skills):
            self._validate_skill(skill)
            built_tools = self._build_skill_tools(skill)
            self._skills.append(skill)
            self._registered_skill_names.add(skill.name)
            self._skill_tools[skill.name] = built_tools
            self._registered_tool_names.update(tool.name for tool in built_tools)
            self._invalidate_active_tools()

    def system_prompt_section(self) -> str:
        """The skills section of the system message (empty when no skills)."""
        return skill_system_prompt_section(self._skills).to_str()

    def active_tools(self) -> list[BaseTool]:
        """Skill method tools currently exposed, plus activate_skill if needed."""
        if self._active_tools_cache is None:
            tools: list[BaseTool] = []

            for skill in self._skills:
                if skill.active or skill.name in self._activated:
                    tools.extend(self._skill_tools[skill.name])

            if self._has_unloaded_skills():
                tools.append(self._activate_tool_instance())

            self._active_tools_cache = tuple(tools)

        return list(self._active_tools_cache)

    def all_tool_names(self) -> set[str]:
        """Every tool name this registry can expose in the current state."""
        names = set(self._registered_tool_names)

        if self._has_unloaded_skills():
            names.add(_ACTIVATE_TOOL_NAME)

        return names

    def activate(self, name: str) -> str:
        """Load a skill's instructions; the return value is the tool result.

        Works for every registered skill. Loading a skill whose tools are not
        yet exposed (the non-active ones) also exposes them; for an active
        skill the tool bookkeeping no-ops and only the prompt is delivered.
        """
        skill = next((candidate for candidate in self._skills if candidate.name == name), None)

        if skill is None:
            available = [candidate.name for candidate in self._skills]
            available_text = f' Available skills: {", ".join(available)}.' if available else ''
            return f'No skill named "{name}" was registered.{available_text}'

        was_loaded = name in self._activated

        self._activated.add(name)
        self._invalidate_active_tools()

        lead = (
            f'Skill "{name}" was already loaded' if was_loaded else f'Skill "{name}" is now loaded'
        )

        if skill.prompt:
            return f'{lead}. Follow the instructions below.\n\n{skill.prompt}'

        if skill.active:
            return f'{lead}. It has no additional instructions; its tools are already available.'

        return f'{lead}. It has no additional instructions; its tools are now available.'

    @property
    def activated_names(self) -> list[str]:
        """The names of the skills loaded through activate_skill so far."""
        return sorted(self._activated)

    def restore_activated(self, names: list[str]) -> None:
        """Re-mark skills as loaded without re-emitting their prompts.

        Used when a resumed conversation restores its state after a reset:
        the saved history already carries each skill's activation tool result,
        so only the registry's bookkeeping needs rebuilding.
        """
        supplied = set(names)
        registered = {skill.name for skill in self._skills} & supplied

        if registered:
            self._activated.update(registered)
            self._invalidate_active_tools()

    def reset(self) -> None:
        self._activated.clear()
        self._invalidate_active_tools()

    def _validate_skill(self, skill: BaseSkill) -> None:
        if not skill.name:
            message = (
                f'"{skill.__class__.__name__}" does not have a "name" attribute, '
                f'every BaseSkill subclass must define one.'
            )
            raise SkillUsageError(message)

        if not skill.description:
            message = (
                f'Skill "{skill.name}" needs a "description": the system message '
                f'lists only names and descriptions, so without one the model '
                f'never knows the skill exists or when to load it.'
            )
            raise SkillUsageError(message)

        if skill.name in self._registered_skill_names:
            message = f'Two registered skills share the name "{skill.name}".'
            raise SkillUsageError(message)

        for tool_name in skill.tool_names:
            if tool_name == _ACTIVATE_TOOL_NAME:
                message = (
                    f'Skill "{skill.name}" generates the tool name '
                    f'"{_ACTIVATE_TOOL_NAME}", which is reserved.'
                )
                raise SkillUsageError(message)

            if tool_name in self._registered_tool_names:
                message = f'Two registered skills generate the tool name "{tool_name}".'
                raise SkillUsageError(message)

        for method_name in skill.tools:
            skill.get_method(method_name)

    @staticmethod
    def _build_skill_tools(skill: BaseSkill) -> list[BaseTool]:
        return [
            SkillMethodTool(
                tool_name=f'{skill.name}_{method_name}',
                description=skill.method_description(method_name),
                method=skill.get_method(method_name),
            )
            for method_name in skill.tools
        ]

    def _has_unloaded_skills(self) -> bool:
        """Whether any skill still has an unread prompt or gated tools to offer."""
        return any(
            skill.name not in self._activated and (skill.prompt or not skill.active)
            for skill in self._skills
        )

    def _activate_tool_instance(self) -> ActivateSkillTool:
        if self._activate_tool is None:
            self._activate_tool = ActivateSkillTool(skill_service=self)

        return self._activate_tool
