import socket
from pathlib import Path
from urllib.parse import urlparse

from dandy.shared.settings.inspect import inspect_runtime_config
from dandy_ide.domain.agent import ConnectionInfo, ConnectionStatus, EndpointConnection
from dandy_ide.domain.repositories import SkillRepository
from dandy_ide.infrastructure.skill_discovery import DiskSkillRepository

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = REPOSITORY_ROOT.parent


def _monorepo_extra_env_paths() -> tuple[Path, ...]:
    pyproject = WORKSPACE_ROOT / 'pyproject.toml'
    try:
        if pyproject.is_file() and '[tool.uv.workspace]' in pyproject.read_text(encoding='utf-8'):
            return (REPOSITORY_ROOT / 'development.env', WORKSPACE_ROOT / 'development.env')
    except OSError:
        pass
    return ()


EXTRA_ENV_PATHS: tuple[Path, ...] = _monorepo_extra_env_paths()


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

        endpoint_statuses: list[EndpointConnection] = []
        for ep in summary.endpoints:
            if not ep.host:
                endpoint_statuses.append(
                    EndpointConnection(
                        provider=ep.provider,
                        host='(unset)',
                        status=ConnectionStatus.DISCONNECTED,
                        config_names=ep.config_names,
                        detail='Missing host',
                    )
                )
            elif not ep.api_key_configured:
                endpoint_statuses.append(
                    EndpointConnection(
                        provider=ep.provider,
                        host=ep.host,
                        status=ConnectionStatus.DISCONNECTED,
                        config_names=ep.config_names,
                        detail='No API key',
                    )
                )
            else:
                reachable = self._is_reachable(ep.host, ep.port) if self._probe_network else True
                endpoint_statuses.append(
                    EndpointConnection(
                        provider=ep.provider,
                        host=ep.host,
                        status=(
                            ConnectionStatus.CONNECTED
                            if reachable
                            else ConnectionStatus.DISCONNECTED
                        ),
                        config_names=ep.config_names,
                        detail='Connected' if reachable else 'Unreachable',
                    )
                )

        endpoints = tuple(endpoint_statuses)

        if not summary.is_configured and not any(
            ep.status == ConnectionStatus.CONNECTED for ep in endpoints
        ):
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
                available_configs=summary.available_configs,
                default_agent_config=summary.agent_config,
                config_sources=summary.config_sources,
                endpoints=endpoints,
            )

        if endpoints:
            connected_count = sum(1 for ep in endpoints if ep.status == ConnectionStatus.CONNECTED)
            if connected_count > 0:
                if len(endpoints) == 1:
                    detail = 'Connected to LLM service'
                    provider = endpoints[0].provider
                elif connected_count == len(endpoints):
                    detail = f'All {len(endpoints)} connections reachable'
                    provider = f'{len(endpoints)} hosts'
                else:
                    detail = f'{connected_count} of {len(endpoints)} connections reachable'
                    provider = f'{connected_count}/{len(endpoints)} hosts'
                return ConnectionInfo(
                    status=ConnectionStatus.CONNECTED,
                    provider=provider,
                    host=summary.host,
                    models=summary.models,
                    skills=skills,
                    mcp_servers=mcp_servers,
                    detail=detail,
                    available_configs=summary.available_configs,
                    default_agent_config=summary.agent_config,
                    config_sources=summary.config_sources,
                    endpoints=endpoints,
                )
            return ConnectionInfo(
                status=ConnectionStatus.DISCONNECTED,
                provider=summary.provider,
                host=summary.host,
                models=summary.models,
                skills=skills,
                mcp_servers=mcp_servers,
                detail=f'Cannot reach {summary.host}',
                available_configs=summary.available_configs,
                default_agent_config=summary.agent_config,
                config_sources=summary.config_sources,
                endpoints=endpoints,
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
                available_configs=summary.available_configs,
                default_agent_config=summary.agent_config,
                config_sources=summary.config_sources,
                endpoints=endpoints,
            )
        return ConnectionInfo(
            status=ConnectionStatus.DISCONNECTED,
            provider=summary.provider,
            host=summary.host,
            models=summary.models,
            skills=skills,
            mcp_servers=mcp_servers,
            detail=f'Cannot reach {summary.host}',
            available_configs=summary.available_configs,
            default_agent_config=summary.agent_config,
            config_sources=summary.config_sources,
            endpoints=endpoints,
        )

    @staticmethod
    def _is_reachable(host: str, explicit_port: int | None = None) -> bool:
        parsed = urlparse(host if '://' in host else f'https://{host}')
        hostname = parsed.hostname
        port = explicit_port or parsed.port or (443 if parsed.scheme == 'https' else 80)
        if not hostname:
            return False
        try:
            with socket.create_connection((hostname, port), timeout=1.0):
                return True
        except OSError:
            return False
