"""One real Agent turn that activates a server, calls its tool, and answers from it."""

from unittest import TestCase, mock

from dandy.application.agent.agent import Agent
from dandy.domain.tool.tool import BaseTool
from dandy.infrastructure.http.intel import HttpResponseIntel
from tests.application.mcp.intelligence.bots import mcp_bot
from tests.application.mcp.intelligence.hub import FakeHub
from tests.application.tool.intelligence.intel import FinalAnswerIntel


def tool_call_response(tool_name: str, arguments: str, tool_call_id: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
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


class AddTool(BaseTool):
    name = 'add'
    description = 'Add two numbers.'

    def handle(self, a: int, b: int = 0) -> str:
        return str(a + b)


class TestAgentTurnWithMcpServer(TestCase):
    def agent_with(self, hub: FakeHub) -> Agent:
        return Agent(bot=mcp_bot(self, hub), tools=[AddTool()], intel_class=FinalAnswerIntel)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_turn_activates_the_server_and_runs_its_tool(self, mock_post_request) -> None:
        mock_post_request.side_effect = [
            tool_call_response('activate_mcp_server', '{"name": "docs"}', 'act'),
            tool_call_response('docs_add', '{"a": 20, "b": 22}', 'add'),
            content_response('{"text": "42"}'),
        ]
        hub = FakeHub()
        agent = self.agent_with(hub)

        result = agent.turn('Add 20 and 22 with the docs server.')

        self.assertEqual(result.text, '42')
        self.assertEqual(hub.connect_calls, ['docs'])
        self.assertEqual(hub.calls, [('docs', 'add', {'a': 20, 'b': 22})])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_the_server_survives_the_turn_and_a_session_round_trip(self, mock_post_request) -> None:
        mock_post_request.side_effect = [
            tool_call_response('activate_mcp_server', '{"name": "docs"}', 'act'),
            content_response('{"text": "hello"}'),
        ]
        hub = FakeHub()
        agent = self.agent_with(hub)

        agent.turn('Use the docs server.')

        session = agent.save_session()

        self.assertEqual(session.activated_mcp_servers, ['docs'])

        hub.close()
        resumed = self.agent_with(hub)
        resumed.load_session(session)

        self.assertEqual(hub.connected_names, ['docs'])
        self.assertIn('docs_add', [tool.name for tool in resumed.bot.llm.mcp.active_tools()])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_clear_releases_the_server(self, mock_post_request) -> None:
        mock_post_request.side_effect = [
            tool_call_response('activate_mcp_server', '{"name": "docs"}', 'act'),
            content_response('{"text": "ok"}'),
        ]
        hub = FakeHub()
        agent = self.agent_with(hub)

        agent.turn('Use the docs server.')
        agent.clear()

        self.assertEqual(hub.closed, ['docs'])


if __name__ == '__main__':
    TestCase.main()
