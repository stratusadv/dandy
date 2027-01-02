import json
import subprocess
from pathlib import Path

import anyio
import pygame
import pytest
from mcp import Client

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult, GeneratedPlanDraft
from dandy_ide.domain.theme import DEFAULT_THEME
from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.image.repository import FileImageRepository
from dandy_ide.infrastructure.system.stats import ProcStatsRepository
from dandy_ide.presentation.mcp_server import build_server
from tests.fakes import StubAgentRunner, StubBotRunner

pytestmark = pytest.mark.anyio


class _FakeAgentRunner(StubAgentRunner):
    def __init__(self) -> None:
        super().__init__()
        self._runs: dict[str, AgentResult] = {}

    def start(
        self,
        prompt: str,
        working_directory: str = '',
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = 'full',
    ) -> str:
        run_id = f'run-{len(self._runs) + 1}'
        self._runs[run_id] = AgentResult(success=True, output='completed')
        return run_id

    def poll(self, run_id: str) -> AgentResult | None:
        return self._runs.pop(run_id, None)

    def stop(self) -> None:
        self._runs.clear()


class _FakeBotRunner(StubBotRunner):
    def __init__(self) -> None:
        super().__init__()
        self._jobs: dict[str, BotResult] = {}

    def start_zero_state(self, end_state: str, project_root: str, *, spec_context: str = '') -> str:
        job_id = f'zero-{len(self._jobs) + 1}'
        self._jobs[job_id] = BotResult(success=True, kind='zero_state', facts=('Project fact',))
        return job_id

    def start_plans_and_tasks(
        self,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        job_id = f'plans-{len(self._jobs) + 1}'
        self._jobs[job_id] = BotResult(
            success=True,
            kind='plans_and_tasks',
            plans=(
                GeneratedPlanDraft(
                    name='Core Plan', planned_state='Build core', tasks=('Implement feature',)
                ),
            ),
        )
        return job_id

    def start_plan_tasks(
        self,
        end_state: str,
        plan_name: str,
        planned_state: str,
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        job_id = f'tasks-{len(self._jobs) + 1}'
        self._jobs[job_id] = BotResult(success=True, kind='plan_tasks', tasks=('Generated task',))
        return job_id

    def start_chat_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        ide_snapshot: dict[str, object] | None = None,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        challenge_level: str = 'balanced',
    ) -> str:
        job_id = f'chat-{len(self._jobs) + 1}'
        self._jobs[job_id] = BotResult(
            success=True, kind='chat', reply=f'Chat reply for: {message}'
        )
        return job_id

    def poll(self, job_id: str) -> BotResult | None:
        return self._jobs.pop(job_id, None)


def _build_test_server(project_root: Path):
    service = IdeService(
        project_root=project_root,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=_FakeAgentRunner(),
        bot_runner=_FakeBotRunner(),
        code_repository=GitCodeRepository(project_root),
        image_repository=FileImageRepository(),
        connection_monitor=DefaultConnectionMonitor(probe_network=False),
        theme=DEFAULT_THEME,
    )
    return build_server(service=service, project_root=project_root)


def _data(result):
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def _init_git_repo(root: Path) -> None:
    subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ['git', 'config', 'user.email', 'test@dandy.local'],
        cwd=root,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ['git', 'config', 'user.name', 'Dandy Test'], cwd=root, check=True, capture_output=True
    )
    (root / 'hello.py').write_text("x = 1\nprint('hi')\n", encoding='utf-8')
    subprocess.run(['git', 'add', 'hello.py'], cwd=root, check=True, capture_output=True)
    subprocess.run(
        ['git', 'commit', '-q', '-m', 'initial'], cwd=root, check=True, capture_output=True
    )


