from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dandy.application.agent.intelligence.tools.browser import (
    browser_session as global_browser_session,
)
from dandy.application.agent.intelligence.tools.browser.browser_tool import BrowserTool
from dandy.application.agent.intelligence.tools.browser.session import BrowserSession
from dandy_ide.domain.agent import GeneratedPlanDraft, GeneratedSpecDraft
from dandy_ide.infrastructure.intelligence.agents import IdeChatAgent
from dandy_ide.infrastructure.intelligence.bot.runner import DandyBotRunner, extract_bot_result
from dandy_ide.infrastructure.intelligence.tools.scope import (
    build_read_only_tools,
    is_read_only_tool,
)
from dandy_ide.infrastructure.intelligence.tools.workspace_tools import build_workspace_draft_tools

FORBIDDEN_PROJECT_MUTATING_TOOL_NAMES = {
    'write_file',
    'edit_file',
    'delete_file',
    'create_directory',
    'search_and_replace',
    'run_command',
    'kill_job',
    'run_tests',
    'job_output',
}

FORBIDDEN_READ_ONLY_TOOL_NAMES = FORBIDDEN_PROJECT_MUTATING_TOOL_NAMES | {'browser'}

EXPECTED_READ_ONLY_TOOL_NAMES = {
    'list_directory',
    'read_file',
    'search_files',
    'git_status',
    'git_diff',
    'git_log',
    'git_show',
    'web_fetch',
    'create_spec',
    'create_plan',
}

EXPECTED_CHAT_TOOL_NAMES = EXPECTED_READ_ONLY_TOOL_NAMES | {'browser'}


def test_chat_tools_are_strictly_read_only_plus_draft_tools(tmp_path: Path) -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    tools = build_read_only_tools(include_web=True, vision_enabled=False, audio_enabled=False)
    tools.extend(build_workspace_draft_tools(spec_sink, plan_sink))
    tool_names = {tool.name for tool in tools}

    assert EXPECTED_READ_ONLY_TOOL_NAMES.issubset(tool_names)
    assert tool_names.isdisjoint(FORBIDDEN_READ_ONLY_TOOL_NAMES)
    for tool in tools:
        assert is_read_only_tool(tool)


def test_workspace_draft_tools_validate_and_record_spec_and_plan_drafts() -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    create_spec_cls, create_plan_cls = build_workspace_draft_tools(spec_sink, plan_sink)
    spec_tool = create_spec_cls()
    plan_tool = create_plan_cls()

    spec_schema = spec_tool.to_function_dict()
    plan_schema = plan_tool.to_function_dict()
    assert spec_schema['function']['name'] == 'create_spec'
    assert plan_schema['function']['name'] == 'create_plan'

    assert 'Error' in spec_tool.handle(end_state='   ')
    assert 'Error' in plan_tool.handle(name='   ', planned_state='anything')
    assert spec_sink == []
    assert plan_sink == []

    spec_reply = spec_tool.handle(
        end_state='Add OAuth2 PKCE login',
        criteria=['Login succeeds', 'Invalid state rejected'],
        name='OAuth2 PKCE Login',
        mode='quick',
        context='Use S256 verifier in auth/pkce.py and store state in session.',
        zero_state=['auth/session.py already stores per-request tokens.'],
        files=['auth/pkce.py', 'auth/session.py'],
        suggested_tests=['tests/test_auth.py'],
    )
    plan_reply = plan_tool.handle(
        name='PKCE Flow',
        planned_state='Browser redirect exchanges code for token',
        tasks=['Generate code verifier', 'Exchange authorization code'],
    )
    assert 'Queued Specification' in spec_reply
    assert 'with discovery context' in spec_reply
    assert 'Queued Plan' in plan_reply
    assert spec_sink == [
        GeneratedSpecDraft(
            end_state='Add OAuth2 PKCE login',
            criteria=('Login succeeds', 'Invalid state rejected'),
            name='OAuth2 PKCE Login',
            mode='quick',
            context='Use S256 verifier in auth/pkce.py and store state in session.',
            zero_state=('auth/session.py already stores per-request tokens.',),
            files=('auth/pkce.py', 'auth/session.py'),
            suggested_tests=('tests/test_auth.py',),
        )
    ]
    assert plan_sink == [
        GeneratedPlanDraft(
            name='PKCE Flow',
            planned_state='Browser redirect exchanges code for token',
            tasks=('Generate code verifier', 'Exchange authorization code'),
        )
    ]


