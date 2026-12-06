"""The shared kernel's filesystem verbs.

Grouped one concern per module — `paths` (resolution and existence),
`read_write` (file contents), `directories` (creation and removal),
`listing` (tree walks), `encoding` (bytes to transport strings) — and
re-exported here so every consumer keeps importing `dandy.shared.files`.
"""

from dandy.shared.files.directories import make_directory, remove_directory
from dandy.shared.files.encoding import (
    encode_file_header_to_base64,
    encode_file_to_base64,
    get_file_extension_from_url_string,
)
from dandy.shared.files.listing import clean_file_extensions, get_directory_listing
from dandy.shared.files.paths import (
    expand_user_path,
    file_exists,
    get_directory_path_or_exception,
    get_file_path_or_exception,
)
from dandy.shared.files.read_write import append_to_file, read_from_file, remove_file, write_to_file

__all__ = [
    'append_to_file',
    'clean_file_extensions',
    'encode_file_header_to_base64',
    'encode_file_to_base64',
    'expand_user_path',
    'file_exists',
    'get_directory_listing',
    'get_directory_path_or_exception',
    'get_file_extension_from_url_string',
    'get_file_path_or_exception',
    'make_directory',
    'read_from_file',
    'remove_directory',
    'remove_file',
    'write_to_file',
]