async def test_mcp_full_ide_workflow(tmp_path) -> None:
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            tools = await client.list_tools()
            tool_names = {t.name for t in tools.tools}
            assert {
                'ide_state',
                'switch_panel',
                'explorer_open_file',
                'explorer_set_mode',
                'explorer_git_changes',
                'explorer_open_change',
                'create_spec',
                'add_spec_criterion',
                'archive_spec',
                'create_plan',
                'archive_plan',
                'create_task',
                'set_task_status',
                'archive_task',
                'set_show_archived',
                'run_task',
                'search_palette',
                'screenshot',
                'list_icons',
                'preview_icons',
            } <= tool_names

            state = _data(await client.call_tool('ide_state', {}))
            assert state['workspace']['active_panel'] == 'explore'
            assert state['project']['git_branch'] == 'main'

            opened = _data(await client.call_tool('explorer_open_file', {'path': 'hello.py'}))
            assert opened['opened'] is True
            assert opened['language'] == 'python'
            assert opened['is_image'] is False

            spec = _data(
                await client.call_tool('create_spec', {'end_state': 'Build modular workspace'})
            )
            spec_id = spec['id']
            await client.call_tool('tick', {'dt': 0.5})
            spec = _data(
                await client.call_tool(
                    'add_spec_criterion', {'criterion': 'Tasks finish cleanly', 'spec_id': spec_id}
                )
            )
            assert spec['zero_state_ready'] is True
            assert 'Tasks finish cleanly' in spec['criteria']

            plan = _data(
                await client.call_tool(
                    'create_plan',
                    {
                        'name': 'Build Core',
                        'planned_state': 'Implement domain services',
                        'spec_id': spec_id,
                    },
                )
            )
            plan_id = plan['id']

            task = _data(
                await client.call_tool(
                    'create_task', {'instructions': 'Implement feature', 'plan_id': plan_id}
                )
            )
            task_id = task['id']

            await client.call_tool('run_task', {'task_id': task_id})
            completed = False
            for _ in range(30):
                await anyio.sleep(0.05)
                await client.call_tool('tick', {'dt': 0.1})
                tasks = _data(await client.call_tool('list_tasks', {}))
                if isinstance(tasks, dict) and 'result' in tasks:
                    tasks = tasks['result']
                if any(entry['id'] == task_id and entry['status'] == 'complete' for entry in tasks):
                    completed = True
                    break
            assert completed is True

            assert 'ask_help' not in tool_names

            shot = await client.call_tool('screenshot', {'path': 'shots/ide.png'})
            assert not shot.is_error
            saved = tmp_path / 'shots' / 'ide.png'
            assert saved.is_file()
            assert saved.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    finally:
        pygame.quit()


async def test_mcp_archive_workflow_preserves_status_and_visibility(tmp_path) -> None:
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            spec = _data(
                await client.call_tool('create_spec', {'end_state': 'Archive workflow MCP test'})
            )
            spec_id = spec['id']
            await client.call_tool('tick', {'dt': 0.5})
            await client.call_tool(
                'add_spec_criterion', {'criterion': 'Preserves state', 'spec_id': spec_id}
            )
            await client.call_tool('set_spec_status', {'status': 'approved', 'spec_id': spec_id})
            plan = _data(
                await client.call_tool(
                    'create_plan',
                    {'name': 'Archive Plan', 'planned_state': 'Plan state', 'spec_id': spec_id},
                )
            )
            plan_id = plan['id']
            await client.call_tool('set_plan_status', {'status': 'reviewing', 'plan_id': plan_id})
            task = _data(
                await client.call_tool(
                    'create_task', {'instructions': 'Archive task', 'plan_id': plan_id}
                )
            )
            task_id = task['id']
            updated_task = _data(
                await client.call_tool('set_task_status', {'status': 'halted', 'task_id': task_id})
            )
            assert updated_task['status'] == 'halted'

            archived_task = _data(
                await client.call_tool('archive_task', {'archived': True, 'task_id': task_id})
            )
            assert archived_task['archived'] is True
            assert archived_task['status'] == 'halted'

            toggled = _data(
                await client.call_tool('set_show_archived', {'panel': 'build', 'visible': True})
            )
            assert toggled['visible'] is True
            assert toggled['state']['planning']['show_archived_specs'] is True

            restored_task = _data(
                await client.call_tool('archive_task', {'archived': False, 'task_id': task_id})
            )
            assert restored_task['archived'] is False
            assert restored_task['status'] == 'halted'

            archived_plan = _data(
                await client.call_tool('archive_plan', {'archived': True, 'plan_id': plan_id})
            )
            assert archived_plan['archived'] is True
            assert archived_plan['status'] == 'reviewing'

            archived_spec = _data(
                await client.call_tool('archive_spec', {'archived': True, 'spec_id': spec_id})
            )
            assert archived_spec['archived'] is True
            assert archived_spec['status'] == 'approved'
            state = _data(await client.call_tool('ide_state', {}))
            assert state['planning']['active_spec_count'] == 0
            assert state['planning']['archived_spec_count'] == 1
    finally:
        pygame.quit()


