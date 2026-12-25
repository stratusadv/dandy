from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.coding.coding_agent import CodingAgent
from dandy.application.agent.session import session
from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.shared.settings import settings
from tests.application.agent.intelligence.llm_responses import content_response, tool_call_response

_PNG_BYTES = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
_WAV_BYTES = b'RIFF\x24\x00\x00\x00WAVEfmt '


def _multi_tool_call_response(calls: list[tuple[str, str, str]]) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {
                                'id': call_id,
                                'type': 'function',
                                'function': {'name': tool_name, 'arguments': arguments},
                            }
                            for call_id, tool_name, arguments in calls
                        ],
                    }
                }
            ]
        },
    )


class TestCodingAgentMediaTools(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @staticmethod
    def _tool_names(agent: CodingAgent) -> set[str]:
        return {tool().name if isinstance(tool, type) else tool.name for tool in agent.tools}

    def test_media_tools_omitted_when_vision_and_audio_unset(self) -> None:
        with mock.patch.dict(settings.AGENT_CONFIG, {'VISION': None, 'AUDIO': None}):
            agent = CodingAgent()

        tool_names = self._tool_names(agent)
        system_prompt = agent.bot.llm.build_system_prompt()

        self.assertNotIn('view_image', tool_names)
        self.assertNotIn('listen_audio', tool_names)
        self.assertNotIn('view_image', system_prompt)
        self.assertNotIn('listen_audio', system_prompt)

    def test_media_tools_omitted_when_config_has_no_model(self) -> None:
        patched_agent_config = {**settings.AGENT_CONFIG, 'VISION': 'VISION', 'AUDIO': 'AUDIO'}
        patched_llm_configs = {
            **settings.LLM_CONFIGS,
            'VISION': {'MODEL': ''},
            'AUDIO': {'MODEL': None},
        }

        with (
            mock.patch.dict(settings.AGENT_CONFIG, patched_agent_config, clear=True),
            mock.patch.dict(settings.LLM_CONFIGS, patched_llm_configs, clear=True),
        ):
            agent = CodingAgent()

        tool_names = self._tool_names(agent)
        self.assertNotIn('view_image', tool_names)
        self.assertNotIn('listen_audio', tool_names)

    def test_vision_enabled_only_when_vision_model_assigned(self) -> None:
        with mock.patch.dict(settings.AGENT_CONFIG, {'VISION': 'VISION', 'AUDIO': None}):
            agent = CodingAgent()

        tool_names = self._tool_names(agent)
        system_prompt = agent.bot.llm.build_system_prompt()

        self.assertIn('view_image', tool_names)
        self.assertNotIn('listen_audio', tool_names)
        self.assertIn('view_image', system_prompt)
        self.assertIn('screenshot', system_prompt)
        self.assertNotIn('listen_audio', system_prompt)

    def test_audio_enabled_only_when_audio_model_assigned(self) -> None:
        with mock.patch.dict(settings.AGENT_CONFIG, {'VISION': None, 'AUDIO': 'AUDIO'}):
            agent = CodingAgent()

        tool_names = self._tool_names(agent)
        system_prompt = agent.bot.llm.build_system_prompt()

        self.assertIn('listen_audio', tool_names)
        self.assertNotIn('view_image', tool_names)
        self.assertIn('listen_audio', system_prompt)
        self.assertNotIn('view_image', system_prompt)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_parallel_view_image_and_read_file_places_image_user_message_after_all_tool_results(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        (self.temp_directory_path / 'screen.png').write_bytes(_PNG_BYTES)
        (self.temp_directory_path / 'notes.txt').write_text('hello', encoding='utf-8')

        mock_post_request.side_effect = [
            _multi_tool_call_response(
                [
                    ('call_img', 'view_image', '{"file_path": "screen.png"}'),
                    ('call_txt', 'read_file', '{"file_path": "notes.txt"}'),
                ]
            ),
            content_response('{"text": "Inspected screenshot and notes."}'),
        ]

        with mock.patch.dict(settings.AGENT_CONFIG, {'VISION': 'VISION'}):
            agent = CodingAgent()
            result = agent.turn('Check screen.png and notes.txt')

        self.assertEqual(result.text, 'Inspected screenshot and notes.')

        second_request = mock_post_request.call_args_list[1].kwargs['request_intel']
        messages = second_request.json_data['messages']
        roles = [message['role'] for message in messages]

        self.assertEqual(roles, ['system', 'user', 'assistant', 'tool', 'tool', 'user'])
        self.assertEqual(messages[3]['tool_call_id'], 'call_img')
        self.assertEqual(messages[4]['tool_call_id'], 'call_txt')

        media_parts = messages[5]['content']
        image_parts = [part for part in media_parts if part['type'] == 'image_url']
        self.assertEqual(len(image_parts), 1)
        self.assertTrue(image_parts[0]['image_url']['url'].startswith('data:image/png;base64,'))

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_listen_audio_injects_audio_user_message_after_tool_result(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        (self.temp_directory_path / 'sample.wav').write_bytes(_WAV_BYTES)

        mock_post_request.side_effect = [
            tool_call_response('listen_audio', '{"file_path": "sample.wav"}'),
            content_response('{"text": "Heard the audio clip."}'),
        ]

        with mock.patch.dict(settings.AGENT_CONFIG, {'AUDIO': 'AUDIO'}):
            agent = CodingAgent()
            result = agent.turn('Listen to sample.wav')

        self.assertEqual(result.text, 'Heard the audio clip.')

        second_request = mock_post_request.call_args_list[1].kwargs['request_intel']
        messages = second_request.json_data['messages']
        roles = [message['role'] for message in messages]

        self.assertEqual(roles, ['system', 'user', 'assistant', 'tool', 'user'])
        audio_parts = [part for part in messages[4]['content'] if part['type'] == 'input_audio']
        self.assertEqual(len(audio_parts), 1)
        self.assertEqual(audio_parts[0]['input_audio']['format'], 'wav')
