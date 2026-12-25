from typing import Any, Callable

from dandy.domain.skill.exceptions import SkillUsageError
from dandy.shared.hashing import HashMixin


class BaseSkill(HashMixin):
    """Base class for defining skills.

    A skill bundles a prompt (instructions for the model) with a set of
    methods that are exposed to the model as tools. The system message never
    inlines a skill prompt: it lists every skill's name and description, and
    the model loads the full instructions on demand with the activate_skill
    tool. ``active`` is a deprecated tools-exposure gate: an active skill's
    method tools are wired in from the first request, while a non-active
    skill's tools join the tool list only after activation.

    Example:
        class GitSkill(BaseSkill):
            name = 'git'
            description = 'Work with the git repository: status, diffs, history.'
            prompt = 'You are working inside a git repository. Never force-push.'
            active = False
            tools = ['status']

            def status(self) -> str:
                '''Show the working tree status.'''
                return 'on branch main, nothing to commit'

    """

    name: str = ''
    description: str = ''
    prompt: str = ''
    # Design constraint (settled in the 2026-12-04 rules review): deprecated as
    # a prompt-inlining switch — it only gates tool exposure now.
    active: bool = True
    tools: list[str] = []

    def __init__(self, active: bool | None = None) -> None:
        if active is not None:
            self.active = active

        self.__post_init__()

    def __post_init__(self) -> None:
        pass

    def hash_state(self) -> Any:
        state = {
            'name': self.name,
            'description': self.description,
            'prompt': self.prompt,
            'active': self.active,
            'tools': self.tools,
        }
        state.update(vars(self))
        return state

    @property
    def tool_names(self) -> list[str]:
        """The tool names this skill's declared methods are exposed under."""
        return [f'{self.name}_{tool_name}' for tool_name in self.tools]

    def get_method(self, method_name: str) -> Callable:
        """The bound method a declared tool name refers to, validated.

        Raises SkillUsageError when the method is missing, private, or not
        callable.
        """
        method = getattr(self, method_name, None)

        if method is None or method_name.startswith('_'):
            message = (
                f'Skill "{self.name}" declares "{method_name}" in "tools" '
                f'but no such method exists.'
            )
            raise SkillUsageError(message)

        if not callable(method):
            message = (
                f'Skill "{self.name}" declares "{method_name}" in "tools" but it is not callable.'
            )
            raise SkillUsageError(message)

        return method

    def method_description(self, method_name: str) -> str:
        """First docstring line of a declared tool method, with a fallback."""
        docstring = (self.get_method(method_name).__doc__ or '').strip()
        first_line = docstring.splitlines()[0].strip() if docstring else ''

        return first_line or f'{self.name} {method_name}'


SkillType = type[BaseSkill] | BaseSkill


def to_skill_instances(skills: list[SkillType] | None) -> list[BaseSkill]:
    """Normalize skill classes and instances into a list of instances.

    Accepts subclasses of BaseSkill, instances of BaseSkill, or a mix of
    both, so callers can pass skills the same way they pass tools or Bots.
    """
    return [skill() if isinstance(skill, type) else skill for skill in skills or []]
