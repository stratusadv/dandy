from dandy.application.agent.agent import Agent
from dandy.application.bot.bot import Bot
from dandy.application.decision.decision import Decision
from dandy.infrastructure.cache.memory.cache import MemoryCache
from dandy.infrastructure.cache.memory.decorators import cache_to_memory
from dandy.infrastructure.cache.sqlite.cache import SqliteCache
from dandy.infrastructure.cache.sqlite.decorators import cache_to_sqlite
from dandy.infrastructure.cache.key import generate_cache_key
from dandy.shared.constants import __VERSION__
from dandy.shared.exceptions import (
    DandyConfigurationError,
    DandyError,
    DandyExternalError,
    DandyFlowError,
    DandyUsageError,
)
from dandy.shared.hashing import HashMixin
from dandy.shared.prompt_cache import prompt_cache_key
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
from dandy.domain.tool.tool import BaseTool
from dandy.domain.skill.skill import BaseSkill

__all__ = [
    'Agent',
    'BaseIntel',
    'BaseListIntel',
    'BaseSkill',
    'BaseTool',
    'Bot',
    'Dandy',
    'DandyConfigurationError',
    'DandyError',
    'DandyExternalError',
    'DandyFlowError',
    'DandyUsageError',
    'Decision',
    'DefaultIntel',
    'HashMixin',
    'LlmConfig',
    'LlmOptions',
    'MemoryCache',
    'MessageHistory',
    'Prompt',
    'Recorder',
    'SqliteCache',
    'cache_to_memory',
    'cache_to_sqlite',
    'generate_cache_key',
    'process_to_future',
    'prompt_cache_key',
    'recorder_to_html_file',
    'recorder_to_json_file',
    'recorder_to_markdown_file',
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
    BaseIntel = BaseIntel
    BaseListIntel = BaseListIntel
    BaseSkill = BaseSkill
    BaseTool = BaseTool
    Bot = Bot
    DandyConfigurationError = DandyConfigurationError
    DandyError = DandyError
    DandyExternalError = DandyExternalError
    DandyFlowError = DandyFlowError
    DandyUsageError = DandyUsageError
    Decision = Decision
    DefaultIntel = DefaultIntel
    HashMixin = HashMixin
    LlmConfig = LlmConfig
    LlmOptions = LlmOptions
    MemoryCache = MemoryCache
    MessageHistory = MessageHistory
    Prompt = Prompt
    Recorder = Recorder
    SqliteCache = SqliteCache
    cache_to_memory = cache_to_memory
    cache_to_sqlite = cache_to_sqlite
    generate_cache_key = generate_cache_key
    process_to_future = process_to_future
    prompt_cache_key = prompt_cache_key
    recorder_to_html_file = recorder_to_html_file
    recorder_to_json_file = recorder_to_json_file
    recorder_to_markdown_file = recorder_to_markdown_file
