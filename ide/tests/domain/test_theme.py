from dandy_ide.domain.theme import (
    COLOR_ROLES,
    CYAN_LIGHT_COLORS,
    CYAN_LIGHT_MODE,
    DARK_COLORS,
    DARK_MODE,
    DEFAULT_MODE,
    DEFAULT_THEME,
    FALLBACK_COLOR,
    LIGHT_COLORS,
    LIGHT_MODE,
    ONE_DARK_COLORS,
    ONE_DARK_MODE,
    PALETTES,
    PALETTE_MODES,
    ROSE_PINE_COLORS,
    ROSE_PINE_MODE,
    SYSTEM_MODE,
    Theme,
    build_theme,
    contrast_ratio,
    default_theme_state,
    normalize_mode,
    parse_color,
    parse_overrides,
    resolve_mode,
)


def test_default_theme_is_the_shipped_dark_palette():
    assert DEFAULT_MODE == 'dark'
    assert DEFAULT_THEME == Theme()
    assert DEFAULT_THEME.background == DARK_COLORS['background']
    assert DEFAULT_THEME.text == DARK_COLORS['text']
    assert DEFAULT_THEME.panel_header == DARK_COLORS['panel_header']
    assert DEFAULT_THEME.panel('explore') == DARK_COLORS['panel_explore']
    assert DEFAULT_THEME.panel('chat') == DARK_COLORS['panel_chat']
    assert DEFAULT_THEME.panel('build') == DARK_COLORS['panel_build']
    assert DEFAULT_THEME.panel('plan') == DARK_COLORS['panel_plan']
    assert DEFAULT_THEME.panel('task') == DARK_COLORS['panel_task']
    assert DEFAULT_THEME.status('in_progress') == DARK_COLORS['status_in_progress']
    assert DEFAULT_THEME.status('attention') == DARK_COLORS['status_attention']
    assert DEFAULT_THEME.status('complete') == DARK_COLORS['status_complete']
    assert DEFAULT_THEME.pressure_color(0.0) == DARK_COLORS['pressure_low']
    assert DEFAULT_THEME.pressure_color(0.40) == DARK_COLORS['pressure_low']
    assert DEFAULT_THEME.pressure_color(0.41) == DARK_COLORS['pressure_mid']
    assert DEFAULT_THEME.pressure_color(0.60) == DARK_COLORS['pressure_mid']
    assert DEFAULT_THEME.pressure_color(0.61) == DARK_COLORS['pressure_elevated']
    assert DEFAULT_THEME.pressure_color(0.75) == DARK_COLORS['pressure_elevated']
    assert DEFAULT_THEME.pressure_color(0.76) == DARK_COLORS['pressure_high']
    assert DEFAULT_THEME.pressure_color(1.0) == DARK_COLORS['pressure_high']


def test_memory_color_uses_its_own_thresholds():
    assert DEFAULT_THEME.memory_color(0.0) == DARK_COLORS['pressure_low']
    assert DEFAULT_THEME.memory_color(0.49) == DARK_COLORS['pressure_low']
    assert DEFAULT_THEME.memory_color(0.50) == DARK_COLORS['pressure_mid']
    assert DEFAULT_THEME.memory_color(0.64) == DARK_COLORS['pressure_mid']
    assert DEFAULT_THEME.memory_color(0.65) == DARK_COLORS['pressure_elevated']
    assert DEFAULT_THEME.memory_color(0.79) == DARK_COLORS['pressure_elevated']
    assert DEFAULT_THEME.memory_color(0.80) == DARK_COLORS['pressure_elevated']
    assert DEFAULT_THEME.memory_color(0.81) == DARK_COLORS['pressure_high']
    assert DEFAULT_THEME.memory_color(1.0) == DARK_COLORS['pressure_high']


def test_light_palette_covers_every_role_with_darker_ink():
    assert COLOR_ROLES == tuple(LIGHT_COLORS)
    assert all(LIGHT_COLORS[role] != DARK_COLORS[role] for role in COLOR_ROLES)
    light = build_theme('light')
    assert sum(light.text) < sum(light.background)
    assert sum(light.panel_header) < sum(DARK_COLORS['panel_header'])
    assert sum(light.panel('task')) < sum(DARK_COLORS['panel_task'])


def test_parse_color_accepts_hex_shorthand_hex_long_and_triplets():
    assert parse_color('#ff0000') == (255, 0, 0)
    assert parse_color('f00') == (255, 0, 0)
    assert parse_color('#A1B2C3') == (161, 178, 195)
    assert parse_color((10, 20, 30)) == (10, 20, 30)
    assert parse_color([10, 20, 30]) == (10, 20, 30)


def test_parse_color_rejects_values_that_are_not_a_colour():
    assert parse_color('#12') is None
    assert parse_color('nope') is None
    assert parse_color('#gggggg') is None
    assert parse_color((300, 0, 0)) is None
    assert parse_color((1, 2)) is None
    assert parse_color(None) is None
    assert parse_color(7) is None


