import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools import AGENT_TOOLS, BROWSER_TOOLS, WEB_TOOLS
from dandy.application.bot.bot import Bot
from dandy.application.coding.coding_agent import CodingAgent
from dandy.domain.guard.guard import Guard, GuardOutcome
from dandy.domain.skill.skill import BaseSkill
from dandy.domain.tool.tool import to_tool_instances
from dandy.shared.context import project_context_scope
from dandy.shared.prompt_cache import prompt_cache_key

from tests.application.tool.intelligence.intel import FinalAnswerIntel
from tests.application.tool.intelligence.tools import WeatherTool
from tests.infrastructure.llm.intelligence.request_recorder import (
    assert_kv_cache_integrity,
    content_response,
    make_fake_request_to_response,
    tool_call_response,
    tool_calls_response,
    tool_names,
    wire_json,
)


class WeatherSkill(BaseSkill):
    name = 'weather'
    description = 'Get current weather. Use when the user asks about the weather.'
    prompt = 'Answer weather questions using the weather tool.'
    active = False
    tools = ['current']

    def current(self, location: str) -> str:
        """Get the current weather for a location."""
        return f'The current weather in {location} is sunny.'


class EchoSkill(BaseSkill):
    name = 'echo'
    description = 'Echo text back.'
    prompt = 'Echo with the echo tool.'
    active = False
    tools = ['back']

    def back(self, text: str = '') -> str:
        """Echo the text."""
        return f'Echo: {text}'


class TwoSkillBot(Bot):
    skills = [WeatherSkill, EchoSkill]


class OneSkillBot(Bot):
    skills = [WeatherSkill]


class PlainBot(Bot):
    role = 'A test assistant.'
    task = 'Answer briefly.'


CLI_TOOLS = [*AGENT_TOOLS, *BROWSER_TOOLS, *WEB_TOOLS]


def system_text(body: dict) -> str:
    content = body['messages'][0]['content']

    if isinstance(content, list):
        return ''.join(part.get('text') or '' for part in content)

    return content or ''


class TestRequestPrefixStability(TestCase):
    """A provider reuses saved key-value state only for a rendered prefix that matches
    byte for byte, and the rendered order is tools, then the system message, then the
    conversation. A change to any earlier part re-prices everything that follows it.
    """

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_tool_array_is_identical_across_rounds(self, mock_request: mock.MagicMock) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('get_weather', '{"location": "Austin"}'),
                tool_call_response('get_weather', '{"location": "Denver"}', tool_call_id='call_2'),
                content_response('{"text": "Done."}'),
            ]
        )
        mock_request.side_effect = fake

        PlainBot().llm.tools.prompt_to_intel(
            prompt='Check two cities.',
            intel_class=FinalAnswerIntel,
            tools=[WeatherTool],
            max_tool_iterations=None,
        )

        self.assertEqual(len(recorded), 3)

        for round_number, body in enumerate(recorded[1:], start=2):
            with self.subTest(round_number=round_number):
                self.assertEqual(
                    wire_json(body['tools']),
                    wire_json(recorded[0]['tools']),
                    'the tool array changed between rounds: it is rendered ahead of the '
                    'whole conversation, so every cached prefix is lost',
                )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_later_rounds_extend_the_previous_message_prefix(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('get_weather', '{"location": "Austin"}'),
                tool_call_response('get_weather', '{"location": "Denver"}', tool_call_id='call_2'),
                content_response('{"text": "Done."}'),
            ]
        )
        mock_request.side_effect = fake

        PlainBot().llm.tools.prompt_to_intel(
            prompt='Check two cities.',
            intel_class=FinalAnswerIntel,
            tools=[WeatherTool],
            max_tool_iterations=None,
        )

        for round_number, body in enumerate(recorded[1:], start=2):
            previous_messages = recorded[round_number - 2]['messages']
            with self.subTest(round_number=round_number):
                self.assertGreater(len(body['messages']), len(previous_messages))
                self.assertEqual(
                    [wire_json(message) for message in body['messages'][: len(previous_messages)]],
                    [wire_json(message) for message in previous_messages],
                    'an earlier message changed, which invalidates the cached prefix from '
                    'that message onward',
                )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_system_message_is_stable_across_rounds(self, mock_request: mock.MagicMock) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('get_weather', '{"location": "Austin"}'),
                content_response('{"text": "Done."}'),
            ]
        )
        mock_request.side_effect = fake

        PlainBot().llm.tools.prompt_to_intel(
            prompt='Check a city.',
            intel_class=FinalAnswerIntel,
            tools=[WeatherTool],
            max_tool_iterations=None,
        )

        self.assertEqual(len({system_text(body) for body in recorded}), 1)

    def test_system_message_is_stable_across_bot_instances(self) -> None:
        self.assertEqual(
            PlainBot().llm._llm_connector.system_prompt_str,
            PlainBot().llm._llm_connector.system_prompt_str,
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_tool_call_declaration_replays_unchanged(self, mock_request: mock.MagicMock) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('get_weather', '{"location": "Austin"}'),
                tool_call_response('get_weather', '{"location": "Denver"}', tool_call_id='call_2'),
                content_response('{"text": "Done."}'),
            ]
        )
        mock_request.side_effect = fake

        PlainBot().llm.tools.prompt_to_intel(
            prompt='Check two cities.',
            intel_class=FinalAnswerIntel,
            tools=[WeatherTool],
            max_tool_iterations=None,
        )

        first_declaration = next(
            message for message in recorded[1]['messages'] if message.get('tool_calls')
        )
        replayed_declaration = next(
            message for message in recorded[2]['messages'] if message.get('tool_calls')
        )

        self.assertEqual(
            wire_json(first_declaration['tool_calls']),
            wire_json(replayed_declaration['tool_calls']),
        )


