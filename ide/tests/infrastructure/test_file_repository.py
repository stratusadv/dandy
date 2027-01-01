import pygame
import pytest

from dandy_ide.domain.exceptions import DocumentNotReadableExternalError
from dandy_ide.infrastructure.file.repository import FileDocumentRepository


def test_save_and_load_roundtrip(tmp_path):
    repository = FileDocumentRepository()
    target = tmp_path / 'doc.txt'
    repository.save(str(target), 'hello\nwörld')
    assert repository.load(str(target)) == 'hello\nwörld'


def test_undecodable_file_raises_a_named_failure(tmp_path):
    target = tmp_path / 'blob.bin'
    target.write_bytes(b'\x89PNG\r\n\x1a\n\xff\xfe\x00garbage')
    with pytest.raises(DocumentNotReadableExternalError):
        FileDocumentRepository().load(str(target))


def test_text_with_nul_bytes_raises_a_named_failure(tmp_path):
    target = tmp_path / 'nul.txt'
    target.write_bytes(b"print('hi')\x00\x00binary tail")
    with pytest.raises(DocumentNotReadableExternalError):
        FileDocumentRepository().load(str(target))


def test_missing_file_raises_a_named_failure(tmp_path):
    with pytest.raises(DocumentNotReadableExternalError):
        FileDocumentRepository().load(str(tmp_path / 'gone.txt'))


def test_directory_raises_a_named_failure(tmp_path):
    with pytest.raises(DocumentNotReadableExternalError):
        FileDocumentRepository().load(str(tmp_path))
