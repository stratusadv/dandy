import copy
import inspect
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from weakref import WeakKeyDictionary

from dandy.domain.intel.factory import IntelFactory
from dandy.domain.intel.intel import BaseIntel
from dandy.domain.tool.exceptions import ToolUsageError
from dandy.shared.cancellation import StopSignal
from dandy.shared.hashing import HashMixin
from dandy.shared.subprocess import run_subprocess

_TOOL_CACHE_LOCK = threading.RLock()
_CLASS_PARAMETERS_INTEL_CACHE: WeakKeyDictionary[type['BaseTool'], type[BaseIntel]] = (
    WeakKeyDictionary()
)
_PARAMETERS_SCHEMA_CACHE: WeakKeyDictionary[type[BaseIntel], dict] = WeakKeyDictionary()


@dataclass(frozen=True)
class ToolResult:
    """A tool output carrying text plus optional image or audio files for the model."""

    text: str
    image_file_paths: tuple[Path, ...] = ()
    audio_file_paths: tuple[Path, ...] = ()


ToolHandler = Callable[[BaseIntel | str], str | BaseIntel | ToolResult]


class BaseTool(HashMixin, ABC):
    """Base class for defining tools.

    Subclasses define the tool's name, description and must override the
    abstract handle method whose typed signature becomes the tool's parameter
    schema. The validated arguments are passed to handle as keyword arguments,
    so tools need no dedicated Intel class.

    An optional action_label class attribute names the tool's running beat
    (for example, 'Reading'); without one, the title-cased tool name is used.
    The optional action_output method builds the per-call detail shown next to
    the label while the tool runs, from the validated keyword arguments. The
    can_mutate_state class attribute (default False) marks tools that can
    change state. The is_dangerous class attribute (default False) marks tools
    whose calls can do real harm, and the can_affect_system class attribute
    (default False) marks tools that reach outside the project; UIs can style
    story beats differently for each risk level. The emits_story_beat class
    attribute (default True) controls whether the tool's execution beat is
    emitted at all; a tool that renders its own UI while it runs (such as a
    question prompt) sets it to False.

    Example:
        class GetWeatherTool(BaseTool):
            name = 'get_weather'
            description = 'Get the current weather for a location.'

            def handle(self, location: str = '', units: str = 'celsius') -> str:
                return f'The weather in {location} is {units}.'

    """

    name: str = ''
    description: str = ''
    action_label: str = ''
    can_mutate_state: bool = False
    is_dangerous: bool = False
    can_affect_system: bool = False
    emits_story_beat: bool = True
    path_parameters: tuple[str, ...] = ()
    batch_path_parameters: tuple[str, ...] = ()

    timeout_seconds: int = 30
    use_shell: bool = False

    @property
    def is_read_only(self) -> bool:
        return not self.can_mutate_state and not self.can_affect_system and not self.is_dangerous

    def __init__(self) -> None:
        self._handle_signature_intel_class: type[BaseIntel] | None = None
        self.__post_init__()

    def __post_init__(self) -> None:
        pass

    def hash_state(self) -> Any:
        """The tool state both hash levels digest.

        Dynamic seam: `vars(self)` folds in subclass attributes of any type, so
        the state dict's value types are open-ended.
        """
        state = {
            'name': self.name,
            'description': self.description,
            'action_label': self.action_label,
            'can_mutate_state': self.can_mutate_state,
            'is_dangerous': self.is_dangerous,
            'can_affect_system': self.can_affect_system,
            'emits_story_beat': self.emits_story_beat,
            'timeout_seconds': self.timeout_seconds,
            'use_shell': self.use_shell,
        }
        state.update(vars(self))
        return state

    def _has_class_level_handle(self) -> bool:
        return (
            inspect.isfunction(getattr(type(self), 'handle', None))
            and 'handle' not in self.__dict__
        )

    def get_parameters_intel_class(self) -> type[BaseIntel]:
        intel_class = self._handle_signature_intel_class

        if intel_class is not None:
            return intel_class

        cls = type(self)
        if self._has_class_level_handle():
            with _TOOL_CACHE_LOCK:
                intel_class = _CLASS_PARAMETERS_INTEL_CACHE.get(cls)
                if intel_class is None:
                    intel_class = IntelFactory.callable_signature_to_intel_class(self.handle)
                    _CLASS_PARAMETERS_INTEL_CACHE[cls] = intel_class
        else:
            intel_class = IntelFactory.callable_signature_to_intel_class(self.handle)

        self._handle_signature_intel_class = intel_class
        return intel_class

    @abstractmethod
    def handle(self, *args: Any, **kwargs: Any) -> str | BaseIntel | ToolResult:
        """Execute the tool for the given keyword arguments.

        Dynamic seam at the base contract: subclasses override this with typed
        named parameters, so the abstract signature cannot name their argument
        types; the signature becomes the tool's parameter schema and the
        validated arguments arrive as keyword arguments.
        """
        message = f'"{self.__class__.__name__}" does not implement a "handle" method.'
        raise NotImplementedError(message)

    def action_output(self, **_kwargs: Any) -> str | None:
        """Optional per-call detail shown next to `action_label` while the tool runs.

        Subclasses may override this to return the specifics of the current
        call (for example, 'src/foo.py lines 1-10') so UIs can show exactly
        what the tool is doing. Validated arguments arrive as keyword
        arguments. The default returns None, meaning the label stands alone.
        """
        return None

    def to_function_dict(self) -> dict:
        if not self.name:
            message = (
                f'"{self.__class__.__name__}" does not have a "name" attribute, '
                f'every BaseTool subclass must define one.'
            )
            raise ToolUsageError(message)

        parameters_intel_class = self.get_parameters_intel_class()
        with _TOOL_CACHE_LOCK:
            parameters_schema = _PARAMETERS_SCHEMA_CACHE.get(parameters_intel_class)
            if parameters_schema is None:
                parameters_schema = IntelFactory.intel_to_json_inc_ex_schema(parameters_intel_class)
                _PARAMETERS_SCHEMA_CACHE[parameters_intel_class] = parameters_schema

        return {
            'type': 'function',
            'function': {
                'name': self.name,
                'description': self.description,
                'parameters': copy.deepcopy(parameters_schema),
            },
        }

    @property
    def working_directory(self) -> Path:
        """Directory that subprocess commands run in; override per tool."""
        return Path.cwd()

    def run_subprocess(
        self,
        command: list[str] | str,
        timeout_seconds: int | None = None,
        use_shell: bool | None = None,
        stop_signal: StopSignal | None = None,
    ) -> str:
        """Run a command in `working_directory` and return its output as a string.

        A convenience around the module-level `run_subprocess` that applies this
        tool's `working_directory`, `timeout_seconds`, and `use_shell` settings.
        When `stop_signal` is given, the command is killed promptly if the user
        asks to stop the run.
        """
        resolved_timeout = timeout_seconds if timeout_seconds is not None else self.timeout_seconds
        resolved_use_shell = self.use_shell if use_shell is None else use_shell

        return run_subprocess(
            command=command,
            cwd=self.working_directory,
            timeout_seconds=resolved_timeout,
            use_shell=resolved_use_shell,
            stop_signal=stop_signal,
        )


ToolType = type[BaseTool] | BaseTool


def is_read_only_tool(tool: object) -> bool:
    """Return whether a tool class or instance neither mutates state nor affects the system."""
    tool_class = tool if isinstance(tool, type) else type(tool)
    can_mutate = bool(getattr(tool_class, 'can_mutate_state', True))
    can_affect_system = bool(getattr(tool_class, 'can_affect_system', True))
    is_dangerous = bool(getattr(tool_class, 'is_dangerous', False))
    return not can_mutate and not can_affect_system and not is_dangerous


def to_tool_instances(tools: list[ToolType] | None) -> list[BaseTool]:
    """Normalize tool classes and instances into a list of instances.

    Accepts subclasses of BaseTool, instances of BaseTool, or a mix of
    both, so callers can pass tools the same way they pass Bot subclasses.
    """
    return [tool() if isinstance(tool, type) else tool for tool in tools or []]
