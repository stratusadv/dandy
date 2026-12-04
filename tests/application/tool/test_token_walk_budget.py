from unittest import TestCase, mock

from dandy.domain.message.message import MessageHistory
from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.http.intel import HttpResponseIntel
from tests.application.tool.intelligence.intel import FinalAnswerIntel
from tests.application.tool.intelligence.tools import ToolBot, WeatherTool


def _tool_calls_response(call_count: int) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {
                                'id': f'call_{index}',
                                'type': 'function',
                                'function': {
                                    'name': 'get_weather',
                                    'arguments': f'{{"location": "Oslo-{index}"}}',
                                },
                            }
                            for index in range(call_count)
                        ],
                    }
                }
            ]
        },
    )


def _content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


def _count_conversation_walks(test_case: TestCase) -> list[int]:
    reads: list[int] = []
    original = MessageHistory.estimated_token_count

    def counting_read(self: MessageHistory) -> int:
        reads.append(1)

        return original.fget(self)

    patcher = mock.patch.object(MessageHistory, 'estimated_token_count', property(counting_read))
    patcher.start()
    test_case.addCleanup(patcher.stop)

    return reads


def _run_loop(test_case: TestCase, calls_per_round: int, rounds: int) -> int:
    mock_post_request = test_case.mock_post_request
    mock_post_request.side_effect = [
        *(_tool_calls_response(calls_per_round) for _ in range(rounds)),
        _content_response('{"text": "Still sunny."}'),
    ]
    reads = _count_conversation_walks(test_case)

    ToolBot().llm.tools.prompt_to_intel(
        prompt='What is the weather in Oslo?',
        intel_class=FinalAnswerIntel,
        tools=[WeatherTool],
        max_tool_iterations=rounds + 1,
    )

    return len(reads)


class TestOneTokenWalkPerRound(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response'
        )
        self.mock_post_request = patcher.start()
        self.addCleanup(patcher.stop)

    def test_more_tool_calls_in_a_round_cost_no_extra_conversation_walks(self) -> None:
        single_call_walks = _run_loop(self, calls_per_round=1, rounds=4)
        parallel_walks = _run_loop(self, calls_per_round=5, rounds=4)

        self.assertEqual(single_call_walks, parallel_walks)

    def test_walks_scale_with_rounds_not_with_calls(self) -> None:
        one_round = _run_loop(self, calls_per_round=2, rounds=1)
        two_rounds = _run_loop(self, calls_per_round=2, rounds=2)

        self.assertGreater(two_rounds, one_round)
        self.assertLess(two_rounds, one_round * 3)

    def test_the_request_body_estimate_walks_the_history_once(self) -> None:
        history = MessageHistory()

        for index in range(50):
            history.add_message(role='user', text=f'message {index}')

        reads = _count_conversation_walks(self)
        self.assertGreater(LlmRequestBody(model='probe', messages=history).estimated_token_count, 0)

        self.assertEqual(len(reads), 1)