class TestDynamicToolsOnlyGrow(TestCase):
    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_activating_the_last_skill_still_appends(self, mock_request: mock.MagicMock) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('activate_skill', '{"name": "weather"}', tool_call_id='call_a'),
                content_response('{"text": "Sunny."}'),
            ]
        )
        mock_request.side_effect = fake

        OneSkillBot().llm.tools.prompt_to_intel(
            prompt='What is the weather in Austin?', intel_class=FinalAnswerIntel
        )

        first_tools = tool_names(recorded[0])
        second_tools = tool_names(recorded[1])

        self.assertEqual(first_tools, ['activate_skill'])
        self.assertEqual(
            second_tools,
            ['activate_skill', 'weather_current'],
            'the array shrank once every skill was loaded; dropping an entry changes the '
            'rendered prefix ahead of the entire conversation',
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_activating_skills_in_order_appends_in_order(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('activate_skill', '{"name": "echo"}', tool_call_id='call_a'),
                tool_call_response('activate_skill', '{"name": "weather"}', tool_call_id='call_b'),
                content_response('{"text": "Done."}'),
            ]
        )
        mock_request.side_effect = fake

        TwoSkillBot().llm.tools.prompt_to_intel(
            prompt='Use both skills.', intel_class=FinalAnswerIntel
        )

        self.assertEqual(tool_names(recorded[0]), ['activate_skill'])
        self.assertEqual(tool_names(recorded[1]), ['activate_skill', 'echo_back'])
        self.assertEqual(
            tool_names(recorded[2]), ['activate_skill', 'echo_back', 'weather_current']
        )

    def test_the_cli_tool_array_renders_identically_when_built_twice(self) -> None:
        first = [tool.to_function_dict() for tool in to_tool_instances(CLI_TOOLS)]
        second = [tool.to_function_dict() for tool in to_tool_instances(CLI_TOOLS)]

        self.assertEqual(wire_json(first), wire_json(second))


def _init_git_repo(project_path: Path) -> None:
    git = shutil.which('git') or 'git'
    base = [
        git,
        '-c',
        'user.name=test',
        '-c',
        'user.email=test@example.com',
        '-c',
        'commit.gpgsign=false',
    ]
    subprocess.run([*base, 'init', '-q', '-b', 'main'], cwd=project_path, check=True)
    subprocess.run([*base, 'add', '.'], cwd=project_path, check=True)
    subprocess.run([*base, 'commit', '-q', '-m', 'initial'], cwd=project_path, check=True)


class _OneShotFinalNudgeGuard(Guard):
    def __init__(self) -> None:
        self._nudged = False

    def on_final_response(
        self, result: object, round_number: int, history_token_count: int, context_window: int
    ) -> GuardOutcome:
        del result, round_number, history_token_count, context_window
        if not self._nudged:
            self._nudged = True
            return GuardOutcome(note='Double-check your edit before finishing.')
        return GuardOutcome()


