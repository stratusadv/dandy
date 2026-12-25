import pytest

from dandy_ide.domain.icons import (
    IconManifest,
    format_rgb_hex,
    merge_icon_manifests,
    normalize_icon_name,
    parse_icon_manifest,
    resolve_icon_alias,
    resolve_svg_tokens,
)
from dandy_ide.domain.theme import build_theme


def test_normalize_icon_name_strips_extension_and_normalizes_slashes():
    assert normalize_icon_name("ui/gear.svg") == "ui/gear"
    assert normalize_icon_name("/files\\python.SVG ") == "files/python"
    assert normalize_icon_name("ui//spinner") == "ui/spinner"


def test_normalize_icon_name_rejects_empty_and_traversal():
    with pytest.raises(ValueError):
        normalize_icon_name("")
    with pytest.raises(ValueError):
        normalize_icon_name("   .svg")
    with pytest.raises(ValueError):
        normalize_icon_name("../secret")
    with pytest.raises(ValueError):
        normalize_icon_name("ui/../gear")


def test_parse_and_merge_icon_manifests_preserve_override_precedence():
    base = parse_icon_manifest(
        {
            "aliases": {"ui/cog.svg": "ui/gear.svg"},
            "roles": {"files/python": "code_definition", "ui/gear": "text"},
            "tokens": {"files/python": {"accent": "code_string", "secondary": "muted"}},
            "style": {
                "ui/gear": {"tier": "outline"},
                "custom/rocket": {"tier": "solo", "normalize": True},
            },
        }
    )
    override = parse_icon_manifest(
        {
            "aliases": {"files/py": "files/python"},
            "roles": {"ui/gear": "accent"},
            "tokens": {"files/python": {"accent": "#ff00aa"}},
            "style": {"custom/rocket": {"normalize": False}},
        }
    )

    merged = merge_icon_manifests(base, override)
    assert merged.aliases == {"ui/cog": "ui/gear", "files/py": "files/python"}
    assert merged.roles == {"files/python": "code_definition", "ui/gear": "accent"}
    assert merged.tokens["files/python"] == {
        "accent": "#ff00aa",
        "secondary": "muted",
    }
    assert merged.style["ui/gear"] == {"tier": "outline"}
    assert merged.style["custom/rocket"] == {"tier": "solo", "normalize": False}


def test_parse_icon_manifest_ignores_malformed_style_entries():
    manifest = parse_icon_manifest(
        {
            "style": {
                "ui/gear": {"tier": " outline "},
                "ui/check.svg": "solo",
                "ui/spinner": {"tier": None, "normalize": "yes"},
                "": {"tier": "solo"},
            }
        }
    )
    assert manifest.style == {"ui/gear": {"tier": "outline"}}


def test_bundled_style_block_declares_every_bundled_icon_tier():
    import json
    from pathlib import Path

    icons_root = Path("dandy_ide/assets/icons")
    payload = json.loads((icons_root / "icons.json").read_text(encoding="utf-8"))
    manifest = parse_icon_manifest(payload)
    bundled_names = {
        path.relative_to(icons_root).as_posix().removesuffix(".svg")
        for path in icons_root.rglob("*.svg")
    }
    assert set(manifest.style) == bundled_names
    assert all(entry.get("tier") in ("outline", "solo") for entry in manifest.style.values())
    assert set(manifest.style) <= set(manifest.roles)


def test_resolve_icon_alias_follows_chains_and_stops_on_cycles():
    manifest = IconManifest(
        aliases={
            "a": "b",
            "b": "c",
            "loop1": "loop2",
            "loop2": "loop1",
        }
    )
    assert resolve_icon_alias("a.svg", manifest) == "c"
    assert resolve_icon_alias("loop1", manifest) in ("loop1", "loop2")


def test_resolve_svg_tokens_replaces_current_color_css_vars_and_brace_tokens():
    dark = build_theme("dark")
    light = build_theme("light")
    svg = (
        '<svg stroke="currentColor" fill="var(--accent, #112233)">'
        '<circle stroke="{{warning}}" fill="var(--custom, #445566)"/>'
        '<rect fill="var(--explicit)"/>'
        "</svg>"
    )

    dark_out = resolve_svg_tokens(
        svg,
        (255, 128, 0),
        theme=dark,
        token_colors={"explicit": (10, 20, 30)},
    )
    assert 'stroke="#ff8000"' in dark_out
    assert f'fill="{format_rgb_hex(dark.accent)}"' in dark_out
    assert f'stroke="{format_rgb_hex(dark.warning)}"' in dark_out
    assert 'fill="#445566"' in dark_out
    assert 'fill="#0a141e"' in dark_out

    light_out = resolve_svg_tokens(svg, (1, 2, 3), theme=light)
    assert f'fill="{format_rgb_hex(light.accent)}"' in light_out
    assert f'stroke="{format_rgb_hex(light.warning)}"' in light_out
