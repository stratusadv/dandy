from pathlib import Path

import pygame
import pytest

from dandy_ide.domain.exceptions import DocumentNotReadableExternalError
from dandy_ide.infrastructure.image_repository import FileImageRepository


def test_inspect_reads_real_png_dimensions_size_and_alpha(tmp_path: Path):
    target = tmp_path / "sample.png"
    surface = pygame.Surface((48, 32), pygame.SRCALPHA)
    surface.fill((60, 140, 220, 180))
    pygame.image.save(surface, str(target))

    metadata = FileImageRepository().inspect(str(target))
    assert metadata.width == 48
    assert metadata.height == 32
    assert metadata.file_size_bytes == target.stat().st_size
    assert metadata.format_label == "PNG"
    assert metadata.has_alpha is True


def test_inspect_reads_svg_dimensions_and_format():
    svg_path = (
        Path(__file__).resolve().parents[2]
        / "dandy_ide"
        / "assets"
        / "icons"
        / "ui"
        / "gear.svg"
    )
    metadata = FileImageRepository().inspect(str(svg_path))
    assert metadata.width == 24
    assert metadata.height == 24
    assert metadata.format_label == "SVG"
    assert metadata.has_alpha is True
    assert metadata.file_size_bytes > 0


def test_inspect_raises_document_not_readable_for_corrupt_empty_missing_and_dir(
    tmp_path: Path,
):
    repository = FileImageRepository()

    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"definitely not a png")
    with pytest.raises(DocumentNotReadableExternalError):
        repository.inspect(str(corrupt))

    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(DocumentNotReadableExternalError):
        repository.inspect(str(empty))

    with pytest.raises(DocumentNotReadableExternalError):
        repository.inspect(str(tmp_path / "missing.png"))

    with pytest.raises(DocumentNotReadableExternalError):
        repository.inspect(str(tmp_path))