class TestCodingAgentKvCacheIntegrity(TestCase):
    """End-to-end wire-level KV-cache invariants for real CodingAgent sessions."""

    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / 'AGENTS.md').write_text('# Rules\nKeep edits minimal.\n', encoding='utf-8')
        (self.root / 'app.py').write_text('VALUE = 1\n', encoding='utf-8')
        (self.root / 'pkg').mkdir()
        (self.root / 'pkg' / '__init__.py').write_text('', encoding='utf-8')
        _init_git_repo(self.root)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_multi_turn_coding_agent_preserves_kv_cache_across_edits_steering_and_guards(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_calls_response(
                    [
                        ('find_files', json.dumps({'pattern': '*.py'}), 'call_1'),
                        ('read_file', json.dumps({'path': 'app.py'}), 'call_2'),
                    ]
                ),
                tool_call_response(
                    'edit_file',
                    json.dumps(
                        {'path': 'app.py', 'old_string': 'VALUE = 1', 'new_string': 'VALUE = 2'}
                    ),
                    tool_call_id='call_3',
                ),
                content_response('Updated VALUE to 2.'),
                content_response('Verified VALUE is 2.'),
                tool_call_response(
                    'read_file', json.dumps({'path': 'app.py'}), tool_call_id='call_4'
                ),
                content_response('Confirmed VALUE = 2.'),
            ]
        )
        mock_request.side_effect = fake

        steering_notes = ['Keep the diff focused on app.py.']

        def drain_steering() -> str | None:
            return steering_notes.pop(0) if steering_notes else None

        with project_context_scope(self.root):
            agent = CodingAgent(
                project_base_path=self.root,
                skills=[WeatherSkill],
                guards=[_OneShotFinalNudgeGuard()],
                register_mcp=False,
            )
            agent.turn('Update VALUE in app.py.', steering_provider=drain_steering)
            # Dirty the repo further and reload AGENTS.md (unchanged) between turns.
            (self.root / 'app.py').write_text('VALUE = 3\n', encoding='utf-8')
            agent.reload_agents_md()
            agent.turn('Confirm app.py contents.')

        self.assertEqual(len(recorded), 6)
        assert_kv_cache_integrity(recorded, require_cache_key=True, allow_tool_growth=False)
        self.assertEqual(
            recorded[0]['prompt_cache_key'], prompt_cache_key(self.root, agent.bot.llm.config.name)
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_multi_turn_skill_activation_keeps_tools_append_only_across_turns(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [
                tool_call_response('activate_skill', '{"name": "echo"}', tool_call_id='call_1'),
                tool_call_response('activate_skill', '{"name": "weather"}', tool_call_id='call_2'),
                content_response('Both skills loaded.'),
                content_response('Turn 2 complete.'),
            ]
        )
        mock_request.side_effect = fake

        with project_context_scope(self.root):
            agent = CodingAgent(
                project_base_path=self.root, skills=[WeatherSkill, EchoSkill], register_mcp=False
            )
            agent.turn('Load echo then weather.')
            agent.turn('Now answer a follow-up.')

        self.assertEqual(len(recorded), 4)
        assert_kv_cache_integrity(recorded, require_cache_key=True, allow_tool_growth=True)
        # Turn 2 must preserve activate_skill and the exact activation insertion order.
        self.assertEqual(
            tool_names(recorded[3])[-3:], ['activate_skill', 'echo_back', 'weather_current']
        )
        self.assertEqual(wire_json(recorded[3]['tools']), wire_json(recorded[2]['tools']))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_cross_session_fresh_coding_agent_shares_identical_prefix_even_after_git_edits(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [content_response('Session 1.'), content_response('Session 2.')]
        )
        mock_request.side_effect = fake

        with project_context_scope(self.root):
            first = CodingAgent(project_base_path=self.root, register_mcp=False)
            first.turn('Session 1 prompt.')

            # Mutate tracked file and add a nested file between separate sessions.
            (self.root / 'app.py').write_text('VALUE = 99\n', encoding='utf-8')
            (self.root / 'pkg' / 'extra.py').write_text('X = 1\n', encoding='utf-8')

            second = CodingAgent(project_base_path=self.root, register_mcp=False)
            second.turn('Session 2 prompt.')

        self.assertEqual(len(recorded), 2)
        self.assertEqual(wire_json(recorded[0]['tools']), wire_json(recorded[1]['tools']))
        self.assertEqual(
            wire_json(recorded[0]['messages'][0]), wire_json(recorded[1]['messages'][0])
        )
        self.assertEqual(recorded[0]['model'], recorded[1]['model'])
        self.assertEqual(recorded[0]['prompt_cache_key'], recorded[1]['prompt_cache_key'])
        self.assertTrue(recorded[0]['prompt_cache_key'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_explicit_agents_md_edit_updates_system_prompt_then_stabilizes(
        self, mock_request: mock.MagicMock
    ) -> None:
        recorded, fake = make_fake_request_to_response(
            [content_response('Turn 1.'), content_response('Turn 2.'), content_response('Turn 3.')]
        )
        mock_request.side_effect = fake

        with project_context_scope(self.root):
            agent = CodingAgent(project_base_path=self.root, register_mcp=False)
            agent.turn('Turn 1.')
            (self.root / 'AGENTS.md').write_text(
                '# Rules\nAlways run unit tests.\n', encoding='utf-8'
            )
            agent.reload_agents_md()
            agent.turn('Turn 2.')
            agent.reload_agents_md()
            agent.turn('Turn 3.')

        self.assertEqual(len(recorded), 3)
        assert_kv_cache_integrity(
            recorded, require_cache_key=True, allow_tool_growth=False, allow_system_change_at={1}
        )
        self.assertNotEqual(system_text(recorded[0]), system_text(recorded[1]))
        self.assertIn('Always run unit tests.', system_text(recorded[1]))
        self.assertEqual(system_text(recorded[1]), system_text(recorded[2]))
