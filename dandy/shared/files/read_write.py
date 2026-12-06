"""Reading, writing, appending, and removing individual files."""

from __future__ import annotations

from pathlib import Path

from dandy.shared.exceptions import FileExternalError
from dandy.shared.files.directories import make_directory
from dandy.shared.files.paths import file_exists, get_file_path_or_exception


def read_from_file(file_path: Path | str, encoding: str = 'utf-8') -> str:
    resolved_path = get_file_path_or_exception(file_path=file_path)

    with open(resolved_path, encoding=encoding) as input_file:
        return input_file.read()


def write_to_file(file_path: Path | str, content: str) -> None:
    file_path = Path(file_path)

    make_directory(file_path.parent)

    with open(file_path, 'w', encoding='utf-8') as output_file:
        output_file.write(content)


def append_to_file(file_path: Path | str, content: str) -> None:
    if file_exists(file_path):
        with open(file_path, 'a', encoding='utf-8') as output_file:
            output_file.write(content)

    else:
        write_to_file(file_path, content)


def remove_file(file_path: Path | str) -> None:
    path = Path(file_path)
    path.unlink(missing_ok=True)

    if path.exists():
        message = f'Failed to remove file "{file_path}"'
        raise FileExternalError(message)
