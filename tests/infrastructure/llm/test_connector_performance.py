import json
from unittest import TestCase, mock

from dandy.domain.intel.factory import IntelFactory
from dandy.domain.intel.intel import BaseIntel
from dandy.domain.tool.tool import BaseTool
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.infrastructure.llm.config import LlmConfig
from dandy.infrastructure.llm.connector import LlmConnector
from dandy.infrastructure.llm.fenced_json import extract_single_code_fence_body


class _AnswerIntel(BaseIntel):
    text: str


class _EchoTool(BaseTool):
    name = 'echo'
    description = 'Echo text back.'

    def handle(self, text: str) -> str:
        return text


def _content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


class TestLlmConnectorMemoryAndPerf(TestCase):
    def _make_connector(self) -> LlmConnector:
        return LlmConnector(
            recorder_event_id='test-connector-perf',
            llm_config=LlmConfig('DEFAULT'),
            intel_class=_AnswerIntel,
            system_prompt='System prompt.',
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_llm_config_http_request_intel_does_not_retain_payload(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = _content_response('{"text": "Hello"}')

        connector = self._make_connector()
        connector.prompt_to_intel(prompt='Hi')

        self.assertIsNone(connector.llm_config.http_request_intel.json_data)
        sent_request = mock_post_request.call_args.kwargs['request_intel']
        self.assertIsNot(sent_request, connector.llm_config.http_request_intel)
        self.assertIsNotNone(sent_request.json_data)

    def test_llm_config_reset_clears_http_request_json_data(self) -> None:
        config = LlmConfig('DEFAULT')
        config.http_request_intel.json_data = {'messages': ['large']}

        config.reset()

        self.assertIsNone(config.http_request_intel.json_data)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_tools_request_skips_json_schema_generation(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = _content_response('{"text": "Hello"}')
        # Warm the tool's own cached parameter schema so only connector schema work is measured.
        _EchoTool().to_function_dict()

        connector = self._make_connector()
        with mock.patch.object(
            IntelFactory,
            'intel_to_json_inc_ex_schema',
            wraps=IntelFactory.intel_to_json_inc_ex_schema,
        ) as spy_schema:
            connector.prompt_to_intel(prompt='Hi', tools=[_EchoTool])

        self.assertEqual(spy_schema.call_count, 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_fenced_json_response_does_not_call_json_loads(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = _content_response('```json\n{"text": "Fenced"}\n```')

        connector = self._make_connector()
        with mock.patch.object(json, 'loads', wraps=json.loads) as spy_loads:
            result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Fenced')
        self.assertEqual(spy_loads.call_count, 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_fenced_invalid_json_with_intel_object_retries_cleanly(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            _content_response('```json\n{not valid json}\n```'),
            _content_response('{"text": "Fixed"}'),
        ]

        connector = self._make_connector()
        result = connector.prompt_to_intel(prompt='Hi', intel_object=_AnswerIntel(text='old'))

        self.assertEqual(result.text, 'Fixed')
        self.assertEqual(mock_post_request.call_count, 2)

    def test_extract_single_code_fence_body_handles_single_and_multiple_fences(self) -> None:
        self.assertEqual(
            extract_single_code_fence_body('Preamble\n```json\n{"a": 1}\n```'), '{"a": 1}'
        )
        self.assertIsNone(extract_single_code_fence_body('plain text'))
        self.assertIsNone(extract_single_code_fence_body('```a\n1\n```\n```b\n2\n```'))
