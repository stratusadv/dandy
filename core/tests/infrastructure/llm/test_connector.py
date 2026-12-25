import copy
from unittest import TestCase, mock

from dandy.domain.intel.intel import BaseIntel, DefaultIntel
from dandy.domain.message.history import MessageHistory
from dandy.domain.request.exceptions import LlmExternalError, LlmUsageError
from dandy.domain.request.request import LlmRequestBody
from dandy.domain.tool.intel import ToolCallsIntel
from dandy.domain.tool.tool import BaseTool
from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.infrastructure.llm.config import LlmConfig
from dandy.infrastructure.llm.connector import LlmConnector
from dandy.infrastructure.llm.fenced_json import extract_code_fence_json_body
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.settings import settings


class AnswerIntel(BaseIntel):
    text: str


class EchoTool(BaseTool):
    name = 'echo'
    description = 'Echo text back.'

    def handle(self, text: str) -> str:
        return text


TOOL_ARGUMENTS_REJECTION = (
    'HttpConnector request rejected: status code 400 with the following message '
    'Bad Request and body text litellm.BadRequestError: Assistant tool call '
    'function.arguments must be valid JSON. '
    '(the endpoint rejected the request itself, so repeating it cannot help)'
)

TOOL_NAME_REJECTION = (
    'HttpConnector request rejected: status code 400 with the following message '
    'Bad Request and body text litellm.BadRequestError: Hosted_vllmException - '
    'Value error, tool_calls[0]: function.name is required '
    '(the endpoint rejected the request itself, so repeating it cannot help)'
)


def nameless_tool_call_response(arguments: str) -> HttpResponseIntel:
    """The shape a stream produces when the provider never sent a name or id."""
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {'type': 'function', 'function': {'name': '', 'arguments': arguments}}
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


def tool_call_response(name: str, arguments: str, content: str | None = None) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': content,
                        'tool_calls': [
                            {'id': 'call_1', 'function': {'name': name, 'arguments': arguments}}
                        ],
                    }
                }
            ]
        },
    )


def empty_response(finish_reason: str | None = None) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={'choices': [{'message': {'content': None}, 'finish_reason': finish_reason}]},
    )


def message_roles(request_intel: LlmRequestBody) -> list[str]:
    return [message['role'] for message in request_intel.json_data['messages']]