def test_ide_chat_agent_constructs_with_read_only_and_browser_tools(tmp_path: Path) -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    agent = IdeChatAgent(tmp_path, spec_sink=spec_sink, plan_sink=plan_sink)
    registered_tools = getattr(agent, 'tools', ())
    registered_names = {getattr(tool, 'name', '') for tool in registered_tools}
    assert EXPECTED_CHAT_TOOL_NAMES.issubset(registered_names)
    assert registered_names.isdisjoint(FORBIDDEN_PROJECT_MUTATING_TOOL_NAMES)

    browser_tool = next(tool for tool in registered_tools if isinstance(tool, BrowserTool))
    assert isinstance(browser_tool.session, BrowserSession)
    assert browser_tool.session is not global_browser_session

    bot = getattr(agent, 'bot')
    guidelines_text = bot.build_guidelines().to_str()
    assert 'basic, targeted research' in guidelines_text.lower()
    assert 'user directs the investigation' in guidelines_text.lower()
    assert 'same branch' in guidelines_text.lower()
    assert '`browser`' in guidelines_text.lower()
    assert 'no user is available' not in guidelines_text.lower()
    assert 'work autonomously to completion' not in guidelines_text.lower()
    assert 'basic, targeted read-only research' in str(bot.task).lower()


def test_ide_chat_agent_close_isolates_browser_session_from_global_resources(
    tmp_path: Path,
) -> None:
    standalone_agent = IdeChatAgent(tmp_path, spec_sink=[], plan_sink=[])
    standalone_browser = next(
        tool for tool in getattr(standalone_agent, 'tools', ()) if isinstance(tool, BrowserTool)
    )

    with (
        mock.patch.object(standalone_browser.session, 'close') as own_close,
        mock.patch.object(global_browser_session, 'close') as global_browser_close,
        mock.patch('dandy.application.coding.coding_agent.job_registry.kill_all') as kill_jobs,
    ):
        standalone_agent.close()

    own_close.assert_called_once()
    global_browser_close.assert_not_called()
    kill_jobs.assert_not_called()

    shared_session = BrowserSession()
    runner_managed_agent = IdeChatAgent(
        tmp_path, spec_sink=[], plan_sink=[], browser_session=shared_session
    )
    managed_browser = next(
        tool for tool in getattr(runner_managed_agent, 'tools', ()) if isinstance(tool, BrowserTool)
    )
    assert managed_browser.session is shared_session

    with mock.patch.object(shared_session, 'close') as shared_close:
        runner_managed_agent.close()

    shared_close.assert_not_called()


def test_dandy_bot_runner_reuses_and_closes_per_chat_browser_sessions() -> None:
    runner = DandyBotRunner()
    chat_a_first = runner._acquire_chat_browser_session('ide-chat-a')
    chat_a_second = runner._acquire_chat_browser_session('ide-chat-a')
    chat_b = runner._acquire_chat_browser_session('ide-chat-b')

    assert chat_a_first is chat_a_second
    assert chat_a_first is not chat_b
    assert chat_a_first is not global_browser_session

    with (
        mock.patch.object(chat_a_first, 'close') as close_a,
        mock.patch.object(chat_b, 'close') as close_b,
    ):
        runner.close()

    close_a.assert_called_once()
    close_b.assert_called_once()


