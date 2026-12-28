import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dandy_ide.infrastructure.intelligence.agent_runner import (
        DandyAgentRunner,
        normalize_session_name,
        sanitize_agent_history,
    )
    from dandy_ide.infrastructure.intelligence.bootstrap import (
        ensure_dandy_environment,
        refresh_dandy_settings,
    )
    from dandy_ide.infrastructure.intelligence.bot_runner import DandyBotRunner, extract_bot_result
    from dandy_ide.infrastructure.intelligence.tools.scope import (
        build_ide_tool_policy,
        is_read_only_tool,
    )
    from dandy_ide.infrastructure.intelligence.usage import DandyUsageMonitor

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'DandyAgentRunner': ('dandy_ide.infrastructure.intelligence.agent_runner', 'DandyAgentRunner'),
    'DandyBotRunner': ('dandy_ide.infrastructure.intelligence.bot_runner', 'DandyBotRunner'),
    'DandyUsageMonitor': ('dandy_ide.infrastructure.intelligence.usage', 'DandyUsageMonitor'),
    'build_ide_tool_policy': (
        'dandy_ide.infrastructure.intelligence.tools.scope',
        'build_ide_tool_policy',
    ),
    'ensure_dandy_environment': (
        'dandy_ide.infrastructure.intelligence.bootstrap',
        'ensure_dandy_environment',
    ),
    'extract_bot_result': (
        'dandy_ide.infrastructure.intelligence.bot_runner',
        'extract_bot_result',
    ),
    'is_read_only_tool': ('dandy_ide.infrastructure.intelligence.tools.scope', 'is_read_only_tool'),
    'normalize_session_name': (
        'dandy_ide.infrastructure.intelligence.agent_runner',
        'normalize_session_name',
    ),
    'refresh_dandy_settings': (
        'dandy_ide.infrastructure.intelligence.bootstrap',
        'refresh_dandy_settings',
    ),
    'sanitize_agent_history': (
        'dandy_ide.infrastructure.intelligence.agent_runner',
        'sanitize_agent_history',
    ),
}

__all__ = [
    'DandyAgentRunner',
    'DandyBotRunner',
    'DandyUsageMonitor',
    'build_ide_tool_policy',
    'ensure_dandy_environment',
    'extract_bot_result',
    'is_read_only_tool',
    'normalize_session_name',
    'refresh_dandy_settings',
    'sanitize_agent_history',
]


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attr_name = target
    value = getattr(importlib.import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
