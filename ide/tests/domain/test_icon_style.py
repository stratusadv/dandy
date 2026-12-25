import re

from dandy_ide.domain.icons.normalize import normalize_root_tag
from dandy_ide.domain.icons.style import (
    ICON_VIEWBOX_SIZE,
    OUTLINE_STROKE,
    SOLO_STROKE,
    TIERS,
)


def _root_tag(svg_text: str) -> str:
    match = re.search(r"<svg\b[^>]*>", svg_text, re.IGNORECASE)
    assert match is not None
    return match.group(0)


def test_foreign_viewbox_rescales_stroke_to_canonical_optical_weight():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" '
        'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M2 2 L18 18" stroke-width="1.5"/>'
        "</svg>"
    )

    normalized = normalize_root_tag(svg, 20.0, "outline")

    assert ICON_VIEWBOX_SIZE * 20.0 / 20.0 == 24.0
    assert 'stroke-width="2.1"' in _root_tag(normalized)
    assert 'viewBox="0 0 20 20"' in _root_tag(normalized)
    assert 'stroke-width="1.5"' in normalized.split(">", 1)[1]
    assert normalized.endswith("</svg>")


def test_missing_attributes_gain_house_defaults():
    svg = '<svg><circle cx="12" cy="12" r="9"/></svg>'

    normalized = normalize_root_tag(svg, None, "outline")

    root = _root_tag(normalized)
    assert 'viewBox="0 0 24 24"' in root
    assert 'stroke-linecap="round"' in root
    assert 'stroke-linejoin="round"' in root
    assert f'stroke-width="{OUTLINE_STROKE}"' in root
    assert '<circle cx="12" cy="12" r="9"/>' in normalized


def test_viewbox_24_sets_tier_width_without_scaling_for_each_tier():
    svg = '<svg viewBox="0 0 24 24"><path d="M4 4"/></svg>'

    outline = normalize_root_tag(svg, None, "outline")
    solo = normalize_root_tag(svg, None, "solo")

    assert f'stroke-width="{OUTLINE_STROKE}"' in _root_tag(outline)
    assert f'stroke-width="{SOLO_STROKE}"' in _root_tag(solo)


def test_declared_tier_replaces_existing_root_stroke_width_even_at_native_viewbox():
    svg = (
        '<svg viewBox="0 0 24 24" stroke-width="3.75" stroke="currentColor">'
        '<path d="M4 4"/></svg>'
    )

    normalized = normalize_root_tag(svg, 24.0, "outline")

    root = _root_tag(normalized)
    assert f'stroke-width="{OUTLINE_STROKE}"' in root
    assert 'stroke-width="3.75"' not in root
    assert 'stroke="currentColor"' in root


def test_child_elements_stay_untouched():
    body = (
        '<g stroke-linecap="square" stroke-width="9" viewBox="0 0 8 8">'
        '<rect viewBox="0 0 4 4"/>'
        "</g>"
    )
    svg = f"<svg>{body}</svg>"

    normalized = normalize_root_tag(svg, None, "solo")

    assert body in normalized


def test_parses_viewbox_from_root_tag_when_foreign_size_not_supplied():
    svg = '<svg viewBox="0 0 20 20" stroke-width="1.5"/>'

    normalized = normalize_root_tag(svg, None, "outline")

    assert f'stroke-width="{OUTLINE_STROKE * 1.2}"' in _root_tag(normalized)


def test_non_square_foreign_viewbox_scales_on_largest_dimension():
    svg = '<svg viewBox="0 0 32 24"><path d="M1 1"/></svg>'

    normalized = normalize_root_tag(svg, 32.0, "outline")

    assert f'stroke-width="{OUTLINE_STROKE * 0.75}"' in _root_tag(normalized)


def test_unknown_tier_falls_back_to_outline():
    svg = '<svg viewBox="0 0 24 24"><path d="M1 1"/></svg>'

    normalized = normalize_root_tag(svg, None, "ultra-heavy")

    assert f'stroke-width="{OUTLINE_STROKE}"' in _root_tag(normalized)


def test_svg_without_root_tag_or_malformed_viewbox_returns_text_or_defaults():
    assert normalize_root_tag("<circle/>", 20.0, "outline") == "<circle/>"

    malformed = normalize_root_tag('<svg viewBox="nonsense"><path/></svg>', None, "solo")
    assert 'stroke-width="' in _root_tag(malformed)
    assert _root_tag(malformed).count('viewBox="nonsense"') == 1


def test_single_quoted_attributes_and_self_closing_root_are_preserved():
    svg = "<svg viewBox='0 0 20 20' stroke-width='1.5'/>"

    normalized = normalize_root_tag(svg, 20.0, "outline")

    root = _root_tag(normalized)
    assert root.endswith("/>")
    assert 'stroke-width="2.1"' in root
    assert 'stroke-linecap="round"' in root
    assert 'stroke-linejoin="round"' in root


def test_tiers_table_matches_constants():
    assert TIERS == {"outline": OUTLINE_STROKE, "solo": SOLO_STROKE}
