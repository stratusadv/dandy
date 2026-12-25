"""The one tool-loop seam: MCP tools join the round array like skill tools do."""

from copy import deepcopy
from unittest import TestCase, mock

from dandy.application.bot.bot import Bot
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.domain.request.request import LlmRequestBody
from tests.application.mcp.intelligence.bots import mcp_bot
from tests.application.mcp.intelligence.hub import FakeHub
from tests.application.tool.intelligence.intel import FinalAnswerIntel


class McpLoopBot(Bot):
    task = 'Answer with what the tools say.'


def tool_call_response(
    tool_name: str, arguments: str, tool_call_id: str = 'call_1', content: str | None = None
) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': content,
                        'tool_calls': [
                            {
                                'id': tool_call_id,
                                'type': 'function',
                                'function': {'name': tool_name, 'arguments': arguments},
                            }
                        ],
                    }
                }
            ]
        },
    )


def content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


def record_requests(responses: list[HttpResponseIntel]):
    """Snapshot each request body, which the connector reuses across rounds."""
    recorded: list[dict] = []
    queue = list(responses)

    def fake_request_to_response(request_intel: LlmRequestBody) -> HttpResponseIntel:
        recorded.append(deepcopy(request_intel.json_data))

        return queue.pop(0)

    return recorded, fake_request_to_response


def request_tool_names(body: dict) -> list[str]:
    return [tool['function']['name'] for tool in body.get('tools') or []]


def message_text(message: dict) -> str:
    content = message.get('content')

    if isinstance(content, list):
        return ''.join(part.get('text') or '' for part in content)

    return content or ''


class TestMcpInToolLoop(TestCase):
    def make_bot(self, hub: FakeHub) -> Bot:
        return mcp_bot(self, hub)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_activated_server_tools_join_the_array_from_the_next_round(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        recorded, fake = record_requests(
            [
                tool_call_response('activate_mcp_server', '{"name": "docs"}', tool_call_id='act'),
                tool_call_response('docs_add', '{"a": 20, "b": 22}', tool_call_id='add'),
                content_response('{"text": "42"}'),
            ]
        )
        mock_post_request.side_effect = fake
        hub = FakeHub()
        bot = self.make_bot(hub)

        result = bot.llm.tools.prompt_to_intel(
            prompt='Add 20 and 22 with the docs server.', intel_class=FinalAnswerIntel
        )

        self.assertEqual(result.text, '42')
        self.assertEqual(hub.connect_calls, ['docs'])
        self.assertEqual(hub.calls, [('docs', 'add', {'a': 20, 'b': 22})])

        first_tools = request_tool_names(recorded[0])
        self.assertIn('activate_mcp_server', first_tools)
        self.assertNotIn('docs_add', first_tools)

        self.assertIn('docs_add', request_tool_names(recorded[1]))
        self.assertIn('docs_add', request_tool_names(recorded[2]))

        tool_messages = [m for m in recorded[2]['messages'] if m.get('role') == 'tool']
        self.assertEqual(tool_messages[1]['content'], '42')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_the_server_schema_reaches_the_provider_and_bad_arguments_are_fed_back(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        recorded, fake = record_requests(
            [
                tool_call_response('activate_mcp_server', '{"name": "docs"}', tool_call_id='act'),
                tool_call_response('docs_add', '{"b": 1}', tool_call_id='bad'),
                content_response('{"text": "done"}'),
            ]
        )
        mock_post_request.side_effect = fake
        bot = self.make_bot(FakeHub())

        bot.llm.tools.prompt_to_intel(prompt='Use docs.', intel_class=FinalAnswerIntel)

        docs_tool = next(
            tool for tool in recorded[1]['tools'] if tool['function']['name'] == 'docs_add'
        )
        self.assertEqual(docs_tool['function']['parameters']['required'], ['a'])
        self.assertEqual(
            docs_tool['function']['parameters']['properties']['a']['description'],
            'the first number',
        )

        tool_messages = [m for m in recorded[2]['messages'] if m.get('role') == 'tool']
        self.assertIn('could not be validated', tool_messages[-1]['content'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_the_mcp_section_sits_in_the_system_message(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [content_response('{"text": "ok"}')]
        self.make_bot(FakeHub()).llm.tools.prompt_to_intel(
            prompt='Hi.', intel_class=FinalAnswerIntel
        )

        body = mock_post_request.call_args.kwargs['request_intel'].json_data
        system = message_text(body['messages'][0])

        self.assertIn('docs: Documentation lookup.', system)
        self.assertIn('activate_mcp_server', system)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_turn_carries_the_tool_beat_of_a_server_call(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        _, fake = record_requests(
            [
                tool_call_response('activate_mcp_server', '{"name": "docs"}', tool_call_id='act'),
                tool_call_response('docs_add', '{"a": 1}', tool_call_id='add'),
                content_response('{"text": "1"}'),
            ]
        )
        mock_post_request.side_effect = fake

        beats = []

        self.make_bot(FakeHub()).llm.tools.prompt_to_intel(
            prompt='Use docs.', intel_class=FinalAnswerIntel, progress_callback=beats.append
        )

        labels = [beat.label for beat in beats if beat.label]
        self.assertIn('Using MCP Server', labels)
        self.assertIn('Calling docs', labels)

        call_beat = next(beat for beat in beats if beat.label == 'Calling docs')
        self.assertFalse(call_beat.can_mutate_state)
        self.assertTrue(call_beat.can_affect_system)
