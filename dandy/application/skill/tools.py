from functools import wraps
from typing import TYPE_CHECKING, Any, Callable

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.tool.tool import BaseTool

if TYPE_CHECKING:
    from dandy.application.skill.service import SkillService


class SkillMethodTool(BaseTool):
    """A tool that exposes one skill method under a prefixed tool name.

    The wrapped method's typed signature becomes the tool's parameter schema
    (the same mechanism BaseTool uses for its handle).
    """

    def __init__(self, tool_name: str, description: str, method: Callable) -> None:
        self.name: str = tool_name
        self.description: str = description
        self._method: Callable = method

        @wraps(method)
        def _bound_handle(**kwargs: Any) -> str | BaseIntel:
            return method(**kwargs)

        self._handle: Callable = _bound_handle

        super().__init__()

    @property
    def handle(self) -> Callable:
        return self._handle


class ActivateSkillTool(BaseTool):
    name = 'activate_skill'
    description = (
        "Load a skill's full instructions by name so they enter the "
        "conversation as this tool's result; for a skill whose tools are not "
        'yet exposed it also makes them available. The result contains the '
        'skill instructions to follow.'
    )

    action_label = 'Using Skill'

    def __init__(self, skill_service: 'SkillService') -> None:
        self._skill_service: SkillService = skill_service

        super().__init__()

    def handle(self, name: str) -> str:
        return self._skill_service.activate(name)

    def action_output(self, **kwargs: Any) -> str:
        return str(kwargs.get('name') or '')
