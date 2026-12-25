from collections.abc import Callable
from functools import wraps
from typing import ParamSpec

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.tool.tool import ToolResult
from dandy.shared.exceptions import RunStoppedError

_ToolResult = str | BaseIntel | ToolResult

_P = ParamSpec('_P')


def tool_error(operation: str) -> Callable[[Callable[_P, _ToolResult]], Callable[_P, _ToolResult]]:
    """Decorate a tool handle so any unexpected error returns an error message."""

    def decorator(handle_method: Callable[_P, _ToolResult]) -> Callable[_P, _ToolResult]:
        @wraps(handle_method)
        def wrapper(*args: _P.args, **kwargs: _P.kwargs) -> _ToolResult:
            try:
                return handle_method(*args, **kwargs)
            except RunStoppedError:
                raise
            except Exception as error:
                # Declared boundary (the tool-error decorator): a tool failure is
                # model-recoverable output, so it returns the error text to the
                # tool loop instead of aborting the turn; RunStoppedError above
                # stays flow control.
                return f'Error {operation}: {error}'

        return wrapper

    return decorator
