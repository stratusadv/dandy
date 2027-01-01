import json

import pygame
import pytest

from dandy_ide.infrastructure.fonts import (
    BUNDLED_FONT_FAMILIES,
    FONT_DIRECTORY,
    MAIN_FONT_FILENAME,
    MINIMUM_FONT_PIXEL_SIZE,
    SEMIBOLD_FONT_FILENAME,
    font_pixel_size,
    load_font,
)
from dandy_ide.infrastructure.state_paths import settings_schema_path


@pytest.fixture
def graphics():
    pygame.font.init()
    yield
    pygame.quit()


def test_iosevka_font_is_bundled_and_loads(graphics):
    assert (FONT_DIRECTORY / MAIN_FONT_FILENAME).exists()
    assert (FONT_DIRECTORY / SEMIBOLD_FONT_FILENAME).exists()
    font = load_font(16)
    bold_font = load_font(16, bold=True)
    assert font.size('Hello')[0] > 0
    assert bold_font.get_bold() is False
    assert bold_font.size('Hello')[0] == font.size('Hello')[0]


def test_all_bundled_fonts_exist_and_match_monospace_or_proportional_metrics(graphics):
    assert set(BUNDLED_FONT_FAMILIES) >= {
        'Iosevka Mono',
        'JetBrains Mono',
        'Fira Code',
        'IBM Plex Mono',
        'Inter',
        'IBM Plex Sans',
        'Plus Jakarta Sans',
    }
    for family, faces in BUNDLED_FONT_FAMILIES.items():
        assert (FONT_DIRECTORY / faces.regular).is_file(), (family, faces.regular)
        assert (FONT_DIRECTORY / faces.semibold).is_file(), (family, faces.semibold)
        if faces.italic is not None:
            assert (FONT_DIRECTORY / faces.italic).is_file(), (family, faces.italic)
        if faces.semibold_italic is not None:
            assert (FONT_DIRECTORY / faces.semibold_italic).is_file(), (
                family,
                faces.semibold_italic,
            )

        regular = load_font(15, 1.0, family=family)
        bold = load_font(15, 1.0, bold=True, family=family)
        italic = load_font(15, 1.0, italic=True, family=family)
        bold_italic = load_font(15, 1.0, bold=True, italic=True, family=family)

        for variant in (regular, bold, italic, bold_italic):
            assert variant.size('Dandy IDE 0123')[0] > 0
            assert variant.get_height() > 0
        # verified-live: dedicated SemiBold face avoids SDL_ttf synthetic bold smearing.
        assert bold.get_bold() is False
        assert italic.get_italic() is True
        if faces.semibold_italic is not None:
            assert bold_italic.get_bold() is False
            assert bold_italic.get_italic() is True

        i_advance = regular.metrics('i')[0][4]
        w_advance = regular.metrics('W')[0][4]
        if faces.monospace:
            assert i_advance == w_advance, family
        else:
            assert i_advance < w_advance, family


def test_load_font_scales_with_size(graphics):
    assert load_font(13).get_height() < load_font(18).get_height()


def test_load_font_grows_with_the_ui_scale(graphics):
    assert load_font(16, 1.0).get_height() < load_font(16, 1.5).get_height()


def test_font_pixel_size_rounds_the_scale_and_keeps_a_floor():
    assert font_pixel_size(16, 1.25) == 20
    assert font_pixel_size(4, 0.5) == MINIMUM_FONT_PIXEL_SIZE


def test_load_font_supports_all_schema_typography_families(graphics):
    schema = json.loads(settings_schema_path().read_text(encoding='utf-8'))
    typography = schema['properties']['typography']['properties']
    interface_enum = typography['interface_font']['enum']
    code_enum = typography['code_font']['enum']
    assert interface_enum == code_enum
    for family in BUNDLED_FONT_FAMILIES:
        assert family in interface_enum
    for family in interface_enum:
        loaded = load_font(14, 1.0, family=family)
        assert loaded.size('Typography')[0] > 0
        assert loaded.get_height() > 0