def test_run_chat_turn_persists_and_reloads_chat_session(tmp_path: Path) -> None:
    from dandy.application.agent.session_store import SessionStore
    from dandy.infrastructure.http.intel import HttpResponseIntel

    seed_agent = IdeChatAgent(tmp_path, spec_sink=[], plan_sink=[])
    seed_agent.history.add_message(role='user', text='Earlier chat question')
    seed_agent.history.add_message(role='assistant', text='Earlier chat answer')
    store = SessionStore.for_project(tmp_path)
    store.save('chat-thread-1', seed_agent.save_session())
    seed_agent.close()

    runner = DandyBotRunner()
    response = HttpResponseIntel(
        status_code=200,
        json_data={'choices': [{'message': {'content': 'Continued from chat session.'}}]},
    )
    try:
        with mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            return_value=response,
        ):
            output, _specs, _plans, _actions = runner._run_chat_turn(
                tmp_path, 'Follow up question', history=[], context='', session_name='chat-thread-1'
            )
        assert getattr(output, 'text', '') == 'Continued from chat session.'
        saved = store.load('chat-thread-1')
        transcript = ' '.join(str(msg.content) for msg in saved.messages)
        assert 'Earlier chat question' in transcript
        assert 'Continued from chat session.' in transcript
    finally:
        runner.close()


