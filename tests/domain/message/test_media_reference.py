import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.agent import Agent
from dandy.application.agent.attachments import ATTACHMENT_KIND_IMAGE, TurnAttachment
from dandy.domain.message.media import (
    MEDIA_ENCODE_CACHE_ENTRY_LIMIT,
    _EncodedFileCache,
    audio_data_from_path,
    audio_payload_length_from_path,
    base64_length_for_file_size,
    image_data_uri_from_path,
)
from dandy.domain.message.message import Message
from dandy.domain.message.history import MessageHistory
from dandy.domain.tokens.estimate import get_estimated_token_count_for_audio_length
from dandy.shared.files import encode_file_to_base64
from tests.application.agent.intelligence.llm_responses import content_response
from tests.application.tool.intelligence.tools import ToolBot, WeatherTool

_MINI_PNG_BYTES = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=='
)
_MINI_WAV_BYTES = (
    b'RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00'
    b'\x11\x81\x02\x00\x22\x42\x04\x00\x04\x00\x10\x00data\x00\x00\x00\x00'
)


class _CacheIsolatedTestCase(TestCase):
    def setUp(self) -> None:
        from dandy.domain.message import media

        self.media_module = media
        self.original_entries = media._encoded_files._entries
        media._encoded_files.clear()
        self.addCleanup(media._encoded_files.clear)
        self.addCleanup(setattr, media._encoded_files, '_entries', self.original_entries)


class TestMediaPartsStorePaths(_CacheIsolatedTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)

    def _image(self, name: str = 'shot.png') -> Path:
        path = self.base_path / name
        path.write_bytes(_MINI_PNG_BYTES)

        return path

    def test_image_part_carries_the_path_not_the_payload(self) -> None:
        message = Message(role='user')
        message.add_content_from_image_file_path(self._image())

        self.assertEqual(message.content[0].media_path, str(self.base_path / 'shot.png'))
        self.assertNotIn('base64', message.model_dump_json())
        self.assertEqual(message.text_content, '')

    def test_wire_dump_carries_the_data_uri(self) -> None:
        message = Message(role='user')
        image_path = self._image()
        message.add_content_from_text('what is in this image?')
        message.add_content_from_image_file_path(image_path)

        content = message.model_dump()['content']

        self.assertEqual(content[1]['type'], 'image_url')
        self.assertEqual(
            content[1]['image_url']['url'],
            f'data:image/png;base64,{encode_file_to_base64(image_path)}',
        )
        self.assertEqual(content[0]['text'], 'what is in this image?')

    def test_deleted_file_degrades_to_a_text_placeholder(self) -> None:
        image_path = self._image()
        message = Message(role='user')
        message.add_content_from_image_file_path(image_path)
        image_path.unlink()

        content = message.model_dump()['content']

        self.assertEqual(content[0]['type'], 'text')
        self.assertIn('could not be read', content[0]['text'])
        self.assertIn('shot.png', content[0]['text'])

    def test_unreadable_audio_degrades_to_a_text_placeholder(self) -> None:
        audio_path = self.base_path / 'clip.wav'
        message = Message(role='user')
        message.add_content_from_input_audio_file_path(audio_path)

        content = message.model_dump()['content']

        self.assertEqual(content[0]['type'], 'text')
        self.assertIn('audio file at', content[0]['text'])

    def test_path_part_estimates_tokens_from_the_file_on_disk(self) -> None:
        message = Message(role='user')
        message.add_content_from_input_audio_file_path(self._audio())

        self.assertGreater(
            message.estimated_token_count,
            get_estimated_token_count_for_audio_length(
                base64_length_for_file_size(len(_MINI_WAV_BYTES))
            ),
        )

    def test_history_estimate_ignores_media_bytes_in_the_message_body(self) -> None:
        history = MessageHistory()
        history.add_message(role='user', text='look', image_file_paths=[self._image()])

        self.assertLess(history.messages[0].estimated_token_count, 900)
        self.assertNotIn('base64', history.model_dump_json())

    def _audio(self, name: str = 'clip.wav') -> Path:
        path = self.base_path / name
        path.write_bytes(_MINI_WAV_BYTES)

        return path

    def test_audio_part_wire_dump_carries_payload_and_format(self) -> None:
        message = Message(role='user')
        message.add_content_from_input_audio_file_path(self._audio())

        part = message.model_dump()['content'][0]

        self.assertEqual(part['type'], 'input_audio')
        self.assertEqual(part['input_audio']['data'], encode_file_to_base64(self._audio()))
        self.assertEqual(part['input_audio']['format'], 'wav')


