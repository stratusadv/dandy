from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from dandy.domain.tool.tool import BaseTool

DEFAULT_DANGEROUS_TOOL_NAMES: frozenset[str] = frozenset(
    {'activate_mcp_server', 'delete_file', 'run_command', 'run_tests'}
)


def _is_within_allowed_roots(
    raw_path: str, allowed_roots: tuple[Path, ...], base_root: Path
) -> bool:
    candidate = Path(raw_path).expanduser()
    resolved = (candidate if candidate.is_absolute() else base_root / candidate).resolve()
    return any(resolved.is_relative_to(root) for root in allowed_roots)


@dataclass(frozen=True)
class ToolPolicy:
    """Host-configurable execution policy evaluated before each tool runs.

    ``allowed_roots`` confines tools declaring ``path_parameters`` or
    ``batch_path_parameters`` to those directories (plus the system temp
    directory when ``allow_temp_dir`` is True). ``confirm_dangerous`` gates
    tools marked ``is_dangerous`` or named in ``dangerous_tools``.
    ``before_call`` provides a general pre-execution hook returning an error
    string to deny the call or ``None`` to allow it.
    """

    allowed_roots: tuple[Path, ...] = ()
    allow_temp_dir: bool = True
    temp_root: Path | None = None
    dangerous_tools: frozenset[str] = DEFAULT_DANGEROUS_TOOL_NAMES
    confirm_dangerous: Callable[[BaseTool, dict[str, object]], bool] | None = None
    before_call: Callable[[BaseTool, dict[str, object]], str | None] | None = None

    @classmethod
    def for_project(
        cls,
        project_root: Path | str,
        *,
        allow_temp_dir: bool = True,
        temp_root: Path | None = None,
        dangerous_tools: frozenset[str] = DEFAULT_DANGEROUS_TOOL_NAMES,
        confirm_dangerous: Callable[[BaseTool, dict[str, object]], bool] | None = None,
        before_call: Callable[[BaseTool, dict[str, object]], str | None] | None = None,
    ) -> ToolPolicy:
        return cls(
            allowed_roots=(Path(project_root).resolve(),),
            allow_temp_dir=allow_temp_dir,
            temp_root=temp_root,
            dangerous_tools=dangerous_tools,
            confirm_dangerous=confirm_dangerous,
            before_call=before_call,
        )

    def _effective_roots(self) -> tuple[Path, ...]:
        roots = [root.resolve() for root in self.allowed_roots]
        if self.allow_temp_dir and roots:
            temp_path = (
                self.temp_root if self.temp_root is not None else Path(tempfile.gettempdir())
            ).resolve()
            roots.append(temp_path)
        return tuple(roots)

    def evaluate(self, tool: BaseTool, arguments: dict[str, object]) -> str | None:
        if self.allowed_roots:
            effective_roots = self._effective_roots()
            base_root = effective_roots[0]
            for argument_name in tool.path_parameters:
                argument_value = arguments.get(argument_name)
                if (
                    isinstance(argument_value, str)
                    and argument_value.strip()
                    and not _is_within_allowed_roots(
                        argument_value.strip(), effective_roots, base_root
                    )
                ):
                    return (
                        f'Error: path "{argument_value}" is outside the project '
                        'and temp directories.'
                    )
            for argument_name in tool.batch_path_parameters:
                argument_value = arguments.get(argument_name)
                if isinstance(argument_value, str) and argument_value.strip():
                    for raw_entry in argument_value.split(','):
                        entry = raw_entry.strip()
                        if entry and not _is_within_allowed_roots(
                            entry, effective_roots, base_root
                        ):
                            return (
                                f'Error: path "{entry}" is outside the project '
                                'and temp directories.'
                            )

        if (
            self.confirm_dangerous is not None
            and (tool.is_dangerous or tool.name in self.dangerous_tools)
            and not self.confirm_dangerous(tool, arguments)
        ):
            return 'User denied this action. Do not retry it.'

        if self.before_call is not None:
            return self.before_call(tool, arguments)

        return None
