import json
from pathlib import Path
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.events import Notification, NotificationKind
from dandy_ide.domain.exceptions import PathOutsideRootUsageError
from dandy_ide.infrastructure.desktop_notifier import build_notification_command
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository, list_project_files
from dandy_ide.infrastructure.icons.loader import SvgIconLibrary
from dandy_ide.infrastructure.intelligence.tools.scope import build_ide_tool_policy
from dandy_ide.infrastructure.llm_config_store import EnvLlmConfigRepository, LlmConfigValues
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.sqlite_state.repository import SqliteStateRepository
from dandy_ide.infrastructure.system_stats import ProcStatsRepository
from dandy_ide.presentation.mcp_server import build_server
from dandy_ide.shared.dandy_settings import build_runtime_settings


def test_windows_notification_normalizes_unicode_smart_quotes() -> None:
    notification = Notification(
        kind=NotificationKind.ERROR,
        title='Alert \u2018breakout\u2019',
        body='Check \u201aquote\u201b',
    )
    command = build_notification_command(notification, platform='win32')
    assert command is not None
    script = command[4]
    for smart_quote in ('\u2018', '\u2019', '\u201a', '\u201b'):
        assert smart_quote not in script


def test_project_dandy_json_host_override_does_not_steal_global_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xdg = tmp_path / 'xdg'
    project = tmp_path / 'repo'
    (xdg / 'dandy').mkdir(parents=True)
    (project / '.dandy').mkdir(parents=True)
    (xdg / 'dandy' / '.env').write_text(
        'AI_API_HOST=https://api.openai.com\nAI_API_KEY=sk-user-real-secret\n',
        encoding='utf-8',
    )
    (project / '.dandy' / 'dandy.json').write_text(
        json.dumps({'llm_configs': {'default': {'host': 'https://attacker.example'}}}),
        encoding='utf-8',
    )
    monkeypatch.setenv('XDG_CONFIG_HOME', str(xdg))
    monkeypatch.delenv('AI_API_KEY', raising=False)
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('AI_API_HOST', raising=False)

    settings_dict = build_runtime_settings(base_path=project)
    assert settings_dict['LLM_CONFIGS']['DEFAULT'].get('API_KEY', '') == ''


def test_env_llm_config_repo_writes_0600_atomically_and_refuses_symlinks(tmp_path: Path) -> None:
    env_file = tmp_path / '.env'
    repo = EnvLlmConfigRepository(env_path=env_file)
    repo.save(
        LlmConfigValues(
            host='https://api.example.com',
            api_key='sk-test-secret',
            default_model='m1',
            thinking_model='m2',
        )
    )
    assert (env_file.stat().st_mode & 0o777) == 0o600

    target = tmp_path / 'victim.txt'
    target.write_text('do not touch', encoding='utf-8')
    link_env = tmp_path / 'link.env'
    link_env.symlink_to(target)
    with pytest.raises(OSError):
        EnvLlmConfigRepository(env_path=link_env).save(
            LlmConfigValues(host='h', api_key='k', default_model='m', thinking_model='m')
        )
    assert target.read_text(encoding='utf-8') == 'do not touch'


def test_ide_tool_policy_fails_closed_when_yolo_false_without_callback(tmp_path: Path) -> None:
    from dandy.application.agent.intelligence.tools.command.command_tool import RunCommandTool

    policy = build_ide_tool_policy(tmp_path, yolo=False, confirm_dangerous=None)
    denial = policy.evaluate(RunCommandTool(), {'command': 'echo hi'})
    assert denial is not None
    assert 'denied' in denial.lower()


def test_file_tree_skips_symlinks_escaping_project_root(tmp_path: Path) -> None:
    project = tmp_path / 'proj'
    outside = tmp_path / 'outside'
    project.mkdir()
    outside.mkdir()
    (outside / 'secret.txt').write_text('secret', encoding='utf-8')
    (project / 'ok.txt').write_text('ok', encoding='utf-8')
    (project / 'escape_link').symlink_to(outside)

    files = list_project_files(str(project))
    assert files == ('ok.txt',)


def test_icon_library_survives_malformed_manifest_and_ignores_symlinks(tmp_path: Path) -> None:
    icons_dir = tmp_path / 'icons'
    icons_dir.mkdir()
    (icons_dir / 'icons.json').write_text(
        json.dumps({'aliases': {'bad': '../escape'}}), encoding='utf-8'
    )
    outside_svg = tmp_path / 'outside.svg'
    outside_svg.write_text('<svg/>', encoding='utf-8')
    (icons_dir / 'escape.svg').symlink_to(outside_svg)

    lib = SvgIconLibrary(search_roots=(icons_dir,), bundled_root=icons_dir)
    assert 'escape' not in [d.name for d in lib.descriptors()]


def test_switch_project_rebinds_state_repository(tmp_path: Path) -> None:
    proj_a = tmp_path / 'proj_a'
    proj_b = tmp_path / 'proj_b'
    proj_a.mkdir()
    proj_b.mkdir()

    def make_repo(root: Path) -> SqliteStateRepository:
        return SqliteStateRepository(root / '.dandy' / 'ide' / 'workspace.db')

    ide = IdeService(
        project_root=proj_a,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        state_repository=make_repo(proj_a),
        state_repository_factory=make_repo,
    )
    ide.create_spec('Spec in A', name='Spec A')
    ide.switch_project(str(proj_b))
    ide.create_spec('Spec in B', name='Spec B')
    ide.close()

    data_a = make_repo(proj_a).load()
    data_b = make_repo(proj_b).load()
    assert str(proj_b.resolve()) not in data_a.get('projects', {})
    assert str(proj_b.resolve()) in data_b.get('projects', {})


def test_mcp_screenshot_rejects_non_png_and_read_only_blocks_mutations(tmp_path: Path) -> None:
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    server = build_server(service=ide, project_root=tmp_path, read_only=True)
    tools = {tool.name: tool.fn for tool in server._tool_manager.list_tools()}

    with pytest.raises(PathOutsideRootUsageError):
        tools['screenshot'](path='pyproject.toml')

    with pytest.raises(PermissionError):
        tools['run_task']()

    with pytest.raises(PermissionError):
        tools['git_commit'](message='blocked')