async def test_mcp_surface_never_exposes_retired_setting(tmp_path) -> None:
    retired_setting_key = 'legacy_boost'
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            tools = await client.list_tools()
            tool_wire = json.dumps(
                [
                    {
                        'name': tool.name,
                        'description': tool.description,
                        'input_schema': tool.input_schema,
                        'output_schema': tool.output_schema,
                    }
                    for tool in tools.tools
                ]
            )
            assert retired_setting_key not in tool_wire

            resources = await client.list_resources()
            state_read = await client.read_resource('ide://state')
            state_texts = [item.text for item in state_read.contents if hasattr(item, 'text')]
            assert retired_setting_key not in json.dumps(
                [resource.model_dump() for resource in resources.resources]
                + [item.model_dump() for item in state_read.contents]
                + state_texts
            )

            palette_items = _data(
                await client.call_tool('search_palette', {'query': 'performance'})
            )
            if isinstance(palette_items, dict) and 'result' in palette_items:
                palette_items = palette_items['result']
            assert not any(retired_setting_key in json.dumps(entry) for entry in palette_items)

            state = _data(await client.call_tool('ide_state', {}))
            assert retired_setting_key not in json.dumps(state)
    finally:
        pygame.quit()


async def test_mcp_rejects_paths_outside_root(tmp_path) -> None:
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            res = await client.call_tool('explorer_open_file', {'path': '../../etc/passwd'})
            assert res.is_error
    finally:
        pygame.quit()


async def test_mcp_explorer_git_changes_tools(tmp_path) -> None:
    _init_git_repo(tmp_path)
    (tmp_path / 'hello.py').write_text("print('hello')\nprint('world')\n", encoding='utf-8')
    (tmp_path / 'notes.md').write_text('# Notes\nTODO\n', encoding='utf-8')

    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            listed = _data(await client.call_tool('explorer_git_changes', {}))
            assert listed['is_git_repo'] is True
            assert listed['total'] == 2
            keys = [entry['key'] for entry in listed['changes']]
            assert 'unstaged:hello.py' in keys
            assert 'untracked:notes.md' in keys

            switched = _data(await client.call_tool('explorer_set_mode', {'mode': 'changes'}))
            assert switched['mode'] == 'changes'
            assert switched['state']['explorer']['mode'] == 'changes'
            assert switched['state']['explorer']['change_count'] == 2

            opened = _data(
                await client.call_tool(
                    'explorer_open_change', {'key': 'unstaged:hello.py', 'show_diff': True}
                )
            )
            assert opened['opened'] is True
            assert opened['path'] == 'hello.py'
            assert opened['scope'] == 'unstaged'
            assert opened['language'] == 'python'
            assert opened['additions'] >= 2
            assert opened['deletions'] >= 2
            assert opened['hunks'] >= 1

            untracked = _data(
                await client.call_tool(
                    'explorer_open_change', {'key': 'untracked:notes.md', 'show_diff': True}
                )
            )
            assert untracked['opened'] is True
            assert untracked['scope'] == 'untracked'
            assert untracked['additions'] == 2
    finally:
        pygame.quit()


async def test_mcp_list_and_preview_icons(tmp_path, monkeypatch) -> None:
    _init_git_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    xdg_config = tmp_path / 'xdg'
    monkeypatch.setenv('XDG_CONFIG_HOME', str(xdg_config))
    override_dir = xdg_config / 'dandy' / 'ide' / 'icons' / 'custom'
    override_dir.mkdir(parents=True)
    (override_dir / 'spark.svg').write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<circle cx="12" cy="12" r="8" fill="currentColor"/></svg>',
        encoding='utf-8',
    )

    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            listed = _data(await client.call_tool('list_icons', {}))
            if isinstance(listed, dict) and 'result' in listed:
                listed = listed['result']
            names = {entry['name']: entry for entry in listed}
            assert 'ui/gear' in names
            assert names['ui/gear']['source'] == 'bundled'
            assert 'custom/spark' in names
            assert names['custom/spark']['source'] == 'override'

            preview = await client.call_tool(
                'preview_icons', {'names': ['ui/gear', 'custom/spark'], 'path': 'shots/icons.png'}
            )
            assert not preview.is_error
            saved = tmp_path / 'shots' / 'icons.png'
            assert saved.is_file()
            assert saved.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    finally:
        pygame.quit()


async def test_mcp_explorer_open_image_and_screenshot(tmp_path) -> None:
    _init_git_repo(tmp_path)
    artwork = pygame.Surface((120, 80), pygame.SRCALPHA)
    artwork.fill((48, 162, 224, 255))
    pygame.draw.circle(artwork, (240, 198, 92, 255), (60, 40), 24)
    pygame.image.save(artwork, str(tmp_path / 'preview.png'))
    (tmp_path / 'badge.svg').write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<circle cx="12" cy="12" r="9" fill="currentColor"/></svg>',
        encoding='utf-8',
    )

    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            png_res = _data(await client.call_tool('explorer_open_file', {'path': 'preview.png'}))
            assert png_res['opened'] is True
            assert png_res['is_image'] is True
            assert png_res['unavailable_file'] is None
            assert png_res['image']['width'] == 120
            assert png_res['image']['height'] == 80
            assert png_res['image']['format'] == 'PNG'

            shot = await client.call_tool('screenshot', {'path': 'shots/image_view.png'})
            assert not shot.is_error
            saved = tmp_path / 'shots' / 'image_view.png'
            assert saved.is_file()
            assert saved.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')

            svg_res = _data(await client.call_tool('explorer_open_file', {'path': 'badge.svg'}))
            assert svg_res['opened'] is True
            assert svg_res['is_image'] is True
            assert svg_res['image']['is_vector'] is True
            assert svg_res['image']['has_source'] is True
    finally:
        pygame.quit()


