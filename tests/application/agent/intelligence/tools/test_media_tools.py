from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.application.agent.intelligence.tools import (
    AUDIO_TOOLS,
    VISION_TOOLS,
    ListenAudioTool,
    ViewImageTool,
)
from dandy.application.agent.session import session
from dandy.domain.tool.tool import ToolResult

_PNG_BYTES = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
_JPEG_BYTES = b'\xff\xd8\xff\xe0\x00\x10JFIF'
_WEBP_BYTES = b'RIFF\x24\x00\x00\x00WEBPVP8 '
_PDF_BYTES = b'%PDF-1.4\n'
_WAV_BYTES = b'RIFF\x24\x00\x00\x00WAVEfmt '
_MP3_BYTES = b'ID3\x04\x00\x00\x00\x00\x00\x00'
_FLAC_BYTES = b'fLaC\x00\x00\x00\x22'


class TestMediaTools(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_media_tool_groups(self) -> None:
        self.assertEqual([tool().name for tool in VISION_TOOLS], ['view_image'])
        self.assertEqual([tool().name for tool in AUDIO_TOOLS], ['listen_audio'])
        self.assertFalse(ViewImageTool().can_mutate_state)
        self.assertFalse(ListenAudioTool().can_mutate_state)

    def test_view_image_returns_tool_result_for_supported_images(self) -> None:
        for filename, payload, expected_mime in [
            ('shot.png', _PNG_BYTES, 'image/png'),
            ('photo.jpg', _JPEG_BYTES, 'image/jpeg'),
            ('banner.webp', _WEBP_BYTES, 'image/webp'),
        ]:
            target_path = self.temp_directory_path / filename
            target_path.write_bytes(payload)

            result = ViewImageTool().handle(file_path=filename)

            self.assertIsInstance(result, ToolResult)
            assert isinstance(result, ToolResult)
            self.assertIn(expected_mime, result.text)
            self.assertEqual(result.image_file_paths, (target_path.resolve(),))
            self.assertEqual(result.audio_file_paths, ())

    def test_view_image_accepts_absolute_path_outside_project(self) -> None:
        with TemporaryDirectory() as external_directory:
            external_image = Path(external_directory) / 'capture.png'
            external_image.write_bytes(_PNG_BYTES)

            result = ViewImageTool().handle(file_path=str(external_image))

            self.assertIsInstance(result, ToolResult)
            assert isinstance(result, ToolResult)
            self.assertEqual(result.image_file_paths, (external_image.resolve(),))

    def test_view_image_rejects_missing_empty_pdf_and_non_image_files(self) -> None:
        missing = ViewImageTool().handle(file_path='missing.png')
        self.assertIsInstance(missing, str)
        self.assertIn('does not exist', missing)

        empty_path = self.temp_directory_path / 'empty.png'
        empty_path.write_bytes(b'')
        empty = ViewImageTool().handle(file_path='empty.png')
        self.assertIsInstance(empty, str)
        self.assertIn('is empty', empty)

        pdf_path = self.temp_directory_path / 'doc.pdf'
        pdf_path.write_bytes(_PDF_BYTES)
        pdf = ViewImageTool().handle(file_path='doc.pdf')
        self.assertIsInstance(pdf, str)
        self.assertIn('not a supported image', pdf)

        text_path = self.temp_directory_path / 'notes.txt'
        text_path.write_text('not an image', encoding='utf-8')
        text = ViewImageTool().handle(file_path='notes.txt')
        self.assertIsInstance(text, str)
        self.assertIn('Error', text)

    def test_listen_audio_returns_tool_result_for_supported_audio(self) -> None:
        for filename, payload, expected_mime in [
            ('clip.wav', _WAV_BYTES, 'audio/wav'),
            ('voice.mp3', _MP3_BYTES, 'audio/mp3'),
            ('lossless.flac', _FLAC_BYTES, 'audio/flac'),
        ]:
            target_path = self.temp_directory_path / filename
            target_path.write_bytes(payload)

            result = ListenAudioTool().handle(file_path=filename)

            self.assertIsInstance(result, ToolResult)
            assert isinstance(result, ToolResult)
            self.assertIn(expected_mime, result.text)
            self.assertEqual(result.audio_file_paths, (target_path.resolve(),))
            self.assertEqual(result.image_file_paths, ())

    def test_listen_audio_rejects_missing_empty_and_non_audio_files(self) -> None:
        missing = ListenAudioTool().handle(file_path='missing.wav')
        self.assertIsInstance(missing, str)
        self.assertIn('does not exist', missing)

        empty_path = self.temp_directory_path / 'empty.wav'
        empty_path.write_bytes(b'')
        empty = ListenAudioTool().handle(file_path='empty.wav')
        self.assertIsInstance(empty, str)
        self.assertIn('is empty', empty)

        text_path = self.temp_directory_path / 'notes.txt'
        text_path.write_text('not audio', encoding='utf-8')
        text = ListenAudioTool().handle(file_path='notes.txt')
        self.assertIsInstance(text, str)
        self.assertIn('Error', text)
