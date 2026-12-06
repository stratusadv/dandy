from unittest import TestCase, mock

from dandy.domain.intel.intel import DefaultIntel
from dandy.domain.tool.intel import ToolCallsIntel
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.infrastructure.llm.config import LlmConfig
from dandy.infrastructure.llm.connector import LlmConnector
from dandy.infrastructure.recorder.recorder import Recorder

VLLM_USAGE = {
    'prompt_tokens': 10240,
    'completion_tokens': 12,
    'prompt_tokens_details': {'cached_tokens': 8192, 'created_cache_tokens': 2048},
}

CACHE_LINE = 'cache read 8192 prompt tokens of 10240, wrote 2048 new cache tokens'


def content_response(content: str, usage: dict | None = None) -> HttpResponseIntel:
    json_data: dict = {'choices': [{'message': {'content': content}}]}

    if usage is not None:
        json_data['usage'] = usage

    return HttpResponseIntel(status_code=200, json_data=json_data)


def tool_call_response(name: str, usage: dict | None = None) -> HttpResponseIntel:
    json_data: dict = {
        'choices': [
            {
                'message': {
                    'content': None,
                    'tool_calls': [
                        {'id': 'call_1', 'function': {'name': name, 'arguments': '{"text": "hi"}'}}
                    ],
                }
            }
        ]
    }

    if usage is not None:
        json_data['usage'] = usage

    return HttpResponseIntel(status_code=200, json_data=json_data)


class TestConnectorCacheSummary(TestCase):
    def make_connector(self) -> LlmConnector:
        return LlmConnector(
            recorder_event_id='test-connector',
            llm_config=LlmConfig('DEFAULT'),
            intel_class=DefaultIntel,
            system_prompt='System prompt.',
        )

    def recorded_response_events(self, responses: list[HttpResponseIntel]) -> list:
        with (
            mock.patch(
                'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
                side_effect=responses,
            ),
            mock.patch.object(Recorder, 'should_capture', return_value=True),
            mock.patch.object(Recorder, 'add_event') as add_event,
        ):
            connector = self.make_connector()
            connector.prompt_to_intel(prompt='Hi')

        return [
            event
            for event in (call.args[0] for call in add_event.call_args_list)
            if event.callable_name == 'Response'
        ]

    def attribute_value(self, event: object, key: str) -> str | None:
        return next(
            (attribute.value for attribute in event.attributes if attribute.key == key),  # type: ignore[attr-defined]
            None,
        )

    def test_text_response_records_the_cache_line(self) -> None:
        events = self.recorded_response_events([content_response('Hello', usage=VLLM_USAGE)])

        self.assertEqual(len(events), 1)
        self.assertEqual(self.attribute_value(events[0], 'Prompt Cache'), CACHE_LINE)

    def test_tool_round_records_its_own_cache_line(self) -> None:
        events = self.recorded_response_events([tool_call_response('echo', usage=VLLM_USAGE)])

        self.assertEqual(len(events), 1)
        self.assertEqual(self.attribute_value(events[0], 'Prompt Cache'), CACHE_LINE)

    def test_response_without_usage_records_no_cache_line(self) -> None:
        events = self.recorded_response_events([content_response('Hello')])

        self.assertEqual(len(events), 1)
        self.assertIsNone(self.attribute_value(events[0], 'Prompt Cache'))

    def test_tool_call_round_still_returns_its_intel(self) -> None:
        with mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            return_value=tool_call_response('echo', usage=VLLM_USAGE),
        ):
            connector = self.make_connector()
            intel = connector.prompt_to_intel(prompt='Hi')

        self.assertIsInstance(intel, ToolCallsIntel)
        self.assertEqual(connector.cache_summary, CACHE_LINE)
