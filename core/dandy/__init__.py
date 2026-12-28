import importlib
from typing import TYPE_CHECKING, Any

from dandy.shared.constants import __VERSION__

if TYPE_CHECKING:
    from dandy.application.agent.agent import Agent
    from dandy.application.bot.bot import Bot
    from dandy.application.decision.decision import Decision
    from dandy.domain.intel.intel import BaseIntel, BaseListIntel, DefaultIntel
    from dandy.domain.message.history import MessageHistory
    from dandy.domain.prompt.prompt import Prompt
    from dandy.domain.request.options import LlmOptions
    from dandy.domain.skill.skill import BaseSkill
    from dandy.domain.tool.policy import ToolPolicy
    from dandy.domain.tool.tool import BaseTool
    from dandy.infrastructure.cache.key import generate_cache_key
    from dandy.infrastructure.cache.memory.cache import MemoryCache
    from dandy.infrastructure.cache.memory.decorators import cache_to_memory
    from dandy.infrastructure.cache.sqlite.cache import SqliteCache
    from dandy.infrastructure.cache.sqlite.decorators import cache_to_sqlite
    from dandy.infrastructure.future.future import AsyncFuture, shutdown_futures
    from dandy.infrastructure.future.process import process_to_future
    from dandy.infrastructure.llm.config import LlmConfig
    from dandy.infrastructure.recorder.decorators import (
        recorder_to_html_file,
        recorder_to_json_file,
        recorder_to_markdown_file,
    )
    from dandy.infrastructure.recorder.recorder import Recorder
    from dandy.infrastructure.recorder.usage import EventUsage, extract_event_usage
    from dandy.shared.cancellation import CancellationToken, cancellation_scope
    from dandy.shared.context import ProjectContext, project_context_scope
    from dandy.shared.exceptions import (
        DandyConfigurationError,
        DandyError,
        DandyExternalError,
        DandyFlowError,
        DandyUsageError,
    )
    from dandy.shared.hashing import HashMixin
    from dandy.shared.prompt_cache import prompt_cache_key
    from dandy.shared.settings import (
        RuntimeConfigSummary,
        configure_settings,
        inspect_runtime_config,
    )

_PUBLIC_EXPORTS: dict[str, tuple[str, str]] = {
    'Agent': ('dandy.application.agent.agent', 'Agent'),
    'AsyncFuture': ('dandy.infrastructure.future.future', 'AsyncFuture'),
    'BaseIntel': ('dandy.domain.intel.intel', 'BaseIntel'),
    'BaseListIntel': ('dandy.domain.intel.intel', 'BaseListIntel'),
    'BaseSkill': ('dandy.domain.skill.skill', 'BaseSkill'),
    'BaseTool': ('dandy.domain.tool.tool', 'BaseTool'),
    'Bot': ('dandy.application.bot.bot', 'Bot'),
    'CancellationToken': ('dandy.shared.cancellation', 'CancellationToken'),
    'DandyConfigurationError': ('dandy.shared.exceptions', 'DandyConfigurationError'),
    'DandyError': ('dandy.shared.exceptions', 'DandyError'),
    'DandyExternalError': ('dandy.shared.exceptions', 'DandyExternalError'),
    'DandyFlowError': ('dandy.shared.exceptions', 'DandyFlowError'),
    'DandyUsageError': ('dandy.shared.exceptions', 'DandyUsageError'),
    'Decision': ('dandy.application.decision.decision', 'Decision'),
    'DefaultIntel': ('dandy.domain.intel.intel', 'DefaultIntel'),
    'EventUsage': ('dandy.infrastructure.recorder.usage', 'EventUsage'),
    'HashMixin': ('dandy.shared.hashing', 'HashMixin'),
    'LlmConfig': ('dandy.infrastructure.llm.config', 'LlmConfig'),
    'LlmOptions': ('dandy.domain.request.options', 'LlmOptions'),
    'MemoryCache': ('dandy.infrastructure.cache.memory.cache', 'MemoryCache'),
    'MessageHistory': ('dandy.domain.message.history', 'MessageHistory'),
    'ProjectContext': ('dandy.shared.context', 'ProjectContext'),
    'Prompt': ('dandy.domain.prompt.prompt', 'Prompt'),
    'Recorder': ('dandy.infrastructure.recorder.recorder', 'Recorder'),
    'RuntimeConfigSummary': ('dandy.shared.settings', 'RuntimeConfigSummary'),
    'SqliteCache': ('dandy.infrastructure.cache.sqlite.cache', 'SqliteCache'),
    'ToolPolicy': ('dandy.domain.tool.policy', 'ToolPolicy'),
    'cache_to_memory': ('dandy.infrastructure.cache.memory.decorators', 'cache_to_memory'),
    'cache_to_sqlite': ('dandy.infrastructure.cache.sqlite.decorators', 'cache_to_sqlite'),
    'cancellation_scope': ('dandy.shared.cancellation', 'cancellation_scope'),
    'configure_settings': ('dandy.shared.settings', 'configure_settings'),
    'extract_event_usage': ('dandy.infrastructure.recorder.usage', 'extract_event_usage'),
    'generate_cache_key': ('dandy.infrastructure.cache.key', 'generate_cache_key'),
    'inspect_runtime_config': ('dandy.shared.settings', 'inspect_runtime_config'),
    'process_to_future': ('dandy.infrastructure.future.process', 'process_to_future'),
    'project_context_scope': ('dandy.shared.context', 'project_context_scope'),
    'prompt_cache_key': ('dandy.shared.prompt_cache', 'prompt_cache_key'),
    'recorder_to_html_file': ('dandy.infrastructure.recorder.decorators', 'recorder_to_html_file'),
    'recorder_to_json_file': ('dandy.infrastructure.recorder.decorators', 'recorder_to_json_file'),
    'recorder_to_markdown_file': (
        'dandy.infrastructure.recorder.decorators',
        'recorder_to_markdown_file',
    ),
    'shutdown_futures': ('dandy.infrastructure.future.future', 'shutdown_futures'),
}

