from __future__ import annotations

import base64
import binascii

from dandy.shared.exceptions import FileUsageError

# Ordered longest-prefix-first so shorter prefixes (e.g. '//') never shadow
# longer ones (e.g. '//O').
_BASE64_AUDIO_MIME_SIGNATURES = tuple(
    sorted(
        {
            'SUQz': 'audio/mp3',
            '//': 'audio/mp3',
            'T2dnU': 'audio/ogg',
            'AAAAZ': 'audio/mp4',
            '//O': 'audio/mp4',
            'ZkxhQw': 'audio/flac',
        }.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)

_BASE64_IMAGE_MIME_SIGNATURES = tuple(
    sorted(
        {
            'JVBERi0': 'application/pdf',
            'R0lGODdh': 'image/gif',
            'R0lGODlh': 'image/gif',
            'iVBORw0KGgo': 'image/png',
            '/9j/': 'image/jpeg',
        }.items(),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)

# The OpenAI chat-completions `input_audio.format` values the provider accepts.
# A MIME type's subtype is usually one of them, but JPEG spells `jpeg` in the
# wire vocabulary while the sniffed MIME is `jpg`, so the mapping names the
# handful of exceptions rather than trusting the subtype.
_AUDIO_FORMAT_BY_MIME_TYPE = {
    'audio/mp3': 'mp3',
    'audio/mpeg': 'mp3',
    'audio/mp4': 'mp4',
    'audio/m4a': 'm4a',
    'audio/wav': 'wav',
    'audio/x-wav': 'wav',
    'audio/ogg': 'ogg',
    'audio/flac': 'flac',
}


def _decode_riff_subtype(base64_string: str) -> bytes | None:
    if not base64_string.startswith('UklGR') or len(base64_string) < 16:
        return None

    try:
        header = base64.b64decode(base64_string[:16], validate=True)
    except (binascii.Error, ValueError):
        return None

    if len(header) >= 12 and header[:4] == b'RIFF':
        return header[8:12]

    return None


def get_audio_format_from_base64_string(base64_string: str) -> str:
    mime_type = get_audio_mime_type_from_base64_string(base64_string)

    return _AUDIO_FORMAT_BY_MIME_TYPE.get(mime_type, mime_type.partition('/')[2])


def get_audio_mime_type_from_base64_string(base64_string: str) -> str:
    if _decode_riff_subtype(base64_string) == b'WAVE':
        return 'audio/wav'

    for signature, mime_type in _BASE64_AUDIO_MIME_SIGNATURES:
        if base64_string.startswith(signature):
            return mime_type

    message = 'Unable to determine audio format from base64 string'
    raise FileUsageError(message)


def get_image_format_from_base64_string(base64_string: str) -> str:
    return get_image_mime_type_from_base64_string(base64_string).split('/')[1]


def get_image_mime_type_from_base64_string(base64_string: str) -> str:
    if _decode_riff_subtype(base64_string) == b'WEBP':
        return 'image/webp'

    for signature, mime_type in _BASE64_IMAGE_MIME_SIGNATURES:
        if base64_string.startswith(signature):
            return mime_type

    message = 'Unable to determine image format from base64 string'
    raise FileUsageError(message)
