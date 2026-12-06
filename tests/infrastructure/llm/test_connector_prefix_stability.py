from unittest import TestCase, mock

from dandy.application.bot.bot import Bot
from dandy.application.agent.intelligence.tools import AGENT_TOOLS, BROWSER_TOOLS, WEB_TOOLS
from dandy.domain.skill.skill import BaseSkill
from dandy.domain.tool.tool import to_tool_instances

from tests.application.tool.intelligence.intel import FinalAnswerIntel
from tests.application.tool.intelligence.tools import WeatherTool
from tests.infrastructure.llm.intelligence.request_recorder import (
    content_response,
    make_fake_request_to_response,
    tool_call_response,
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
