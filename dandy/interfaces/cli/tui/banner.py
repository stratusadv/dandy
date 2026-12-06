from collections.abc import Sequence
from pathlib import Path

from dandy.application.agent.session_store import SessionStore
from dandy.application.mcp.service import McpService
from dandy.application.skill.loader import load_cli_skills
from dandy.domain.mcp.intel import McpServerSummaryIntel
from dandy.domain.skill.skill import BaseSkill
from dandy.infrastructure.llm.config import LlmConfig
from dandy.shared.constants import __VERSION__, AGENTS_MD_FILE_NAME
from dandy.shared.settings.load import get_cli_llm_config


def format_verbose_duration(seconds: float) -> str:
    """Humanize an elapsed duration for the completion sentence."""
    seconds = max(0.0, seconds)

    if seconds < 60:
        return f'{seconds:.1f} seconds'

    total_seconds = round(seconds)
    minutes, secs = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)

    parts: list[str] = []

    if hours:
        parts.append(f'{hours} hour{"s" if hours != 1 else ""}')

    if minutes:
        parts.append(f'{minutes} minute{"s" if minutes != 1 else ""}')

    if secs:
        parts.append(f'{secs} second{"s" if secs != 1 else ""}')

    return ''.join(parts) if len(parts) == 1 else ' and '.join(parts)


def version_banner_line(webview_url: str | None = None) -> str:
    """The welcome banner Version line, with the live Webview URL when running."""
    if webview_url:
        return f'{__VERSION__} · Webview {webview_url}'

    return __VERSION__


def agents_md_banner_line(project_base_path: Path) -> str:
    """The welcome banner line summarizing the project's AGENTS.md."""
    agents_md_path = Path(project_base_path, AGENTS_MD_FILE_NAME)

    if not agents_md_path.is_file():
        return 'not found - run /init to create one'

    size_bytes = agents_md_path.stat().st_size

    if size_bytes >= 1024:
        return f'found ({size_bytes / 1024:.1f} KB) - loaded into the agent system prompt'

    return f'found ({size_bytes} bytes) - loaded into the agent system prompt'


def agents_md_status(project_base_path: Path) -> str:
    """The short AGENTS.md status shown on the welcome Project Dir line."""
    if Path(project_base_path, AGENTS_MD_FILE_NAME).is_file():
        return 'AGENTS.md Found'

    return 'AGENTS.md Missing'


def config_banner_line() -> str:
    """The welcome banner Config line: config + model and settings source file."""
    config_name = get_cli_llm_config('CODING')
    model = LlmConfig(config_name).model

    return f'{config_name} ({model}) [{settings_source_path()}]'


def project_dir_banner_line(project_base_path: Path) -> str:
    """The welcome banner Project Dir line: path and AGENTS.md status."""
    return f'{project_base_path} · {agents_md_status(project_base_path)}'


def settings_source_path() -> str:
    """The settings file path for the welcome banner.

    The `dandy.json` fallback file when settings loaded from JSON, the user
    settings module's file path when one resolves, or the module name alone
    when the module has no path (for example, `tests.dandy_settings`).
    """
    from dandy.shared.settings import settings  # noqa: PLC0415

    if settings._json_settings_path is not None:
        return str(settings._json_settings_path)

    user_settings = settings._user_settings

    if user_settings is not None:
        file_path = getattr(user_settings, '__file__', None)
        if file_path:
            return str(file_path)

        module_name = getattr(user_settings, '__name__', None)

        if module_name:
            return f'{module_name} module'

    return settings._settings_module_name or 'settings'


def session_banner_line(store: SessionStore) -> str:
    """The welcome banner line summarizing the project's saved sessions."""
    sessions = store.list_sessions()

    if not sessions:
        return 'none yet - the first turn is saved automatically'

    return f'{len(sessions)} saved, latest: {sessions[0].name} - resume with /r'


SKILL_BANNER_NAME_LIMIT = 20

MCP_BANNER_NAME_LIMIT = 20


def _skill_names(skills: list[BaseSkill]) -> str:
    """Up to 20 skill names, with `...` when the list is longer."""
    listed = [skill.name for skill in skills[:SKILL_BANNER_NAME_LIMIT]]
    extra = len(skills) - len(listed)
    return ', '.join(listed) + ('...' if extra else '')


def _server_names(summaries: list[McpServerSummaryIntel]) -> str:
    """Up to 20 server names, with `...` when the list is longer."""
    listed = [summary.name for summary in summaries[:MCP_BANNER_NAME_LIMIT]]
    extra = len(summaries) - len(listed)

    return ', '.join(listed) + ('...' if extra else '')


def skills_banner_line(project_base_path: Path, skills: Sequence[BaseSkill] | None = None) -> str:
    """The welcome banner line summarizing the skills loaded for the agent."""
    if skills is None:
        loaded_skills, _issues = load_cli_skills(project_base_path)
    else:
        loaded_skills = list(skills)

    if not loaded_skills:
        return 'none found - drop SKILL.md folders in .dandy/skills/'

    return f'{len(loaded_skills)} loaded ({_skill_names(loaded_skills)})'


def mcp_banner_line(service: McpService | None) -> str | None:
    """The welcome banner line summarizing the configured MCP servers.

    Reads only the registry: what is configured is reportable without opening a
    connection, and a server that failed to connect is not a welcome-screen error
    (its reason surfaces from /mcp), so this never waits on a server.
    """
    if service is None:
        return None

    summaries = service.server_summaries()

    if not summaries:
        return None

    line = (
        f'{len(summaries)} configured ({_server_names(summaries)}) '
        '- activate with /mcp or ask me to use them'
    )
    connected = service.connected_names

    if connected:
        line = f'{line} · {len(connected)} connected'

    return line