def test_parse_overrides_keeps_only_parsable_entries():
    assert parse_overrides(None) == {}
    assert parse_overrides('text') == {}
    assert parse_overrides({'text': '#ffffff', 'cursor': 'oops'}) == {'text': (255, 255, 255)}


def test_normalize_mode_only_accepts_known_palettes():
    assert normalize_mode('LIGHT') == 'light'
    assert normalize_mode('  Dark ') == 'dark'
    assert normalize_mode(None) == 'dark'
    assert normalize_mode('sepia') == 'dark'


def test_unknown_role_falls_back_without_raising():
    assert DEFAULT_THEME.color('panel_nonexistent') == FALLBACK_COLOR
    assert DEFAULT_THEME.status('nonexistent_state') == FALLBACK_COLOR


def test_build_theme_prefers_overrides_and_normalises_mode():
    theme = build_theme('light', {'background': '#101014', 'cursor': 'oops'})
    assert theme.mode == 'light'
    assert theme.background == (16, 16, 20)
    assert theme.cursor == LIGHT_COLORS['cursor']
    assert theme.overrides == {'background': (16, 16, 20)}
    assert build_theme().mode == DEFAULT_MODE


def test_default_theme_state_is_the_shape_of_the_theme_file():
    assert default_theme_state() == {'colors': {}}
    assert default_theme_state()['colors'] is not default_theme_state()['colors']
    assert build_theme(DEFAULT_MODE, default_theme_state()['colors']) == DEFAULT_THEME


def test_resolve_mode_follows_the_desktop_only_for_system():
    assert resolve_mode(SYSTEM_MODE, LIGHT_MODE) == LIGHT_MODE
    assert resolve_mode(SYSTEM_MODE, DARK_MODE) == DARK_MODE
    assert resolve_mode(SYSTEM_MODE, None) == DARK_MODE
    assert resolve_mode('LIGHT', DARK_MODE) == LIGHT_MODE
    assert resolve_mode(None, LIGHT_MODE) == DARK_MODE
    assert resolve_mode('sepia', LIGHT_MODE) == DARK_MODE


def test_theme_exposes_consistent_overridable_icon_roles():
    dark = build_theme('dark')
    light = build_theme('light')

    assert dark.icon == DARK_COLORS['icon']
    assert dark.icon != (255, 255, 255)
    assert light.icon == LIGHT_COLORS['icon']
    assert light.icon != (0, 0, 0)
    assert dark.icon_active == DARK_COLORS['icon_active']
    assert dark.icon_muted == DARK_COLORS['icon_muted']
    assert light.icon_active == LIGHT_COLORS['icon_active']
    assert light.icon_muted == LIGHT_COLORS['icon_muted']

    custom = build_theme(
        'dark', {'icon': '#ff9900', 'icon_active': '#ffffff', 'icon_muted': '#776655'}
    )
    assert custom.icon == (255, 153, 0)
    assert custom.icon_active == (255, 255, 255)
    assert custom.icon_muted == (119, 102, 85)


def test_all_builtin_palettes_cover_every_role_and_meet_wcag_aa_contrast():
    assert set(PALETTES) == set(PALETTE_MODES)
    for mode, palette in PALETTES.items():
        assert tuple(palette) == COLOR_ROLES, f"Role mismatch in palette '{mode}'"
        theme = build_theme(mode)
        assert theme.mode == mode
        for role, rgb in palette.items():
            assert len(rgb) == 3, (mode, role)
            assert all(isinstance(ch, int) and 0 <= ch <= 255 for ch in rgb), (mode, role)
        assert contrast_ratio(theme.text, theme.background) >= 4.5, mode
        assert contrast_ratio(theme.text, theme.surface) >= 4.5, mode
        assert contrast_ratio(theme.text, theme.panel_header_focused_bg) >= 4.5, mode
        assert theme.panel_header_focused_bg != theme.surface, mode
        for fill in (theme.accent, theme.warning):
            ink = theme.contrast_ink(fill)
            assert contrast_ratio(fill, ink) >= 3.5, (mode, fill, ink)


def test_cyan_light_one_dark_and_rose_pine_identities_and_mode_normalization():
    assert normalize_mode('Cyan Light') == CYAN_LIGHT_MODE
    assert normalize_mode('one-dark') == ONE_DARK_MODE
    assert normalize_mode('Rosé Pine') == ROSE_PINE_MODE

    cyan = build_theme(CYAN_LIGHT_MODE)
    assert cyan.is_light is True
    assert cyan.display_name == 'Cyan Light'
    assert cyan.selected_row == CYAN_LIGHT_COLORS['selected_row']

    one_dark = build_theme(ONE_DARK_MODE)
    assert one_dark.is_light is False
    assert one_dark.display_name == 'One Dark'
    assert one_dark.background == ONE_DARK_COLORS['background']

    rose_pine = build_theme(ROSE_PINE_MODE)
    assert rose_pine.is_light is False
    assert rose_pine.display_name == 'Rosé Pine'
    assert rose_pine.background == ROSE_PINE_COLORS['background']