class TestEncodedFileCache(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)
        self.cache = _EncodedFileCache(entry_limit=2, byte_limit=1_000)

    def _file(self, name: str, payload: bytes) -> Path:
        path = self.base_path / name
        path.write_bytes(payload)

        return path

    def test_entry_limit_drops_oldest(self) -> None:
        first = self._file('a.bin', b'one')
        second = self._file('b.bin', b'two')
        third = self._file('c.bin', b'three')

        self.cache.put(('a', 1, 3), 'one')
        self.cache.put(('b', 1, 3), 'two')
        self.cache.put(('c', 1, 5), 'three')

        self.assertIsNone(self.cache.get(('a', 1, 3)))
        self.assertEqual(self.cache.get(('c', 1, 5)), 'three')
        self.assertEqual(len(self.cache._entries), 2)
        self.assertTrue(first.is_file() and second.is_file() and third.is_file())

    def test_byte_limit_evicts_until_under(self) -> None:
        self.cache.put(('a', 1, 600), 'x' * 600)
        self.cache.put(('b', 1, 600), 'y' * 600)

        self.assertEqual(len(self.cache._entries), 1)
        self.assertIsNone(self.cache.get(('a', 1, 600)))

    def test_oversized_payload_is_not_retained(self) -> None:
        self.cache.put(('a', 1, 2_000), 'x' * 2_000)

        self.assertEqual(len(self.cache._entries), 0)

    def test_get_marks_the_entry_recently_used(self) -> None:
        self.cache.put(('a', 1, 3), 'one')
        self.cache.put(('b', 1, 3), 'two')
        self.cache.get(('a', 1, 3))
        self.cache.put(('c', 1, 3), 'three')

        self.assertIsNotNone(self.cache.get(('a', 1, 3)))
        self.assertIsNone(self.cache.get(('b', 1, 3)))

    def test_default_entry_limit_is_small(self) -> None:
        self.assertLessEqual(MEDIA_ENCODE_CACHE_ENTRY_LIMIT, 8)


class TestEncodeCacheBehaviour(_CacheIsolatedTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)

    def test_a_changed_file_is_reencoded(self) -> None:
        path = self.base_path / 'shot.png'
        path.write_bytes(_MINI_PNG_BYTES)

        first = image_data_uri_from_path(path)
        path.write_bytes(_MINI_PNG_BYTES + b'trailing')
        second = image_data_uri_from_path(path)

        self.assertIsNotNone(first)
        self.assertNotEqual(first, second)

    def test_a_missing_file_returns_none(self) -> None:
        self.assertIsNone(image_data_uri_from_path(self.base_path / 'gone.png'))
        self.assertIsNone(audio_data_from_path(self.base_path / 'gone.wav'))
        self.assertEqual(audio_payload_length_from_path(self.base_path / 'gone.wav'), 0)

    def test_a_file_that_is_not_the_expected_media_returns_none(self) -> None:
        path = self.base_path / 'notes.png'
        path.write_text('this is prose, not a PNG')

        self.assertIsNone(image_data_uri_from_path(path))

    def test_encoding_happens_once_per_request_cycle(self) -> None:
        path = self.base_path / 'shot.png'
        path.write_bytes(_MINI_PNG_BYTES)

        with mock.patch(
            'dandy.domain.message.media.encode_file_to_base64', wraps=encode_file_to_base64
        ) as encode:
            image_data_uri_from_path(path)
            image_data_uri_from_path(path)

        self.assertEqual(encode.call_count, 1)


class TestSessionsStorePathsOnly(_CacheIsolatedTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)

    def test_session_snapshot_carries_no_base64_and_resume_still_sends_media(self) -> None:
        image_path = self.base_path / 'shot.png'
        image_path.write_bytes(_MINI_PNG_BYTES)
        agent = Agent(ToolBot(), tools=[WeatherTool()])
        agent.bot.reset()

        with mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response'
        ) as mock_post_request:
            mock_post_request.side_effect = [
                content_response('{"text": "A red dot.", "done": true}')
            ]
            agent.turn(
                'what is in this image?',
                attachments=[TurnAttachment(source_path=image_path, kind=ATTACHMENT_KIND_IMAGE)],
            )

            wire_messages = (
                mock_post_request.call_args_list[0].kwargs['request_intel'].json_data['messages']
            )
            snapshot_json = agent.save_session_json()

        self.assertTrue(
            any(
                'data:image/png;base64,' in str(message)
                for message in wire_messages
                if message['role'] == 'user'
            )
        )
        self.assertNotIn('base64', snapshot_json)
        self.assertIn('shot.png', snapshot_json)

        fresh_agent = Agent(ToolBot(), tools=[WeatherTool()])
        fresh_agent.load_session_json(snapshot_json)

        user_message = next(
            message for message in fresh_agent.history.messages if message.role == 'user'
        )
        stored_part = user_message.content[1]
        self.assertEqual(stored_part.media_path, str(image_path))

        with mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response'
        ) as mock_post_request:
            mock_post_request.side_effect = [
                content_response('{"text": "Still a red dot.", "done": true}')
            ]
            fresh_agent.turn('and now?')
            resumed_wire = (
                mock_post_request.call_args_list[0].kwargs['request_intel'].json_data['messages']
            )

        self.assertTrue(any('data:image/png;base64,' in str(message) for message in resumed_wire))
