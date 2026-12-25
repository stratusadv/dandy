import base64
from unittest import TestCase

from dandy.shared.exceptions import FileUsageError
from dandy.shared.media import (
    get_audio_format_from_base64_string,
    get_audio_mime_type_from_base64_string,
    get_image_format_from_base64_string,
    get_image_mime_type_from_base64_string,
)

_WAV_B64 = base64.b64encode(b'RIFF\x24\x00\x00\x00WAVEfmt ').decode('ascii')
_WEBP_B64 = base64.b64encode(b'RIFF\x24\x00\x00\x00WEBPVP8 ').decode('ascii')
_AVI_B64 = base64.b64encode(b'RIFF\x24\x00\x00\x00AVI LIST').decode('ascii')


class TestMediaUtils(TestCase):
    def test_get_image_mime_type_from_base64_string(self) -> None:
        self.assertEqual(get_image_mime_type_from_base64_string('JVBERi0'), 'application/pdf')
        self.assertEqual(get_image_mime_type_from_base64_string('R0lGODdh'), 'image/gif')
        self.assertEqual(get_image_mime_type_from_base64_string('R0lGODlh'), 'image/gif')
        self.assertEqual(get_image_mime_type_from_base64_string('iVBORw0KGgo'), 'image/png')
        self.assertEqual(get_image_mime_type_from_base64_string('/9j/'), 'image/jpeg')
        self.assertEqual(get_image_mime_type_from_base64_string(_WEBP_B64), 'image/webp')

        for non_image in ('random nonsense', _WAV_B64, _AVI_B64, 'UklGRgQ'):
            with self.subTest(sample=non_image), self.assertRaises(FileUsageError):
                get_image_mime_type_from_base64_string(non_image)

    def test_get_audio_mime_type_from_base64_string(self) -> None:
        self.assertEqual(get_audio_mime_type_from_base64_string('SUQzAAB'), 'audio/mp3')
        self.assertEqual(get_audio_mime_type_from_base64_string('SUQzBAAA'), 'audio/mp3')
        self.assertEqual(get_audio_mime_type_from_base64_string('//uQxA'), 'audio/mp3')
        self.assertEqual(get_audio_mime_type_from_base64_string('T2dnUwA'), 'audio/ogg')
        self.assertEqual(get_audio_mime_type_from_base64_string(_WAV_B64), 'audio/wav')
        self.assertEqual(get_audio_mime_type_from_base64_string('AAAAZGx'), 'audio/mp4')
        self.assertEqual(get_audio_mime_type_from_base64_string('//OyLz'), 'audio/mp4')
        self.assertEqual(get_audio_mime_type_from_base64_string('ZkxhQwAA'), 'audio/flac')

        for non_audio in ('random nonsense', _WEBP_B64, _AVI_B64, 'UklGRgQ'):
            with self.subTest(sample=non_audio), self.assertRaises(FileUsageError):
                get_audio_mime_type_from_base64_string(non_audio)

    def test_get_audio_format_names_the_wire_format_for_each_supported_audio(self) -> None:
        # The provider's `input_audio.format` vocabulary, not the MIME subtype.
        self.assertEqual(get_audio_format_from_base64_string('SUQzAAB'), 'mp3')
        self.assertEqual(get_audio_format_from_base64_string('T2dnUwA'), 'ogg')
        self.assertEqual(get_audio_format_from_base64_string(_WAV_B64), 'wav')
        self.assertEqual(get_audio_format_from_base64_string('//OyLz'), 'mp4')
        self.assertEqual(get_audio_format_from_base64_string('ZkxhQwAA'), 'flac')

    def test_get_image_format_from_base64_string(self) -> None:
        self.assertEqual(get_image_format_from_base64_string('iVBORw0KGgo'), 'png')
        self.assertEqual(get_image_format_from_base64_string('/9j/4AA'), 'jpeg')
        self.assertEqual(get_image_format_from_base64_string(_WEBP_B64), 'webp')
