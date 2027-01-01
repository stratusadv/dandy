import json
import os
from pathlib import Path
from unittest import mock

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import (
    AGENT_ROLES,
    ConnectionInfo,
    ConnectionStatus,
    LlmConfigValues,
    sanitize_agent_config_overrides,
)
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository
from dandy_ide.shared.dandy_settings import build_runtime_settings
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _StatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=30.0, processor_percent=15.0)


class _FakeConnectionMonitor:
    def __init__(self, info: ConnectionInfo) -> None:
        self.info = info

    def check(self, _project_root: str) -> ConnectionInfo:
        return self.info


class _RecordingLlmConfigRepo:
    def __init__(self) -> None:
        self.applied: list[tuple[str, dict[str, str | None]]] = []

    def load(self, _project_root: str) -> LlmConfigValues:
        return LlmConfigValues(host='https://api.example.com', api_key='sk-secret')

    def save(self, _values: LlmConfigValues) -> None:
        return None

    def apply_workspace_overrides(
        self, project_root: str, overrides: dict[str, str | None]
    ) -> None:
        self.applied.append((project_root, dict(overrides)))


def test_build_runtime_settings_merges_global_and_project_json_and_applies_workspace_overrides(
    tmp_path: Path,
) -> None:
    user_cfg = tmp_path / 'user_cfg'
    project = tmp_path / 'my_project'
    user_cfg.mkdir(parents=True)
    (project / '.dandy').mkdir(parents=True)

    (user_cfg / '.env').write_text(
        'AI_API_HOST=https://api.example.com\n'
        'AI_API_KEY=sk-top-secret\n'
        'LLM_DEFAULT_MODEL=old-env-default\n',
        encoding='utf-8',
    )
    (user_cfg / 'dandy.json').write_text(
        json.dumps(
            {
                'llm_configs': {
                    'DEFAULT': {
                        'host': '$AI_API_HOST',
                        'port': 443,
                        'api_key': '$AI_API_KEY',
                        'model': 'gpt-fast',
                    },
                    'QWEN_LOCAL': {'model': 'qwen3-coder'},
                    'VISION_PRO': {'model': 'gpt-vision'},
                },
                'agent_config': {
                    'CODING': 'DEFAULT',
                    'THINKING': 'DEFAULT',
                    'SIMPLE': 'DEFAULT',
                    'VISION': 'VISION_PRO',
                    'AUDIO': None,
                },
            }
        ),
        encoding='utf-8',
    )
    (project / '.dandy' / 'dandy.json').write_text(
        json.dumps({'llm_configs': {'PROJ_DEEP': {'model': 'o3-pro'}}}), encoding='utf-8'
    )

    with (
        mock.patch.dict(os.environ, {}, clear=True),
        mock.patch('dandy.shared.paths.DandyPaths.user_config_dir', return_value=user_cfg),
    ):
        runtime = build_runtime_settings(
            base_path=project,
            agent_config_overrides={
                'CODING': 'QWEN_LOCAL',
                'THINKING': 'PROJ_DEEP',
                'VISION': None,
                'SIMPLE': 'DELETED_CONFIG',
            },
        )

    assert set(runtime['LLM_CONFIGS']) == {'DEFAULT', 'QWEN_LOCAL', 'VISION_PRO', 'PROJ_DEEP'}
    assert runtime['LLM_CONFIGS']['DEFAULT']['API_KEY'] == 'sk-top-secret'
    assert runtime['AGENT_CONFIG']['CODING'] == 'QWEN_LOCAL'
    assert runtime['AGENT_CONFIG']['THINKING'] == 'PROJ_DEEP'
    # Explicit None disables Vision even though global dandy.json enabled VISION_PRO.
    assert runtime['AGENT_CONFIG']['VISION'] is None
    # Deleted config name falls back gracefully to config default.
    assert runtime['AGENT_CONFIG']['SIMPLE'] == 'DEFAULT'


def test_sanitize_agent_config_overrides_blocks_credentials_and_invalid_values() -> None:
    cleaned = sanitize_agent_config_overrides(
        {
            'coding': 'qwen_local',
            'vision': None,
            'audio': None,
            'simple': None,  # cannot disable required role
            'thinking': 'sk-live-secret with spaces',
            'API_KEY': 'sk-should-never-pass',
            'HOST': 'https://evil.example.com',
        }
    )
    assert cleaned == {'CODING': 'QWEN_LOCAL', 'VISION': None, 'AUDIO': None}


