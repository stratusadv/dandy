import socket
from pathlib import Path
from urllib.parse import urlparse

from dandy.shared.settings.inspect import inspect_runtime_config
from dandy_ide.domain.agent import ConnectionInfo, ConnectionStatus
from dandy_ide.domain.repositories import SkillRepository
from dandy_ide.infrastructure.skill_discovery import DiskSkillRepository

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = REPOSITORY_ROOT.parent
EXTRA_ENV_PATHS: tuple[Path, ...] = (
    REPOSITORY_ROOT / 'development.env',
    WORKSPACE_ROOT / 'development.env',
)


def _effective_env(project_root: str) -> dict[str, str]:
    return inspect_runtime_config(project_root, extra_env_paths=EXTRA_ENV_PATHS).effective_env


class DefaultConnectionMonitor:
    def __init__(
        self, skill_repository: SkillRepository | None = None, probe_network: bool = False
    ) -> None:
        self._skills = skill_repository if skill_repository is not None else DiskSkillRepository()
        self._probe_network = probe_network

    def check(self, project_root: str) -> ConnectionInfo:
        skills = self._skills.list_skills(project_root)
        summary = inspect_runtime_config(project_root, extra_env_paths=EXTRA_ENV_PATHS)
        mcp_servers = tuple(dict.fromkeys(('dandy-ide mcp (stdio)', *summary.mcp_servers)))

        if not summary.is_configured:
            return ConnectionInfo(
                status=ConnectionStatus.DISCONNECTED,
                provider=summary.provider,
                host=summary.host or '(unset)',
                models=summary.models,
                skills=skills,
                mcp_servers=mcp_servers,
                detail=(
                    'Missing AI_API_HOST / AI_API_KEY '
                    '(set env vars, ~/.config/dandy/.env, or ~/.config/dandy/dandy.json)'
                ),
            )

        reachable = self._is_reachable(summary.host) if self._probe_network else True
        if reachable:
            return ConnectionInfo(
                status=ConnectionStatus.CONNECTED,
                provider=summary.provider,
                host=summary.host,
                models=summary.models,
                skills=skills,
                mcp_servers=mcp_servers,
                detail='Connected to LLM service',
            )
        return ConnectionInfo(
            status=ConnectionStatus.DISCONNECTED,
            provider=summary.provider,
            host=summary.host,
            models=summary.models,
            skills=skills,
            mcp_servers=mcp_servers,
            detail=f'Cannot reach {summary.host}',
        )

    @staticmethod
    def _is_reachable(host: str) -> bool:
        parsed = urlparse(host if '://' in host else f'https://{host}')
        hostname = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
        if not hostname:
            return False
        try:
            with socket.create_connection((hostname, port), timeout=1.0):
                return True
        except OSError:
            return False
