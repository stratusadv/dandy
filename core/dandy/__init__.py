from dandy.application.agent.agent import Agent
from dandy.application.bot.bot import Bot
from dandy.application.decision.decision import Decision
from dandy.infrastructure.cache.memory.cache import MemoryCache
from dandy.infrastructure.cache.memory.decorators import cache_to_memory
from dandy.infrastructure.cache.sqlite.cache import SqliteCache
from dandy.infrastructure.cache.sqlite.decorators import cache_to_sqlite
from dandy.infrastructure.cache.key import generate_cache_key
from dandy.shared.cancellation import CancellationToken, cancellation_scope
from dandy.shared.constants import __VERSION__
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
from dandy.shared.settings import RuntimeConfigSummary, configure_settings, inspect_runtime_config
from dandy.infrastructure.future.future import AsyncFuture, shutdown_futures
from dandy.infrastructure.future.process import process_to_future
from dandy.domain.intel.intel import BaseIntel, BaseListIntel, DefaultIntel
from dandy.domain.message.history import MessageHistory
from dandy.domain.prompt.prompt import Prompt
from dandy.domain.request.options import LlmOptions
from dandy.infrastructure.llm.config import LlmConfig
from dandy.infrastructure.recorder.decorators import (
    recorder_to_html_file,
    recorder_to_json_file,
    recorder_to_markdown_file,
)
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.infrastructure.recorder.usage import EventUsage, extract_event_usage
from dandy.domain.tool.policy import ToolPolicy
from dandy.domain.tool.tool import BaseTool
from dandy.domain.skill.skill import BaseSkill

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


class Dandy:
    """The public Dandy API as a single namespace.

    Every public object is reachable as an attribute of this class, and it is
    the identical object the flat import gives (``Dandy.Bot`` is
    ``dandy.Bot`` — nothing is wrapped or re-created). ``from dandy import
    Dandy`` is a one-import entry point with full discoverability:
    ``Dandy.<tab>`` lists the whole API.
    """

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
