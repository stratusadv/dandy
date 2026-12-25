import copy
import json
import shutil
import subprocess
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.file.edit_file_tool import EditFileTool
from dandy.application.agent.intelligence.tools.file.find_files_tool import FindFilesTool
from dandy.application.agent.intelligence.tools.file.search_tool import SearchFilesTool
from dandy.application.agent.session import session
from dandy.application.bot.bot import Bot
from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.guard import Guard, GuardOutcome
from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.tool.tool import BaseTool
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.shared.prompt_cache import prompt_cache_key


def _sse_response(payload: dict) -> HttpResponseIntel:
    return HttpResponseIntel(status_code=200, json_data=payload)


def _tool_calls_response(calls: list[tuple[str, str, dict]]) -> HttpResponseIntel:
    return _sse_response(
        {
            'choices': [
                {
                    'message': {
                        'role': 'assistant',
                        'content': None,
                        'tool_calls': [
                            {
                                'id': call_id,
                                'type': 'function',
                                'function': {'name': name, 'arguments': json.dumps(args)},
                            }
                            for call_id, name, args in calls
                        ],
                    }
                }
            ]
        }
    )


def _content_response(text: str) -> HttpResponseIntel:
    return _sse_response({'choices': [{'message': {'role': 'assistant', 'content': text}}]})


class TestFindFilesTool(TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.original_base = session.project_base_path
        session.project_base_path = self.root

    def tearDown(self) -> None:
        session.project_base_path = self.original_base
        self.temp_dir.cleanup()

    def test_finds_by_glob_and_skips_excluded_directories(self) -> None:
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'renderer.py').write_text('x = 1\n')
        (self.root / 'src' / 'notes.md').write_text('# hi\n')
        (self.root / '.venv').mkdir()
        (self.root / '.venv' / 'hidden.py').write_text('x = 2\n')

        tool = FindFilesTool()
        self.assertTrue(tool.is_read_only)
        result = tool.handle(pattern='*.py')
        self.assertIn('src/renderer.py', result)
        self.assertNotIn('notes.md', result)
        self.assertNotIn('.venv', result)

    def test_substring_and_max_results_truncation(self) -> None:
        for idx in range(5):
            (self.root / f'widget_{idx}.py').write_text('')

        result = FindFilesTool().handle(pattern='widget', max_results=2)
        self.assertIn('widget_0.py', result)
        self.assertIn('widget_1.py', result)
        self.assertIn('3 more matching file(s)', result)