def test_workspace_persists_only_symbolic_role_overrides_never_credentials(tmp_path: Path) -> None:
    project_a = tmp_path / 'proj_a'
    project_b = tmp_path / 'proj_b'
    project_a.mkdir()
    project_b.mkdir()
    db_path = tmp_path / 'workspace.db'
    state_repo = SqliteStateRepository(db_path)

    info = ConnectionInfo(
        status=ConnectionStatus.CONNECTED,
        provider='api.example.com',
        host='https://api.example.com',
        available_configs=(
            ('DEFAULT', 'gpt-fast'),
            ('QWEN_LOCAL', 'qwen3-coder'),
            ('VISION_PRO', 'gpt-vision'),
        ),
        default_agent_config=(
            ('CODING', 'DEFAULT'),
            ('THINKING', 'DEFAULT'),
            ('SIMPLE', 'DEFAULT'),
            ('VISION', 'VISION_PRO'),
            ('AUDIO', None),
        ),
        config_sources=('~/.config/dandy/dandy.json',),
    )
    llm_repo = _RecordingLlmConfigRepo()

    service = IdeService(
        project_root=project_a,
        stats_repository=_StatsRepo(),
        tree_repository=StubFileTreeRepository(),
        document_repository=StubDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
        connection_monitor=_FakeConnectionMonitor(info),
        state_repository=state_repo,
        llm_config_repository=llm_repo,
    )

    assert service.set_workspace_role_config('CODING', 'QWEN_LOCAL') is True
    assert service.set_workspace_role_config('VISION', None) is True
    assert service.set_workspace_role_config('CODING', None) is False
    assert service.effective_role_assignment('CODING') == ('QWEN_LOCAL', True, 'qwen3-coder')
    assert service.effective_role_assignment('VISION') == (None, True, '')
    assert service.effective_role_assignment('SIMPLE') == ('DEFAULT', False, 'gpt-fast')

    # Verify persisted SQLite state contains ONLY symbolic overrides and zero credentials/models.
    persisted = state_repo.load()
    raw_dump = json.dumps(persisted)
    assert 'sk-secret' not in raw_dump
    assert 'api.example.com' not in raw_dump
    assert 'qwen3-coder' not in raw_dump
    assert persisted['projects'][str(project_a)]['agent_config_overrides'] == {
        'CODING': 'QWEN_LOCAL',
        'VISION': None,
    }

    # Re-opening project A restores overrides; switching to project B starts clean.
    reopened = IdeService(
        project_root=project_a,
        stats_repository=_StatsRepo(),
        tree_repository=StubFileTreeRepository(),
        document_repository=StubDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
        connection_monitor=_FakeConnectionMonitor(info),
        state_repository=state_repo,
        llm_config_repository=llm_repo,
    )
    assert reopened.workspace.agent_config_overrides == {'CODING': 'QWEN_LOCAL', 'VISION': None}
    assert llm_repo.applied[-1] == (str(project_a), {'CODING': 'QWEN_LOCAL', 'VISION': None})

    reopened.switch_project(str(project_b))
    assert reopened.workspace.agent_config_overrides == {}
    assert llm_repo.applied[-1] == (str(project_b), {})

    # Reset clears all workspace overrides.
    reopened.set_workspace_role_config('AUDIO', 'DEFAULT')
    assert reopened.reset_workspace_role_configs() is True
    assert reopened.workspace.agent_config_overrides == {}
    assert len(AGENT_ROLES) == 5


