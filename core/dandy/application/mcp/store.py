"""Where content a server sent us is stored so Dandy can show it to the model.

Image, audio, and opaque blob blocks arrive as base64 on a tool result, which is
too large to hand the provider inline from a tool message, so the bytes land in
`<project>/.dandy/mcp/resources/` and the tool returns the saved path (or a
`ToolResult` media path, which the tool loop attaches to the conversation).
"""

from __future__ import annotations

import base64
import binascii
from typing import TYPE_CHECKING
from datetime import UTC, datetime
from pathlib import Path

from dandy.application.agent.session import session
from dandy.shared.constants import (
    DANDY_LOCAL_DIRECTORY_NAME,
    MCP_DIRECTORY_NAME,
    MCP_RESOURCES_DIRECTORY_NAME,
)
from dandy.shared.files import make_directory
from dandy.shared.media import (
    get_audio_mime_type_from_base64_string,
    get_image_mime_type_from_base64_string,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from dandy.domain.mcp.intel import McpContentIntel

_MAX_RESOURCE_BYTES = 25 * 1024 * 1024
_MAX_NAME_HINT_LENGTH = 64

_MEDIA_SUFFIXES_BY_MIME_TYPE = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'application/pdf': '.pdf',
    'audio/mp3': '.mp3',
    'audio/mpeg': '.mp3',
    'audio/wav': '.wav',
    'audio/x-wav': '.wav',
    'audio/ogg': '.ogg',
    'audio/flac': '.flac',
    'audio/mp4': '.m4a',
}


def mcp_resources_directory() -> Path:
    return Path(
        session.project_base_path,
        DANDY_LOCAL_DIRECTORY_NAME,
        MCP_DIRECTORY_NAME,
        MCP_RESOURCES_DIRECTORY_NAME,
    )


def _decode_block_bytes(block: McpContentIntel) -> bytes | None:
    if not block.base64_data:
        return None
    if len(block.base64_data) > (_MAX_RESOURCE_BYTES * 4) // 3 + 16:
        return None
    try:
        raw_bytes = base64.b64decode(block.base64_data, validate=True)
    except (binascii.Error, ValueError):
        return None
    return raw_bytes if len(raw_bytes) <= _MAX_RESOURCE_BYTES else None


def store_content_block(block: McpContentIntel, name_hint: str = 'content') -> Path | None:
    """Write one base64 content block into the project, or None when there is nothing to write."""
    raw_bytes = _decode_block_bytes(block)
    if raw_bytes is None:
        return None

    directory = mcp_resources_directory()
    if directory.is_symlink():
        return None
    make_directory(directory)
    resolved_dir = directory.resolve()

    base_name = _delivery_name(block, name_hint)
    suffix = Path(base_name).suffix
    stem = base_name[: -len(suffix)] if suffix else base_name

    for counter in range(1, 1000):
        candidate_name = base_name if counter == 1 else f'{stem}-{counter}{suffix}'
        delivery = directory / candidate_name
        try:
            if not delivery.resolve().is_relative_to(resolved_dir):
                return None
            with open(delivery, 'xb') as delivery_file:
                delivery_file.write(raw_bytes)
        except FileExistsError:
            continue
        except OSError:
            return None
        return delivery

    return None


def block_is_image(block: McpContentIntel) -> bool:
    """Whether the block's bytes really are an image the provider accepts."""
    return _sniffed_mime_type(block, get_image_mime_type_from_base64_string) is not None


def block_is_audio(block: McpContentIntel) -> bool:
    """Whether the block's bytes really are audio the provider accepts."""
    return _sniffed_mime_type(block, get_audio_mime_type_from_base64_string) is not None


def _sniffed_mime_type(block: McpContentIntel, sniffer: Callable[[str], str]) -> str | None:
    if not block.base64_data:
        return None

    try:
        return sniffer(block.base64_data)
    except Exception:
        # Declared MCP-payload boundary (Dynamic seam): bytes come from a third-party server,
        # so the header may be anything; "not the media it claims" is the only answer here.
        return None


def _delivery_name(block: McpContentIntel, name_hint: str) -> str:
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S')
    safe_hint = ''.join(
        character if character.isalnum() or character in '-_.' else '_' for character in name_hint
    ).strip('._')[:_MAX_NAME_HINT_LENGTH]

    return f'{stamp}_{safe_hint or "content"}{_delivery_suffix(block)}'


def _delivery_suffix(block: McpContentIntel) -> str:
    sniffed_image = _sniffed_mime_type(block, get_image_mime_type_from_base64_string)
    if sniffed_image is not None and sniffed_image in _MEDIA_SUFFIXES_BY_MIME_TYPE:
        return _MEDIA_SUFFIXES_BY_MIME_TYPE[sniffed_image]
    sniffed_audio = _sniffed_mime_type(block, get_audio_mime_type_from_base64_string)
    if sniffed_audio is not None and sniffed_audio in _MEDIA_SUFFIXES_BY_MIME_TYPE:
        return _MEDIA_SUFFIXES_BY_MIME_TYPE[sniffed_audio]

    mime_type = (block.mime_type or '').split(';')[0].strip().lower()

    return _MEDIA_SUFFIXES_BY_MIME_TYPE.get(mime_type, '.bin')


def _unique_path(directory: Path, name: str) -> Path:
    delivery = directory / name
    counter = 2
    suffix = Path(name).suffix
    stem = name[: -len(suffix)] if suffix else name

    while delivery.exists():
        delivery = directory / f'{stem}-{counter}{suffix}'
        counter += 1

    return delivery
