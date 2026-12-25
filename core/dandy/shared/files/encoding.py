"""Encoding file bytes (and URL names) for transport and sniffing."""

from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import urlparse

from dandy.shared.exceptions import FileUsageError


def encode_file_to_base64(file_path: str | Path) -> str:
    if not Path(file_path).is_file():
        message = f'File "{file_path}" does not exist'
        raise FileUsageError(message)

    with open(file_path, 'rb') as input_file:
        return base64.b64encode(input_file.read()).decode('utf-8')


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