def test_connection_dropdown_click_routing_selects_disables_and_resets_roles(
    tmp_path: Path,
) -> None:
    import pygame

    from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
    from dandy_ide.presentation.input_routing.outcome import HandledClick
    from dandy_ide.presentation.input_routing.top_bar import handle_click

    pygame.init()
    project = tmp_path / 'click_proj'
    project.mkdir()
    info = ConnectionInfo(
        status=ConnectionStatus.CONNECTED,
        provider='api.example.com',
        host='https://api.example.com',
        available_configs=(
            ('DEFAULT', 'gpt-fast'),
            ('QWEN_LOCAL', 'qwen3-coder'),
            ('VISION_PRO', 'gpt-vision'),
        ),
        default_agent_config=(
            ('CODING', 'DEFAULT'),
            ('THINKING', 'DEFAULT'),
            ('SIMPLE', 'DEFAULT'),
            ('VISION', 'VISION_PRO'),
            ('AUDIO', None),
        ),
        config_sources=('~/.config/dandy/dandy.json',),
    )
    service = IdeService(
        project_root=project,
        stats_repository=_StatsRepo(),
        tree_repository=StubFileTreeRepository(),
        document_repository=StubDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
        connection_monitor=_FakeConnectionMonitor(info),
        llm_config_repository=_RecordingLlmConfigRepo(),
    )
    service.workspace.connection_dropdown_open = True
    service.workspace.connection_editing = False

    def _layout():
        return layout((1440, 900), service)

    def _cd():
        cd = _layout()['connection_dropdown']
        assert cd is not None
        return cd

    def _click(pos: tuple[int, int]) -> bool:
        outcome = handle_click(pos, _layout(), service)
        return isinstance(outcome, HandledClick)

    # 1. Click CODING role row to expand picker
    coding_row = dict(_cd()['role_rows'])['CODING']
    assert _click(coding_row.center) is True
    assert service.workspace.connection_role_picker == 'CODING'

    # 2. Click QWEN_LOCAL option
    qwen_opt = next(
        r
        for role, val, is_def, r in _cd()['role_options']
        if role == 'CODING' and val == 'QWEN_LOCAL' and not is_def
    )
    assert _click(qwen_opt.center) is True
    assert service.workspace.agent_config_overrides == {'CODING': 'QWEN_LOCAL'}
    assert service.workspace.connection_role_picker is None

    # 3. Expand VISION and click None / Disabled
    vision_row = dict(_cd()['role_rows'])['VISION']
    assert _click(vision_row.center) is True
    disable_opt = next(
        r
        for role, val, is_def, r in _cd()['role_options']
        if role == 'VISION' and val is None and not is_def
    )
    assert _click(disable_opt.center) is True
    assert service.workspace.agent_config_overrides == {'CODING': 'QWEN_LOCAL', 'VISION': None}

    # 4. Expand CODING and click Use Config Default
    coding_row = dict(_cd()['role_rows'])['CODING']
    assert _click(coding_row.center) is True
    default_opt = next(
        r for role, _val, is_def, r in _cd()['role_options'] if role == 'CODING' and is_def
    )
    assert _click(default_opt.center) is True
    assert service.workspace.agent_config_overrides == {'VISION': None}

    # 5. Click Reset button to clear remaining overrides
    reset_btn = _cd()['reset_roles']
    assert reset_btn is not None
    assert _click(reset_btn.center) is True
    assert service.workspace.agent_config_overrides == {}


def test_connection_monitor_probes_all_configured_endpoints_independently(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor

    user_cfg = tmp_path / 'user_cfg'
    project = tmp_path / 'multi_host_proj'
    user_cfg.mkdir(parents=True)
    project.mkdir(parents=True)

    (user_cfg / 'dandy.json').write_text(
        json.dumps(
            {
                'llm_configs': {
                    'DEFAULT': {
                        'host': 'https://primary.example.com',
                        'port': 443,
                        'api_key': 'sk-primary',
                        'model': 'm-primary',
                    },
                    'THINKING': {'model': 'm-think'},
                    'SECONDARY': {
                        'host': 'https://secondary.example.net/v1',
                        'port': 443,
                        'api_key': 'sk-secondary',
                        'model': 'm-secondary',
                    },
                }
            }
        ),
        encoding='utf-8',
    )

    monitor = DefaultConnectionMonitor(probe_network=True)

    def _fake_reachable(host: str, explicit_port: int | None = None) -> bool:
        return 'primary.example.com' in host

    with (
        mock.patch.dict(os.environ, {}, clear=True),
        mock.patch('dandy.shared.paths.DandyPaths.user_config_dir', return_value=user_cfg),
        mock.patch.object(DefaultConnectionMonitor, '_is_reachable', side_effect=_fake_reachable),
    ):
        info = monitor.check(str(project))

    assert info.status == ConnectionStatus.CONNECTED
    assert info.label == 'LLM Connected (1/2 hosts)'
    assert len(info.endpoints) == 2
    assert info.endpoints[0].provider == 'primary.example.com'
    assert info.endpoints[0].status == ConnectionStatus.CONNECTED
    assert info.endpoints[0].config_names == ('DEFAULT', 'THINKING')
    assert info.endpoints[1].provider == 'secondary.example.net'
    assert info.endpoints[1].status == ConnectionStatus.DISCONNECTED
    assert info.endpoints[1].detail == 'Unreachable'
    assert info.endpoints[1].config_names == ('SECONDARY',)