async def test_mcp_spec_revision_regenerate_and_remake(tmp_path) -> None:
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            created = _data(
                await client.call_tool(
                    'create_spec',
                    {'end_state': 'Partial accidental end state', 'name': 'Draft Spec'},
                )
            )
            spec_id = created['id']
            assert created['name'] == 'Draft Spec'

            updated = _data(
                await client.call_tool(
                    'update_spec',
                    {
                        'spec_id': spec_id,
                        'name': 'Complete Spec Name',
                        'end_state': 'Complete revised end state before planning',
                    },
                )
            )
            assert updated['name'] == 'Complete Spec Name'
            assert updated['end_state'] == 'Complete revised end state before planning'

            regen = _data(
                await client.call_tool(
                    'regenerate_spec_zero_state', {'spec_id': spec_id, 'regenerate_name': True}
                )
            )
            assert regen['job_id']

            remade = _data(await client.call_tool('remake_spec', {'spec_id': spec_id}))
            assert remade['removed_id'] == spec_id
            assert remade['previous_end_state'] == 'Complete revised end state before planning'
            assert remade['previous_name'] == 'Complete Spec Name'
            assert remade['state']['planning']['spec_count'] == 0
    finally:
        pygame.quit()


async def test_mcp_git_workflow_tools(tmp_path) -> None:
    _init_git_repo(tmp_path)
    (tmp_path / 'hello.py').write_text("print('updated')\n", encoding='utf-8')
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            staged = _data(await client.call_tool('git_stage', {'path': 'hello.py'}))
            assert staged['ok'] is True
            assert staged['staged'] == 1

            unstaged = _data(await client.call_tool('git_unstage', {'path': 'hello.py'}))
            assert unstaged['ok'] is True
            assert unstaged['staged'] == 0

            committed = _data(
                await client.call_tool(
                    'git_commit', {'message': 'feat: update hello', 'stage_all_if_empty': True}
                )
            )
            assert committed['ok'] is True

            created = _data(
                await client.call_tool(
                    'git_checkout', {'branch': 'feat/mcp-branch', 'create': True}
                )
            )
            assert created['ok'] is True
            assert created['branch'] == 'feat/mcp-branch'

            branches = _data(await client.call_tool('git_branches', {}))
            assert branches['current'] == 'feat/mcp-branch'
            names = [b['name'] for b in branches['branches']]
            assert 'feat/mcp-branch' in names

            history_payload = _data(await client.call_tool('git_history', {'limit': 5}))
            history = (
                history_payload['result']
                if isinstance(history_payload, dict) and 'result' in history_payload
                else history_payload
            )
            assert len(history) >= 2
            assert history[0]['subject'] == 'feat: update hello'
    finally:
        pygame.quit()


async def test_mcp_chat_and_panel_switching_tools(tmp_path) -> None:
    _init_git_repo(tmp_path)
    server = _build_test_server(tmp_path)
    try:
        async with Client(server) as client:
            for panel_id in ('chat', 'build', 'explore'):
                state = _data(await client.call_tool('switch_panel', {'panel': panel_id}))
                assert state['workspace']['active_panel'] == panel_id

            created = _data(await client.call_tool('create_chat', {'title': 'Architecture'}))
            chat_id = created['id']
            assert created['title'] == 'Architecture'

            sent = _data(
                await client.call_tool(
                    'send_chat_message', {'message': 'Check panel routing', 'chat_id': chat_id}
                )
            )
            assert sent['id'] == chat_id
            await client.call_tool('tick', {'dt': 0.25})

            listed_payload = _data(await client.call_tool('list_chats', {}))
            chats = (
                listed_payload['result']
                if isinstance(listed_payload, dict) and 'result' in listed_payload
                else listed_payload
            )
            assert len(chats) == 1
            assert chats[0]['id'] == chat_id
            roles = [msg['role'] for msg in chats[0]['messages']]
            assert roles == ['user', 'assistant']
            assert 'Chat reply for: Check panel routing' in chats[0]['messages'][1]['content']
    finally:
        pygame.quit()