class TestSearchFilesCaseSensitiveAndEditHints(TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.original_base = session.project_base_path
        session.project_base_path = self.root

    def tearDown(self) -> None:
        session.project_base_path = self.original_base
        self.temp_dir.cleanup()

    def test_search_case_sensitive_distinguishes_case(self) -> None:
        (self.root / 'demo.py').write_text('Plan = 1\nplan = 2\n')

        sensitive = SearchFilesTool().handle(query='Plan', case_sensitive=True)
        self.assertIn('demo.py:1: Plan = 1', sensitive)
        self.assertNotIn('demo.py:2:', sensitive)

        insensitive = SearchFilesTool().handle(query='Plan', case_sensitive=False)
        self.assertIn('demo.py:1: Plan = 1', insensitive)
        self.assertIn('demo.py:2: plan = 2', insensitive)

    def test_edit_file_returns_near_miss_line_hint(self) -> None:
        (self.root / 'mod.py').write_text('def greet():\n    return "hello"\n')
        result = EditFileTool().handle(
            file_path='mod.py',
            old_string='def greet():\n  return "hello"\n',
            new_string='def greet():\n    return "hi"\n',
        )
        self.assertIn('Closest matching line(s):', result)
        self.assertIn('line 1:', result)

    def test_edit_file_warns_on_python_and_json_syntax_errors(self) -> None:
        (self.root / 'bad.py').write_text('x = 1\n')
        py_result = EditFileTool().handle(
            file_path='bad.py', old_string='x = 1', new_string='def ('
        )
        self.assertIn('Applied', py_result)
        self.assertIn('Warning: Python syntax error', py_result)

        (self.root / 'bad.json').write_text('{"a": 1}\n')
        json_result = EditFileTool().handle(
            file_path='bad.json', old_string='"a": 1', new_string='"a":'
        )
        self.assertIn('Applied', json_result)
        self.assertIn('Warning: JSON syntax error', json_result)


class TestToolServiceParallelSteeringAndFinalGuard(TestCase):
    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_read_only_tool_calls_execute_in_parallel_preserving_order(
        self, mock_request: mock.MagicMock
    ) -> None:
        barrier = threading.Barrier(2, timeout=3.0)

        class ParallelReadTool(BaseTool):
            name = 'parallel_read'
            description = 'Read tool that proves concurrent execution via a barrier.'
            can_mutate_state = False
            can_affect_system = False

            def handle(self, tag: str) -> str:
                barrier.wait()
                return f'read:{tag}'

        snapshots: list[list[dict]] = []
        responses = iter(
            [
                _tool_calls_response(
                    [
                        ('call-1', 'parallel_read', {'tag': 'first'}),
                        ('call-2', 'parallel_read', {'tag': 'second'}),
                    ]
                ),
                _content_response('{"text": "All done."}'),
            ]
        )

        def fake_request(request_intel=None, **_kwargs):
            snapshots.append(copy.deepcopy(request_intel.json_data['messages']))
            return next(responses)

        mock_request.side_effect = fake_request

        bot = Bot()
        result = bot.llm.tools.prompt_to_intel(
            prompt='Read both.', tools=[ParallelReadTool], intel_class=DefaultIntel
        )
        self.assertEqual(result.text, 'All done.')
        tool_messages = [m for m in snapshots[1] if m['role'] == 'tool']
        self.assertEqual([m['tool_call_id'] for m in tool_messages], ['call-1', 'call-2'])
        self.assertEqual(tool_messages[0]['content'], 'read:first')
        self.assertEqual(tool_messages[1]['content'], 'read:second')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_live_steering_and_final_response_guard_inject_messages(
        self, mock_request: mock.MagicMock
    ) -> None:
        class DummyTool(BaseTool):
            name = 'dummy_read'
            description = 'Dummy read.'
            can_mutate_state = False
            can_affect_system = False

            def handle(self) -> str:
                return 'ok'

        class FinalNudgeGuard(Guard):
            name = 'final nudge'

            def __init__(self) -> None:
                super().__init__()
                self.nudged = False

            def on_final_response(self, result, round_number, history_token_count, context_window):
                if not self.nudged:
                    self.nudged = True
                    return GuardOutcome(note='Please run verification before finalizing.')
                return GuardOutcome()

        steering_notes = ['Use dataclasses instead of dicts.']

        def drain_steering() -> str | None:
            return steering_notes.pop(0) if steering_notes else None

        snapshots: list[list[dict]] = []
        responses = iter(
            [
                _tool_calls_response([('c1', 'dummy_read', {})]),
                _content_response('{"text": "First draft."}'),
                _content_response('{"text": "Verified final."}'),
            ]
        )

        def fake_request(request_intel=None, **_kwargs):
            snapshots.append(copy.deepcopy(request_intel.json_data['messages']))
            return next(responses)

        mock_request.side_effect = fake_request

        bot = Bot()
        result = bot.llm.tools.prompt_to_intel(
            prompt='Do work.',
            tools=[DummyTool],
            intel_class=DefaultIntel,
            guards=[FinalNudgeGuard()],
            steering_provider=drain_steering,
        )
        self.assertEqual(result.text, 'Verified final.')
        round2_user_texts = [str(m['content']) for m in snapshots[1] if m['role'] == 'user']
        self.assertTrue(any('Use dataclasses instead of dicts.' in t for t in round2_user_texts))
        round3_user_texts = [str(m['content']) for m in snapshots[2] if m['role'] == 'user']
        self.assertTrue(
            any('Please run verification before finalizing.' in t for t in round3_user_texts)
        )


class TestCodingAgentPrefixStability(TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        git = shutil.which('git') or 'git'
        subprocess.run([git, 'init', '-q', '-b', 'main'], cwd=self.root, check=True)
        subprocess.run([git, 'config', 'user.email', 't@example.com'], cwd=self.root, check=True)
        subprocess.run([git, 'config', 'user.name', 'Test'], cwd=self.root, check=True)
        (self.root / 'AGENTS.md').write_text('# Rules\nUse uv run.\n')
        subprocess.run([git, 'add', '.'], cwd=self.root, check=True)
        subprocess.run([git, 'commit', '-q', '-m', 'init'], cwd=self.root, check=True)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_reload_agents_md_preserves_system_prefix_when_git_dirty_count_changes(
        self, mock_request: mock.MagicMock
    ) -> None:
        snapshots: list[list[dict]] = []
        responses = iter(
            [_content_response('{"text": "Turn 1."}'), _content_response('{"text": "Turn 2."}')]
        )

        def fake_request(request_intel=None, **_kwargs):
            snapshots.append(copy.deepcopy(request_intel.json_data['messages']))
            return next(responses)

        mock_request.side_effect = fake_request

        agent = CodingAgent(project_base_path=self.root)
        try:
            self.assertEqual(
                agent.bot.llm.config.prompt_cache_key,
                prompt_cache_key(self.root, agent.bot.llm.config.name),
            )
            agent.turn('First task')
            (self.root / 'new_file.py').write_text('x = 1\n')
            agent.reload_agents_md()
            agent.turn('Second task')

            self.assertEqual(snapshots[0][0], snapshots[1][0])
        finally:
            agent.close()