class TestLlmConnector(TestCase):
    def setUp(self) -> None:
        # measured: empty-response retries pause on the backoff; the suite pins it
        # to 0 so it never really sleeps.
        backoff_patch = mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=0)
        backoff_patch.start()
        self.addCleanup(backoff_patch.stop)

    def make_connector(
        self, intel_class: type | None = None, system_prompt: str = 'System prompt.'
    ) -> LlmConnector:
        return LlmConnector(
            recorder_event_id='test-connector',
            llm_config=LlmConfig('DEFAULT'),
            intel_class=intel_class,
            system_prompt=system_prompt,
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_prepends_system_message_on_empty_history(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Hello')
        self.assertEqual(
            message_roles(mock_post_request.call_args.kwargs['request_intel']), ['system', 'user']
        )
        self.assertEqual(connector.request_body.messages[0].text_content, 'System prompt.')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_appends_assistant_message_after_success(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='Hi')

        roles = [message.role for message in connector.request_body.messages]
        self.assertEqual(roles, ['system', 'user', 'assistant'])
        self.assertEqual(connector.request_body.messages[2].text_content, '{"text": "Hello"}')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_does_not_duplicate_leading_system_message(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        history = MessageHistory()
        history.add_message(role='system', text='Custom system')
        history.add_message(role='user', text='Earlier question')

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='New question', message_history=history)

        roles = message_roles(mock_post_request.call_args.kwargs['request_intel'])
        self.assertEqual(roles, ['system', 'user', 'user'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_prepends_system_when_history_has_no_system(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        history = MessageHistory()
        history.add_message(role='user', text='Earlier question')

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='New question', message_history=history)

        roles = message_roles(mock_post_request.call_args.kwargs['request_intel'])
        self.assertEqual(roles, ['system', 'user', 'user'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_attaches_falsy_empty_history_when_replacing(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        history = MessageHistory()
        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(
            prompt='Hi', message_history=history, replace_message_history=True
        )

        self.assertIs(connector.request_body.messages, history)
        self.assertEqual([message.role for message in history], ['system', 'user', 'assistant'])

    def test_prompt_to_intel_requires_at_least_one_user_message(self) -> None:
        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmUsageError):
            connector.prompt_to_intel(prompt=None)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_fenced_json_response_is_validated(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response(
            'Here is the answer:\n```javascript\n{"text": "Fenced"}\n```'
        )

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Fenced')
        self.assertEqual(mock_post_request.call_count, 1)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_retries_when_fenced_body_fails_validation(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response('```javascript\n{"wrong": 1}\n```'),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 2)
        retry_message_text = (
            mock_post_request.call_args_list[1]
            .kwargs['request_intel']
            .json_data['messages'][-1]['content'][0]['text']
        )
        self.assertIn('The JSON in the response you provided was not valid', retry_message_text)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_ignores_non_json_code_fences(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response('```python\nprint("hello")\n```'),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 2)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_default_intel_falls_back_to_prose(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('Just some plain prose, no JSON here.')

        connector = self.make_connector(intel_class=DefaultIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertIsInstance(result, DefaultIntel)
        self.assertEqual(result.text, 'Just some plain prose, no JSON here.')
        self.assertEqual(mock_post_request.call_count, 1)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_default_intel_retries_on_wrong_key_json(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response('{"message": "not the right key"}'),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=DefaultIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 2)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_default_intel_retries_on_empty_response(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response(''),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=DefaultIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 2)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_empty_completion_retry_does_not_blame_the_json(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        # verified-live: the connector mutates one shared request intel, so each
        # round's messages must be deep-copied as they go past.
        sent: list[list[dict]] = []

        def respond(request_intel):
            first_attempt = not sent
            sent.append(copy.deepcopy(request_intel.json_data['messages']))

            if first_attempt:
                return empty_response('length')

            return content_response('{"text": "ok"}')

        mock_post_request.side_effect = respond

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result.text, 'ok')

        retry_prompt = sent[-1][-1]
        prompt_text = retry_prompt['content'][0]['text']

        self.assertEqual(retry_prompt['role'], 'user')
        self.assertIn('arrived empty', prompt_text)
        self.assertIn('length', prompt_text)
        self.assertNotIn('not valid', prompt_text)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_repeated_empty_responses_report_the_finish_reason(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            empty_response('length'),
            empty_response('length'),
            empty_response('length'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmExternalError) as context:
            connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(mock_post_request.call_count, 3)
        self.assertIn('empty responses', str(context.exception))
        self.assertIn('max_completion_tokens', str(context.exception))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_failed_request_leaves_no_retry_scaffolding_in_the_history(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('still not valid')

        connector = self.make_connector(intel_class=AnswerIntel)
        history = MessageHistory()

        with self.assertRaises(LlmExternalError):
            connector.prompt_to_intel(
                prompt='Hi', message_history=history, replace_message_history=True
            )

        self.assertEqual([message.role for message in history], ['system', 'user'])
        self.assertNotIn('not valid', str(history.messages))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_response_without_a_completion_choice_raises_a_clear_error(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = HttpResponseIntel(
            status_code=200, json_data={'error': {'message': 'overloaded'}}
        )

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmExternalError) as context:
            connector.prompt_to_intel(prompt='Hi')

        self.assertIn('no completion choice', str(context.exception))
        self.assertIn('overloaded', str(context.exception))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_retry_exhaustion_raises_recoverable_error(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('still not valid')

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmExternalError) as context:
            connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(mock_post_request.call_count, 3)
        self.assertIn('after 2 attempts', str(context.exception))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_retry_exhaustion_with_zero_retry_count(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('still not valid')

        new_configs = copy.deepcopy(settings.LLM_CONFIGS)
        new_configs['DEFAULT']['PROMPT_RETRY_COUNT'] = 0

        with mock.patch.object(settings, 'LLM_CONFIGS', new_configs):
            connector = LlmConnector(
                recorder_event_id='test-connector',
                llm_config=LlmConfig('DEFAULT'),
                intel_class=AnswerIntel,
                system_prompt='System prompt.',
            )

            with self.assertRaises(LlmExternalError) as context:
                connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(mock_post_request.call_count, 1)
        self.assertIn('after 0 attempts', str(context.exception))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_sets_tools_and_clears_response_format(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='Hi', tools=[EchoTool], tool_choice='auto')

        request_intel = mock_post_request.call_args.kwargs['request_intel']
        self.assertEqual(request_intel.json_data['tools'][0]['function']['name'], 'echo')
        self.assertEqual(request_intel.json_data['tool_choice'], 'auto')
        self.assertNotIn('response_format', request_intel.json_data)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_keeps_response_format_without_tools(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='Hi')

        request_intel = mock_post_request.call_args.kwargs['request_intel']
        self.assertIn('response_format', request_intel.json_data)
        self.assertNotIn('tools', request_intel.json_data)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_restores_response_format_after_tool_call_without_reset(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response('{"text": "Tool turn"}'),
            content_response('{"text": "Structured turn"}'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        connector.prompt_to_intel(prompt='First', tools=[EchoTool], tool_choice='auto')
        first_request = mock_post_request.call_args_list[0].kwargs['request_intel']
        self.assertNotIn('response_format', first_request.json_data)

        result = connector.prompt_to_intel(prompt='Second', tools=None)
        second_request = mock_post_request.call_args_list[1].kwargs['request_intel']

        self.assertEqual(result.text, 'Structured turn')
        self.assertIn('response_format', second_request.json_data)
        self.assertEqual(second_request.json_data['response_format']['type'], 'json_schema')
        self.assertIn(
            'text',
            second_request.json_data['response_format']['json_schema']['schema']['properties'],
        )
        self.assertNotIn('tools', second_request.json_data)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_returns_tool_calls_intel(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = tool_call_response(
            'echo', '{"text": "hi"}', content='Echos are coming.'
        )

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(
            prompt='Hi', tools=[EchoTool], replace_message_history=True
        )

        self.assertIsInstance(result, ToolCallsIntel)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].id, 'call_1')
        self.assertEqual(result[0].name, 'echo')
        self.assertEqual(result[0].arguments, '{"text": "hi"}')
        self.assertEqual(result.summary, 'Echos are coming.')

        last_message = connector.request_body.messages[-1]
        self.assertEqual(last_message.role, 'assistant')
        self.assertEqual(last_message.tool_calls[0]['function']['name'], 'echo')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_rejects_both_intel_class_and_intel_object(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        connector = self.make_connector()

        with self.assertRaises(LlmUsageError):
            connector.prompt_to_intel(
                prompt='Hi', intel_class=AnswerIntel, intel_object=AnswerIntel(text='x')
            )

        self.assertEqual(mock_post_request.call_count, 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_rejects_missing_intel_class(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        connector = self.make_connector()

        with self.assertRaises(LlmUsageError):
            connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(mock_post_request.call_count, 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_prompt_to_intel_uses_constructor_intel_class_when_none_given(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertIsInstance(result, AnswerIntel)

    def test_has_retry_attempts_available_tracks_attempts(self) -> None:
        connector = self.make_connector()

        self.assertTrue(connector.has_retry_attempts_available)

        connector.prompt_retry_attempt = 1
        self.assertTrue(connector.has_retry_attempts_available)

        connector.prompt_retry_attempt = 2
        self.assertFalse(connector.has_retry_attempts_available)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_reset_clears_request_body_messages(self, mock_post_request: mock.MagicMock) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector(intel_class=AnswerIntel)
        connector.prompt_to_intel(prompt='Hi')
        self.assertGreater(len(connector.request_body.messages), 0)

        connector.reset()

        self.assertEqual(len(connector.request_body.messages), 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_stored_tool_call_never_keeps_malformed_arguments(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = tool_call_response('echo', '{"text": "hi')

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result[0].arguments, '{"text": "hi')

        stored = [message for message in connector.request_body.messages if message.tool_calls]

        self.assertEqual(stored[0].tool_calls[0]['function']['arguments'], '{}')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_rejected_tool_call_history_is_repaired_and_retried(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        history.add_message(
            role='assistant',
            tool_calls=[
                {
                    'id': 'call_1',
                    'type': 'function',
                    'function': {'name': 'echo', 'arguments': '{"text": "hi'},
                }
            ],
        )
        history.add_message(role='user', text='And now?')

        sent: list[list[dict]] = []

        def respond(request_intel):
            sent.append(copy.deepcopy(request_intel.json_data['messages']))

            if len(sent) == 1:
                raise HttpConnectorError(TOOL_ARGUMENTS_REJECTION)

            return content_response('{"text": "ok"}')

        mock_post_request.side_effect = respond

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(
            prompt='Hi', message_history=history, replace_message_history=True
        )

        self.assertEqual(result.text, 'ok')
        self.assertEqual(mock_post_request.call_count, 2)
        self.assertEqual(sent[-1][1]['tool_calls'][0]['function']['arguments'], '{}')
        self.assertEqual(history.messages[1].tool_calls[0]['function']['arguments'], '{}')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_an_unrepairable_rejection_still_fails(self, mock_post_request: mock.MagicMock) -> None:
        mock_post_request.side_effect = HttpConnectorError(TOOL_ARGUMENTS_REJECTION)

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(HttpConnectorError):
            connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(mock_post_request.call_count, 1)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_nameless_and_idless_call_is_stored_wire_safe(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = nameless_tool_call_response('{"file_path": "a.py"}')

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(prompt='Hi')

        self.assertEqual(result[0].name, 'unknown_tool')
        self.assertTrue(result[0].id)

        stored = [message for message in connector.request_body.messages if message.tool_calls]
        stored_call = stored[0].tool_calls[0]

        self.assertEqual(stored_call['function']['name'], 'unknown_tool')
        self.assertEqual(stored_call['function']['arguments'], '{"file_path": "a.py"}')
        self.assertEqual(stored_call['id'], result[0].id)
        self.assertEqual(stored_call['type'], 'function')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_a_history_rejected_for_an_empty_name_is_repaired_and_retried(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        history.add_message(
            role='assistant',
            tool_calls=[
                {
                    'type': 'function',
                    'function': {
                        'name': '',
                        'arguments': '{"file_path": "web-app/system/development/urls.py"}',
                    },
                }
            ],
        )
        history.add_message(role='tool', text='Tool "" does not exist.')

        sent: list[list[dict]] = []

        def respond(request_intel):
            sent.append(copy.deepcopy(request_intel.json_data['messages']))

            if len(sent) == 1:
                raise HttpConnectorError(TOOL_NAME_REJECTION)

            return content_response('{"text": "ok"}')

        mock_post_request.side_effect = respond

        connector = self.make_connector(intel_class=AnswerIntel)

        result = connector.prompt_to_intel(
            prompt='Hi', message_history=history, replace_message_history=True
        )

        self.assertEqual(result.text, 'ok')
        self.assertEqual(mock_post_request.call_count, 2)

        replayed = sent[-1]
        repaired_call = replayed[1]['tool_calls'][0]

        self.assertEqual(repaired_call['function']['name'], 'unknown_tool')
        self.assertTrue(repaired_call['id'])
        self.assertEqual(replayed[2]['tool_call_id'], repaired_call['id'])
        self.assertEqual(history.messages[1].tool_calls[0]['function']['name'], 'unknown_tool')
        self.assertEqual(history.messages[2].tool_call_id, repaired_call['id'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_reused_connector_gets_full_empty_completion_retry_budget_after_exhaustion(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            empty_response('stop'),
            empty_response('stop'),
            empty_response('stop'),
            empty_response('stop'),
            empty_response('stop'),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmExternalError):
            connector.prompt_to_intel(prompt='First')

        self.assertEqual(mock_post_request.call_count, 3)

        result = connector.prompt_to_intel(prompt='Second')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 6)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_reused_connector_gets_full_validation_retry_budget_after_exhaustion(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.side_effect = [
            content_response('not json'),
            content_response('not json'),
            content_response('not json'),
            content_response('not json'),
            content_response('not json'),
            content_response('{"text": "Recovered"}'),
        ]

        connector = self.make_connector(intel_class=AnswerIntel)

        with self.assertRaises(LlmExternalError):
            connector.prompt_to_intel(prompt='First')

        self.assertEqual(mock_post_request.call_count, 3)

        result = connector.prompt_to_intel(prompt='Second')

        self.assertEqual(result.text, 'Recovered')
        self.assertEqual(mock_post_request.call_count, 6)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_http_or_stop_error_mid_retry_rolls_back_retry_scaffolding(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        for error in (HttpConnectorError('503'), RunStoppedError('stopped')):
            with self.subTest(error=type(error).__name__):
                mock_post_request.reset_mock()
                mock_post_request.side_effect = [content_response('not valid'), error]

                connector = self.make_connector(intel_class=AnswerIntel)
                history = MessageHistory()

                with self.assertRaises(type(error)):
                    connector.prompt_to_intel(
                        prompt='Hi', message_history=history, replace_message_history=True
                    )

                self.assertEqual([message.role for message in history], ['system', 'user'])
                self.assertNotIn('not valid', str(history.messages))
                self.assertEqual(connector.prompt_retry_attempt, 0)
                self.assertEqual(connector.empty_completion_attempt, 0)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_response_with_missing_or_null_message_raises_clear_error(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        for choice in ({}, {'message': None}, {'message': 'not-a-dict'}):
            with self.subTest(choice=choice):
                mock_post_request.return_value = HttpResponseIntel(
                    status_code=200, json_data={'choices': [choice]}
                )

                connector = self.make_connector(intel_class=AnswerIntel)

                with self.assertRaises(LlmExternalError) as context:
                    connector.prompt_to_intel(prompt='Hi')

                self.assertIn('no completion choice', str(context.exception))


class TestLlmConnectorStreamFlag(TestCase):
    def make_connector(self) -> LlmConnector:
        return LlmConnector(
            recorder_event_id='test-stream',
            llm_config=LlmConfig('DEFAULT'),
            intel_class=AnswerIntel,
            system_prompt='System prompt.',
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_the_stream_flag_reaches_the_wire_body_and_the_transport(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        connector = self.make_connector()
        connector.prompt_to_intel(prompt='Hi')

        request_intel = mock_post_request.call_args.kwargs['request_intel']

        self.assertTrue(request_intel.stream)
        self.assertTrue(request_intel.json_data['stream'])

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_disabling_the_setting_turns_both_flags_off(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        mock_post_request.return_value = content_response('{"text": "Hello"}')

        with mock.patch.object(settings, 'LLM_STREAM_RESPONSES', new=False):
            connector = self.make_connector()
            connector.prompt_to_intel(prompt='Hi')

        request_intel = mock_post_request.call_args.kwargs['request_intel']

        self.assertFalse(request_intel.stream)
        self.assertFalse(request_intel.json_data['stream'])


class TestExtractCodeFenceJsonBody(TestCase):
    def test_single_fence_with_valid_json_returns_body(self) -> None:
        response = 'Preamble line.\n```javascript\n{"text": "hi"}\n```'

        self.assertEqual(extract_code_fence_json_body(response), '{"text": "hi"}')

    def test_single_tilde_fence_with_valid_json_returns_body(self) -> None:
        response = '~~~json\n{"text": "hi"}\n~~~'

        self.assertEqual(extract_code_fence_json_body(response), '{"text": "hi"}')

    def test_no_fence_returns_none(self) -> None:
        self.assertIsNone(extract_code_fence_json_body('{"text": "hi"}'))

    def test_multiple_fences_returns_none(self) -> None:
        response = '```json\n{"text": "hi"}\n```\n```\nmore\n```'

        self.assertIsNone(extract_code_fence_json_body(response))

    def test_fence_with_invalid_json_returns_none(self) -> None:
        response = '```python\nprint("hello")\n```'

        self.assertIsNone(extract_code_fence_json_body(response))
