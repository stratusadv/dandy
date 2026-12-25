from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from dandy.shared.exceptions import FileUsageError
from dandy.shared.files import encode_file_to_base64
from dandy.shared.media import (
    get_audio_format_from_base64_string,
    get_image_mime_type_from_base64_string,
)

MEDIA_KIND_IMAGE = 'image'
MEDIA_KIND_AUDIO = 'audio'

# measured: without the cache a twenty-round tool round re-encoded every attached
# file, since a conversation stores media as a path and the payload is encoded per
# request. The cache holds the newest encodings within both limits; an oversized
# payload is returned but never retained.
MEDIA_ENCODE_CACHE_ENTRY_LIMIT = 4
MEDIA_ENCODE_CACHE_BYTE_LIMIT = 32 * 1024 * 1024

# measured: enough for the magic-header sniffers, which match base64 prefixes and
# a twelve-byte RIFF header.
_SNIFF_CHARACTERS = 32

_CacheKey = tuple[str, int, int]


def base64_length_for_file_size(size_bytes: int) -> int:
    return ((size_bytes + 2) // 3) * 4 if size_bytes > 0 else 0


class _EncodedFileCache:
    def __init__(
        self,
        entry_limit: int = MEDIA_ENCODE_CACHE_ENTRY_LIMIT,
        byte_limit: int = MEDIA_ENCODE_CACHE_BYTE_LIMIT,
    ) -> None:
        self.entry_limit: int = entry_limit
        self.byte_limit: int = byte_limit
        self._entries: OrderedDict[_CacheKey, tuple[int, str]] = OrderedDict()

    def get(self, key: _CacheKey) -> str | None:
        entry = self._entries.get(key)

        if entry is None:
            return None

        self._entries.move_to_end(key)

        return entry[1]

    def put(self, key: _CacheKey, value: str) -> None:
        size_bytes = len(value)

        if size_bytes > self.byte_limit:
            return

        self._entries.pop(key, None)
        self._entries[key] = (size_bytes, value)

        while len(self._entries) > self.entry_limit:
            self._entries.popitem(last=False)

        while (
            len(self._entries) > 1
            and sum(size for size, _ in self._entries.values()) > self.byte_limit
        ):
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()


_encoded_files = _EncodedFileCache()


def _stat_key(file_path: Path | str) -> _CacheKey | None:
    try:
        stat = Path(file_path).stat()
    except OSError:
        return None

    return (str(file_path), stat.st_mtime_ns, stat.st_size)


def encoded_media_file(file_path: Path | str) -> str | None:
    """The file's base64 payload, or `None` when it cannot be read."""
    key = _stat_key(file_path)

    if key is None:
        return None

    cached = _encoded_files.get(key)

    if cached is not None:
        return cached

    try:
        payload = encode_file_to_base64(file_path)
    except (FileUsageError, OSError):
        return None

    _encoded_files.put(key, payload)

    return payload


def image_data_uri_from_path(file_path: Path | str) -> str | None:
    payload = encoded_media_file(file_path)

    if payload is None:
        return None

    try:
        mime_type = get_image_mime_type_from_base64_string(payload[:_SNIFF_CHARACTERS])
    except FileUsageError:
        return None

    return f'data:{mime_type};base64,{payload}'


def audio_data_from_path(file_path: Path | str) -> tuple[str, str] | None:
    """The (format, payload) pair for the wire, or `None` when unreadable."""
    payload = encoded_media_file(file_path)

    if payload is None:
        return None

    try:
        audio_format = get_audio_format_from_base64_string(payload[:_SNIFF_CHARACTERS])
    except FileUsageError:
        return None

    return audio_format, payload


def audio_payload_length_from_path(file_path: Path | str) -> int:
    """The base64 length a file would encode to, priced without reading it."""
    return base64_length_for_file_size(path_size_or_zero(file_path))


def path_size_or_zero(file_path: Path | str | None) -> int:
    if not file_path:
        return 0

    try:
        return Path(file_path).stat().st_size
    except OSError:
        return 0


def media_placeholder_text(kind: str, file_path: Path | str) -> str:
    return f'[{kind} file at {file_path} could not be read]'