def test_ide_chat_agent_executes_browser_tool_call_in_turn(tmp_path: Path) -> None:
    import json

    from dandy.infrastructure.http.intel import HttpResponseIntel
    from dandy.shared.context import project_context_scope

    fake_session = SimpleNamespace(is_running=False, close=mock.Mock(), touch=mock.Mock())
    agent = IdeChatAgent(
        tmp_path,
        spec_sink=[],
        plan_sink=[],
        browser_session=fake_session,  # type: ignore[arg-type]
    )
    responses = [
        HttpResponseIntel(
            status_code=200,
            json_data={
                'choices': [
                    {
                        'message': {
                            'content': None,
                            'tool_calls': [
                                {
                                    'id': 'call_browser_1',
                                    'type': 'function',
                                    'function': {
                                        'name': 'browser',
                                        'arguments': json.dumps(
                                            {'action': 'open', 'url': 'https://example.test'}
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        ),
        HttpResponseIntel(
            status_code=200,
            json_data={'choices': [{'message': {'content': 'Opened Example Test successfully.'}}]},
        ),
    ]
    fetched_page = SimpleNamespace(
        url='https://example.test/', title='Example Test', text='Hello from Discover browser.'
    )
    with (
        mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            side_effect=responses,
        ),
        mock.patch(
            'dandy.application.agent.intelligence.tools.browser.browser_tool.find_browser_executable',
            return_value=None,
        ),
        mock.patch(
            'dandy.application.agent.intelligence.tools.browser.browser_tool.fetch_page',
            return_value=fetched_page,
        ) as fake_fetch,
        mock.patch(
            'dandy.application.agent.intelligence.tools.browser.browser_tool.render_page',
            return_value='Title: Example Test\n\nHello from Discover browser.',
        ),
        project_context_scope(tmp_path),
    ):
        result = agent.turn('Open https://example.test in the browser.')

    fake_fetch.assert_called_once_with('https://example.test')
    assert result.text == 'Opened Example Test successfully.'
    tool_messages = [m for m in agent.history.messages if m.role == 'tool']
    assert len(tool_messages) == 1
    assert 'Hello from Discover browser.' in str(tool_messages[0].content)
    fake_session.close.assert_not_called()


def test_dandy_bot_runner_extracts_agentic_chat_tuple_and_drains_beats() -> None:
    spec_draft = GeneratedSpecDraft('Ship caching', ('Cache hit rate > 90%',))
    plan_draft = GeneratedPlanDraft('LRU Cache', 'Bounded cache', ('Add LRU store',))
    result = extract_bot_result(
        'chat',
        (
            SimpleNamespace(text='Checked [main.py](ide://file/main.py#L10).'),
            (spec_draft,),
            (plan_draft,),
        ),
    )
    assert result.success is True
    assert result.kind == 'chat'
    assert 'main.py' in result.reply
    assert result.specs == (spec_draft,)
    assert result.plans == (plan_draft,)

    runner = DandyBotRunner()
    runner._activity.put(SimpleNamespace(label='Reading', description='main.py', kind='tool'))
    beats = runner.drain_activity()
    assert len(beats) == 1
    assert beats[0].label == 'Reading'
    assert beats[0].description == 'main.py'

    title_result = extract_bot_result(
        'chat_title',
        SimpleNamespace(title='  "Review webhook deduplication strategy and retry backoff."  '),
    )
    assert title_result.success is True
    assert title_result.kind == 'chat_title'
    assert title_result.reply == 'Review webhook deduplication strategy and retry backoff'


def test_chat_ide_inspection_and_action_tools_review_state_and_queue_actions(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import ChatWorkspaceAction
    from dandy_ide.infrastructure.intelligence.tools.ide.tools import (
        build_ide_action_tools,
        build_ide_inspection_tools,
    )

    snapshot = {
        'project': {
            'name': 'demo-app',
            'root': str(tmp_path),
            'git_branch': 'feat/auth',
            'is_git_repo': True,
            'ahead': 1,
            'behind': 0,
            'dirty_change_count': 2,
            'changed_files': [{'path': 'auth.py', 'status': 'M', 'scope': 'unstaged'}],
        },
        'workspace': {
            'active_panel': 'chat',
            'open_file': 'auth.py',
            'explorer_mode': 'files',
            'agent_running': True,
            'active_task': {'plan_name': 'Token Plan', 'instructions': 'Rotate keys'},
            'queued_task_count': 1,
            'active_worker_count': 2,
            'selected_spec_id': 'spec-1',
            'selected_plan_id': 'plan-1',
            'open_spec_count': 1,
            'completed_spec_count': 0,
            'archived_spec_count': 0,
            'unanswered_question_count': 1,
            'unacknowledged_deviation_count': 1,
        },
        'specs': [
            {
                'id': 'spec-1',
                'name': 'Auth Hardening',
                'title': 'Auth Hardening',
                'kind': 'full',
                'status': 'in_progress',
                'status_label': 'In Progress',
                'archived': False,
                'selected': True,
                'end_state': 'Enforce rotating refresh tokens.',
                'context': 'Agreed to store hashed token families.',
                'zero_state': ['JWT middleware already exists.'],
                'validating_criteria': False,
                'can_validate_criteria': False,
                'unanswered_question_count': 1,
                'unacknowledged_deviation_count': 1,
                'criteria': [
                    {'index': 0, 'text': 'Tokens rotate on refresh', 'validated': True},
                    {'index': 1, 'text': 'Reuse revokes family', 'validated': False},
                ],
                'questions': [
                    {
                        'id': 'q-1',
                        'question': 'Token TTL?',
                        'context': '',
                        'options': ['7d', '30d'],
                        'answered': False,
                        'answer': '',
                    }
                ],
                'plans': [
                    {
                        'id': 'plan-1',
                        'name': 'Token Plan',
                        'planned_state': 'Implement token rotation',
                        'status': 'in_progress',
                        'status_label': 'In Progress',
                        'archived': False,
                        'verifying': False,
                        'checkpoint_sha': 'abc123456789',
                        'sentinel_summary': '12 passed',
                        'approval_countdown': 0.0,
                        'steering_notes': ['Keep backwards compat'],
                        'completed_task_count': 1,
                        'active_task_count': 2,
                        'unacknowledged_deviation_count': 1,
                        'tasks': [
                            {
                                'id': 'task-1',
                                'instructions': 'Rotate keys',
                                'status': 'complete',
                                'status_label': 'Complete',
                                'archived': False,
                                'output': 'Implemented rotation helper.',
                                'deviations': [
                                    {
                                        'id': 'dev-1',
                                        'summary': 'Used sha256 instead of blake2b',
                                        'acknowledged': False,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        'console': [
            {
                'timestamp': '12:00:00',
                'kind': 'task',
                'source': 'Token Plan',
                'message': 'Completed: Rotate keys',
            }
        ],
    }

    (
        get_status_cls,
        list_specs_cls,
        inspect_spec_cls,
        inspect_plan_cls,
        read_terminal_cls,
        inspect_editor_cls,
        inspect_chats_cls,
        get_diagnostics_cls,
    ) = build_ide_inspection_tools(snapshot)
    assert (
        'No terminal tabs' in read_terminal_cls().handle()
        or 'unavailable' in read_terminal_cls().handle()
    )
    assert inspect_editor_cls().handle()
    assert inspect_chats_cls().handle()
    assert get_diagnostics_cls().handle()
    status_out = get_status_cls().handle()
    assert 'feat/auth' in status_out
    assert 'Rotate keys' in status_out
    assert 'Completed: Rotate keys' in status_out

    list_out = list_specs_cls().handle()
    assert 'Auth Hardening' in list_out
    assert 'Criteria 1/2' in list_out
    assert '1Q' in list_out

    spec_out = inspect_spec_cls().handle('auth')
    assert 'Enforce rotating refresh tokens.' in spec_out
    assert 'Agreed to store hashed token families.' in spec_out
    assert '[x] (0) Tokens rotate on refresh' in spec_out
    assert '[ ] (1) Reuse revokes family' in spec_out
    assert 'Token TTL?' in spec_out

    plan_out = inspect_plan_cls().handle('Token Plan')
    assert 'Implement token rotation' in plan_out
    assert 'Keep backwards compat' in plan_out
    assert 'Used sha256 instead of blake2b' in plan_out

    action_sink: list[ChatWorkspaceAction] = []
    update_spec_cls, manage_plan_cls, trigger_action_cls, _run_just_cls = build_ide_action_tools(
        action_sink, snapshot
    )
    assert 'Queued update' in update_spec_cls().handle(
        spec_id='Auth Hardening', add_criteria=['Audit log recorded']
    )
    assert "Queued 'update'" in manage_plan_cls().handle(
        plan_id='Token Plan', steer_note='Add migration test'
    )
    assert 'Queued IDE action' in trigger_action_cls().handle(
        action='answer_question', spec_id='spec-1', question_id='q-1', answer='7d'
    )
    assert 'Error' in trigger_action_cls().handle(action='drop_database')
    assert len(action_sink) == 3
    assert action_sink[0].spec_id == 'spec-1'
    assert action_sink[0].add_criteria == ('Audit log recorded',)
    assert action_sink[1].plan_id == 'plan-1'
    assert action_sink[1].steer_note == 'Add migration test'
    assert action_sink[2].action == 'answer_question'

    agent = IdeChatAgent(
        tmp_path, spec_sink=[], plan_sink=[], action_sink=action_sink, ide_snapshot=snapshot
    )
    registered_names = {getattr(tool, 'name', '') for tool in getattr(agent, 'tools', ())}
    assert {
        'browser',
        'get_ide_status',
        'list_specs',
        'inspect_spec',
        'inspect_plan',
        'read_terminal',
        'inspect_editor_context',
        'inspect_chats',
        'get_ide_diagnostics',
        'update_spec',
        'manage_plan',
        'trigger_ide_action',
    }.issubset(registered_names)
    assert registered_names.isdisjoint(FORBIDDEN_PROJECT_MUTATING_TOOL_NAMES)

    extracted = extract_bot_result(
        'chat', (SimpleNamespace(text='Done.'), (), (), tuple(action_sink))
    )
    assert extracted.success is True
    assert len(extracted.actions) == 3


def test_chat_enhanced_tools_editor_chats_diagnostics_live_terminal_and_navigate(
    tmp_path: Path,
) -> None:
    from dandy_ide.application.chat.workspace_bridge import (
        apply_chat_workspace_actions,
        build_chat_ide_snapshot,
    )
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.domain.agent import ChatWorkspaceAction
    from dandy_ide.domain.workspace import SystemStats
    from dandy_ide.infrastructure.diagnostics.sink import get_diagnostic_sink
    from dandy_ide.infrastructure.file.repository import FileDocumentRepository
    from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
    from dandy_ide.infrastructure.intelligence.prompts.chat_prompts import CHAT_GUIDELINES
    from dandy_ide.infrastructure.intelligence.tools.ide.tools import (
        build_ide_action_tools,
        build_ide_inspection_tools,
    )
    from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
    from dandy_ide.infrastructure.terminal import NoopPtySpawner

    joined_guidelines = '\n'.join(CHAT_GUIDELINES)
    for expected_tool in (
        'read_terminal',
        'inspect_editor_context',
        'inspect_chats',
        'get_ide_diagnostics',
    ):
        assert expected_tool in joined_guidelines

    class _Stats:
        def read(self) -> SystemStats:
            return SystemStats()

    sample_file = tmp_path / 'service.py'
    sample_file.write_text('def run():\n    return 1\n', encoding='utf-8')

    spawner = NoopPtySpawner()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_Stats(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        pty_spawner=spawner,
    )
    try:
        # 1. Seed spec with completion_summary, timing, plan, task with long output & deviation
        spec = ide.create_spec('Ship resilient auth', name='Auth Spec')
        ide.add_criterion('Refresh tokens rotate', spec.id)
        spec.complete_zero_state(['Auth middleware exists'])
        spec.completion_summary = 'All auth endpoints verified and deployed.'
        spec.timing.mark_started(1000.0)
        spec.timing.mark_completed(1095.0)
        plan = ide.create_plan('Auth Plan', planned_state='Wire token rotation', spec_id=spec.id)
        plan.timing.mark_started(1005.0)
        plan.timing.mark_completed(1065.0)
        task = ide.create_task('Implement refresh rotation', plan_id=plan.id)
        long_tail = 'TAIL_MARKER_END_OF_OUTPUT'
        task.output = ('x' * 700) + '\n' + long_tail
        dev = ide.record_deviation('Used sha256 fallback', task_id=task.id)

        # 2. Seed two Discover chats with searchable history
        chat_one = ide.chat.create_chat('Auth Design Chat')
        chat_one.add_user_message('Should we use rotating refresh tokens?')
        chat_one.add_assistant_message('Yes, store hashed token families in Postgres.')
        chat_two = ide.chat.create_chat('UI Polish Chat')
        chat_two.add_user_message('Make buttons crisp')

        # 3. Open file in Quick Edit with unsaved modification
        ide.explorer_open_file(str(sample_file))
        ide.explorer_begin_edit()
        ide.explorer.explorer.edit_insert_text('# UNSAVED_BANNER\n')

        # 4. Open terminal with two tabs so we can test live terminal_reader & tab filtering
        ide.terminal.open(animated=False, focus=False, ensure_tab=True)
        tab1_id = ide.terminal.tabs[0].tab_id
        tab2 = ide.terminal.new_tab()
        spawner.spawned[0].push_output(b'tab-one-initial\r\n')
        spawner.spawned[1].push_output(b'tab-two-initial\r\n')
        ide.terminal.poll()

        # 5. Record a diagnostic error
        get_diagnostic_sink().record(
            level='ERROR', source='TestDiag', message='Simulated probe failure', category='error'
        )

        _summary, snapshot = build_chat_ide_snapshot(ide)
        tools_by_name = {
            cls.name: cls
            for cls in build_ide_inspection_tools(
                snapshot, terminal_reader=ide.terminal.snapshot_for_agent
            )
        }

        # get_ide_status shows Quick Edit dirty state + recent diagnostic count
        status_text = tools_by_name['get_ide_status']().handle()
        assert 'QUICK EDIT DIRTY' in status_text
        assert 'Diagnostics:' in status_text

        # inspect_spec shows completion_summary & timing
        spec_text = tools_by_name['inspect_spec']().handle('Auth Spec')
        assert 'All auth endpoints verified and deployed.' in spec_text
        assert 'Timing:' in spec_text

        # inspect_plan supports task_id and full_output without 260-char truncation
        plan_text = tools_by_name['inspect_plan']().handle(plan_id=plan.id, task_id=task.id)
        assert long_tail in plan_text
        assert 'Timing:' in plan_text

        # inspect_editor_context exposes unsaved Quick Edit buffer content
        editor_text = tools_by_name['inspect_editor_context']().handle()
        assert 'Dirty (unsaved): True' in editor_text
        assert '# UNSAVED_BANNER' in editor_text

        # inspect_chats lists, searches, and reads prior chats
        chats_list = tools_by_name['inspect_chats']().handle()
        assert 'Auth Design Chat' in chats_list
        assert 'UI Polish Chat' in chats_list
        chat_hits = tools_by_name['inspect_chats']().handle(query='hashed token families')
        assert 'Auth Design Chat' in chat_hits
        chat_detail = tools_by_name['inspect_chats']().handle(chat_id=chat_one.id)
        assert 'Should we use rotating refresh tokens?' in chat_detail

        # get_ide_diagnostics exposes errors, connection, settings, and keybindings
        diag_text = tools_by_name['get_ide_diagnostics']().handle(
            include_errors=True,
            include_connection=True,
            include_settings=True,
            include_keybindings=True,
            filter_query='theme',
        )
        assert 'LLM Connection & Routing' in diag_text
        assert 'ide://setting/appearance.theme' in diag_text
        err_text = tools_by_name['get_ide_diagnostics']().handle(
            include_errors=True, include_connection=False, filter_query='Simulated probe'
        )
        assert 'Simulated probe failure' in err_text

        # read_terminal uses live terminal_reader (sees output pushed AFTER snapshot!) + tab filter
        spawner.spawned[0].push_output(b'LIVE_AFTER_SNAPSHOT\r\n')
        ide.terminal.poll()
        live_tab1 = tools_by_name['read_terminal']().handle(tab_id=tab1_id)
        assert 'LIVE_AFTER_SNAPSHOT' in live_tab1
        assert 'tab-two-initial' not in live_tab1
        live_tab2 = tools_by_name['read_terminal']().handle(tab_id=tab2.tab_id)
        assert 'tab-two-initial' in live_tab2
        assert 'LIVE_AFTER_SNAPSHOT' not in live_tab2

        # Expanded navigate actions queue and execute cleanly
        action_sink: list[ChatWorkspaceAction] = []
        _upd, _mgr, trigger_cls, _run_just = build_ide_action_tools(action_sink, snapshot)
        assert 'Queued' in trigger_cls().handle(action='navigate', target_view='terminal')
        assert 'Queued' in trigger_cls().handle(action='navigate', target_view='changes')
        assert 'Queued' in trigger_cls().handle(action='navigate', panel='build')
        assert 'Queued' in trigger_cls().handle(action='navigate', chat_id=chat_one.id)
        assert 'Queued' in trigger_cls().handle(action='navigate', deviation_id=dev.id)
        assert 'Queued' in trigger_cls().handle(action='navigate', setting_key='appearance.theme')
        assert 'Error' in trigger_cls().handle(action='navigate', panel='plan')
        assert 'Error' in trigger_cls().handle(action='navigate', panel='nonexistent')

        ide.terminal.collapse(animated=False)
        applied, links = apply_chat_workspace_actions(ide, tuple(action_sink))
        assert applied == 6
        assert ide.terminal.is_open is True
        assert ide.settings.open is True
        assert any(link.kind == 'setting' and link.target == 'appearance.theme' for link in links)
    finally:
        ide.close()