__all__ = [
    'Agent',
    'AsyncFuture',
    'BaseIntel',
    'BaseListIntel',
    'BaseSkill',
    'BaseTool',
    'Bot',
    'CancellationToken',
    'Dandy',
    'DandyConfigurationError',
    'DandyError',
    'DandyExternalError',
    'DandyFlowError',
    'DandyUsageError',
    'Decision',
    'DefaultIntel',
    'EventUsage',
    'HashMixin',
    'LlmConfig',
    'LlmOptions',
    'MemoryCache',
    'MessageHistory',
    'ProjectContext',
    'Prompt',
    'Recorder',
    'RuntimeConfigSummary',
    'SqliteCache',
    'ToolPolicy',
    'cache_to_memory',
    'cache_to_sqlite',
    'cancellation_scope',
    'configure_settings',
    'extract_event_usage',
    'generate_cache_key',
    'inspect_runtime_config',
    'process_to_future',
    'project_context_scope',
    'prompt_cache_key',
    'recorder_to_html_file',
    'recorder_to_json_file',
    'recorder_to_markdown_file',
    'shutdown_futures',
]

__version__ = __VERSION__


def _resolve_export(name: str) -> Any:
    target = _PUBLIC_EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attr_name = target
    value = getattr(importlib.import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __getattr__(name: str) -> Any:
    return _resolve_export(name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


class _DandyNamespaceMeta(type):
    def __getattr__(cls, name: str) -> Any:
        if name in _PUBLIC_EXPORTS:
            value = globals().get(name)
            if value is None:
                value = _resolve_export(name)
            setattr(cls, name, value)
            return value
        raise AttributeError(name)

    def __dir__(cls) -> list[str]:
        return sorted(set(super().__dir__()) | set(_PUBLIC_EXPORTS))


class Dandy(metaclass=_DandyNamespaceMeta):
    """The public Dandy API as a single namespace.

    Every public object is reachable as an attribute of this class, and it is
    the identical object the flat import gives (``Dandy.Bot`` is
    ``dandy.Bot`` — nothing is wrapped or re-created). ``from dandy import
    Dandy`` is a one-import entry point with full discoverability:
    ``Dandy.<tab>`` lists the whole API.
    """

    if TYPE_CHECKING:
        Agent = Agent
        AsyncFuture = AsyncFuture
        BaseIntel = BaseIntel
        BaseListIntel = BaseListIntel
        BaseSkill = BaseSkill
        BaseTool = BaseTool
        Bot = Bot
        CancellationToken = CancellationToken
        DandyConfigurationError = DandyConfigurationError
        DandyError = DandyError
        DandyExternalError = DandyExternalError
        DandyFlowError = DandyFlowError
        DandyUsageError = DandyUsageError
        Decision = Decision
        DefaultIntel = DefaultIntel
        EventUsage = EventUsage
        HashMixin = HashMixin
        LlmConfig = LlmConfig
        LlmOptions = LlmOptions
        MemoryCache = MemoryCache
        MessageHistory = MessageHistory
        ProjectContext = ProjectContext
        Prompt = Prompt
        Recorder = Recorder
        RuntimeConfigSummary = RuntimeConfigSummary
        SqliteCache = SqliteCache
        ToolPolicy = ToolPolicy
        cache_to_memory = cache_to_memory
        cache_to_sqlite = cache_to_sqlite
        cancellation_scope = cancellation_scope
        configure_settings = configure_settings
        extract_event_usage = extract_event_usage
        generate_cache_key = generate_cache_key
        inspect_runtime_config = inspect_runtime_config
        process_to_future = process_to_future
        project_context_scope = project_context_scope
        prompt_cache_key = prompt_cache_key
        recorder_to_html_file = recorder_to_html_file
        recorder_to_json_file = recorder_to_json_file
        recorder_to_markdown_file = recorder_to_markdown_file
        shutdown_futures = shutdown_futures
