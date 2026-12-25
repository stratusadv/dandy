"""The port a registry satisfies to grow the tool loop's tool array mid-conversation."""

from typing import Protocol, runtime_checkable

from dandy.domain.tool.tool import BaseTool


@runtime_checkable
class DynamicToolSource(Protocol):
    """A registry whose tools join the loop's array as the conversation proceeds.

    The loop may poll these between HTTP rounds from any thread, so an
    implementation must never block on outside work when answering: the cost of
    discovering a tool belongs to the action that reveals it (loading a skill,
    connecting a server), not to the round.
    """

    @property
    def active_tools_version(self) -> int:
        """A count that moves only when `active_tools()` gained tools."""
        raise NotImplementedError

    def active_tools(self) -> list[BaseTool]:
        """The tools to wire into the next round (cumulative; never shrinks)."""
        raise NotImplementedError

    def all_tool_names(self) -> set[str]:
        """Every tool name this registry can expose, offered or not."""
        raise NotImplementedError
