import json

import pygame

from dandy_ide.domain.theme import PALETTES, build_theme
from dandy_ide.infrastructure.icons import (
    BUNDLED_ICONS_DIRECTORY,
    SvgIconLibrary,
    default_icon_library,
)
from dandy_ide.infrastructure.icons.sheet import render_icon_sheet


def _count_opaque_pixels(surface):
    width, height = surface.get_size()
    return sum(
        1 for x in range(width) for y in range(height) if surface.get_at((x, y)).a > 0
    )


def test_all_bundled_icons_rasterize_cleanly_and_have_valid_theme_roles():
    library = SvgIconLibrary(
        search_roots=(BUNDLED_ICONS_DIRECTORY,),
        bundled_root=BUNDLED_ICONS_DIRECTORY,
    )
    descriptors = library.descriptors()
    assert len(descriptors) >= 35

    dark = build_theme("dark")
    for descriptor in descriptors:
        assert descriptor.source == "bundled"
        for mode, palette in PALETTES.items():
            assert descriptor.default_role in palette, (mode, descriptor.name)
        surf_small = library.surface(descriptor.name, 16, theme=dark)
        surf_medium = library.surface(descriptor.name, 24, theme=dark)
        assert surf_small is not None and surf_small.get_size() == (16, 16)
        assert surf_medium is not None and surf_medium.get_size() == (24, 24)
        assert _count_opaque_pixels(surf_medium) > 0, descriptor.name


def test_user_override_directory_overrides_bundled_icons_and_discovers_custom_icons(
    tmp_path,
):
    override_dir = tmp_path / "icons"
    (override_dir / "ui").mkdir(parents=True)
    (override_dir / "custom").mkdir(parents=True)

    (override_dir / "ui" / "gear.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<rect x="2" y="2" width="20" height="20" fill="currentColor"/>'
        "</svg>",
        encoding="utf-8",
    )
    (override_dir / "custom" / "rocket.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<circle cx="12" cy="12" r="9" fill="currentColor"/>'
        "</svg>",
        encoding="utf-8",
    )
    (override_dir / "icons.json").write_text(
        json.dumps(
            {
                "aliases": {"ui/launch": "custom/rocket"},
                "roles": {"custom/rocket": "panel_spec"},
            }
        ),
        encoding="utf-8",
    )

    library = SvgIconLibrary(
        search_roots=(override_dir, BUNDLED_ICONS_DIRECTORY),
        bundled_root=BUNDLED_ICONS_DIRECTORY,
    )

    assert (
        library.source_path("ui/gear") == (override_dir / "ui" / "gear.svg").resolve()
    )
    assert library.has_icon("custom/rocket")
    assert library.has_icon("ui/launch")
    assert library.default_role("ui/launch") == "panel_spec"

    by_name = {item.name: item for item in library.descriptors()}
    assert by_name["ui/gear"].source == "override"
    assert by_name["custom/rocket"].source == "override"
    assert by_name["ui/keyboard"].source == "bundled"
    assert "ui/help" not in by_name

    gear_surface = library.surface("ui/gear", 20, (255, 0, 0))
    assert gear_surface is not None
    assert gear_surface.get_at((10, 10)).r > 200


def test_malformed_user_override_falls_back_to_bundled_svg(tmp_path):
    override_dir = tmp_path / "icons"
    (override_dir / "ui").mkdir(parents=True)
    (override_dir / "ui" / "gear.svg").write_text("not valid svg", encoding="utf-8")

    library = SvgIconLibrary(
        search_roots=(override_dir, BUNDLED_ICONS_DIRECTORY),
        bundled_root=BUNDLED_ICONS_DIRECTORY,
    )
    rendered = library.surface("ui/gear", 24, (220, 220, 220))
    assert rendered is not None
    assert _count_opaque_pixels(rendered) > 0


def test_icon_surface_caching_and_rotation():
    library = default_icon_library()
    dark = build_theme("dark")
    light = build_theme("light")

    first = library.surface("ui/gear", 24, dark.text, theme=dark)
    second = library.surface("ui/gear", 24, dark.text, theme=dark)
    assert first is not None
    assert first is second

    light_surface = library.surface("ui/gear", 24, light.text, theme=light)
    assert light_surface is not None
    assert light_surface is not first

    library.clear_cache()
    after_clear = library.surface("ui/gear", 24, dark.text, theme=dark)
    assert after_clear is not None
    assert after_clear is not first

    rotated = library.surface("ui/spinner", 24, dark.accent, theme=dark, angle=45.0)
    assert rotated is not None
    assert _count_opaque_pixels(rotated) > 0


def test_render_icon_sheet_writes_valid_png(tmp_path):
    output_path = tmp_path / "sheet.png"
    written, count = render_icon_sheet(
        output_path,
        only=["ui/gear", "files/python", "panels/explore"],
        columns=3,
    )
    assert written == output_path
    assert count == 3
    raw_bytes = output_path.read_bytes()
    assert raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    loaded = pygame.image.load(str(output_path))
    assert loaded.get_width() >= 640
    assert loaded.get_height() >= 200


def test_every_git_status_code_maps_to_valid_theme_color_role():
    from dandy_ide.domain.explorer.git_changes import STATUS_LABELS
    from dandy_ide.infrastructure.workspace_renderer.explore_diff import (
        git_status_color_role,
    )

    for status_code in STATUS_LABELS:
        role = git_status_color_role(status_code)
        for mode, palette in PALETTES.items():
            assert role in palette, (mode, status_code)


def test_neutral_ui_icons_share_themeable_icon_role_and_recolor_with_theme_overrides():
    library = SvgIconLibrary(
        search_roots=(BUNDLED_ICONS_DIRECTORY,),
        bundled_root=BUNDLED_ICONS_DIRECTORY,
    )
    for icon_name in (
        "ui/gear",
        "ui/keyboard",
        "ui/git_branch",
        "ui/plus",
        "ui/archive",
        "ui/history",
        "ui/refresh",
        "ui/search",
        "files/dir",
        "files/dir_open",
    ):
        assert library.default_role(icon_name) == "icon", icon_name
    for chevron_name in ("ui/chevron_down", "ui/chevron_right"):
        assert library.default_role(chevron_name) == "icon_muted", chevron_name

    tinted_theme = build_theme("dark", {"icon": "#ff4020"})
    surf = library.surface("ui/plus", 24, theme=tinted_theme)
    assert surf is not None
    center_pixel = surf.get_at((12, 12))
    assert center_pixel.a > 200
    assert center_pixel.r > 220 and center_pixel.g < 90 and center_pixel.b < 60
