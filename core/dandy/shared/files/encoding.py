"""Encoding file bytes (and URL names) for transport and sniffing."""

from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import urlparse

from dandy.shared.exceptions import FileUsageError

MAX_BASE64_ENCODE_BYTES = 25 * 1024 * 1024


def encode_file_to_base64(
    file_path: str | Path, *, max_bytes: int = MAX_BASE64_ENCODE_BYTES
) -> str:
    resolved_path = Path(file_path)
    if not resolved_path.is_file():
        message = f'File "{file_path}" does not exist'
        raise FileUsageError(message)

    if max_bytes > 0 and resolved_path.stat().st_size > max_bytes:
        message = f'File "{file_path}" exceeds maximum encodable size of {max_bytes} bytes'
        raise FileUsageError(message)

    with open(resolved_path, 'rb') as input_file:
        data = input_file.read(max_bytes + 1) if max_bytes > 0 else input_file.read()
        if max_bytes > 0 and len(data) > max_bytes:
            message = f'File "{file_path}" exceeds maximum encodable size of {max_bytes} bytes'
            raise FileUsageError(message)
        return base64.b64encode(data).decode('utf-8')


def encode_file_header_to_base64(file_path: str | Path, num_bytes: int = 18) -> str:
    """Base64-encode only the leading bytes of a file for MIME magic-header sniffing."""
    if not Path(file_path).is_file():
        message = f'File "{file_path}" does not exist'
        raise FileUsageError(message)

    with open(file_path, 'rb') as input_file:
        return base64.b64encode(input_file.read(num_bytes)).decode('utf-8')


def get_file_extension_from_url_string(url: str) -> str:
    parsed_url = urlparse(url)

    return Path(parsed_url.path).suffix.lower()[1:]
