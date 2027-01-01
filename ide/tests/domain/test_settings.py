import pytest

from dandy_ide.domain.events import FeedbackEvent, NotificationKind
from dandy_ide.domain.exceptions import UnknownSettingUsageError
from dandy_ide.domain.keymap import CATEGORIES, COMMANDS
from dandy_ide.domain.settings import MAXIMUM_UI_SCALE, MINIMUM_UI_SCALE, WorkspaceSettings


def test_defaults_from_schema():
    settings = WorkspaceSettings()
    assert settings.animations is True
    assert settings.sound is True
    expected_keybinding_keys = [
        f'keybindings.{spec.category}.{spec.identifier}'
        for category in CATEGORIES
        for spec in COMMANDS.values()
        if spec.category == category
    ]
    assert settings.keys() == [
        'appearance.theme',
        'appearance.ui_scale',
        'appearance.animations',
        'sounds.sound',
        'sounds.spec_complete',
        'sounds.complete',
        'sounds.create',
        'sounds.deviation',
        'sounds.error',
        'sounds.select',
        'sounds.panel_switch',
        'sounds.navigate',
        'sounds.reorder_up',
        'sounds.reorder_down',
        'sounds.open_overlay',
        'sounds.close_overlay',
        'sounds.terminal_bell',
        'notifications.enabled',
        'notifications.when',
        'notifications.spec_complete',
        'notifications.plan_complete',
        'notifications.questions_ready',
        'notifications.deviation',
        'notifications.discover_reply',
        'notifications.error',
        'effects.tube_tv',
        'effects.rain_effect',
        'effects.desk_moths',
        'effects.caustics',
        'effects.blueprint',
        'effects.koi_pond',
        'effects.retro_neon',
        'effects.synapse',
        'effects.terminal_climate',
        'effects.data_goblin',
        'effects.autumn_breeze',
        'typography.interface_font',
        'typography.code_font',
        'typography.interface_font_size',
        'typography.code_font_size',
        'terminal.shell_profile',
        'terminal.scrollback_lines',
        'terminal.cursor_style',
        'terminal.cursor_blink',
        'terminal.auto_activate_venv',
        'performance.frame_rate',
        'app_controls.key_repeat',
        'app_controls.key_repeat_speed',
        'app_controls.scroll_speed',
        *expected_keybinding_keys,
        'intelligence.challenge_level',
    ]


def test_values_override_and_unknown_ignored():
    settings = WorkspaceSettings(values={'key_repeat_speed': 'fast', 'bogus': 1})
    assert settings.key_repeat_speed == 'fast'
    assert 'bogus' not in settings.values()


def test_toggle_and_cycle():
    settings = WorkspaceSettings()
    settings.toggle('sound')
    assert settings.sound is False
    settings.cycle('key_repeat_speed')
    assert settings.key_repeat_speed == 'fast'
    settings.cycle('key_repeat_speed')
    assert settings.key_repeat_speed == 'slow'


def test_kind_label_choices():
    settings = WorkspaceSettings()
    assert settings.kind('key_repeat_speed') == 'choice'
    assert settings.kind('animations') == 'boolean'
    assert settings.choices('key_repeat_speed') == ['slow', 'normal', 'fast']
    assert settings.label('animations') == 'Animations'


def test_custom_schema_drives_settings():
    schema = {'foo': {'type': 'boolean', 'default': False, 'title': 'Foo'}}
    settings = WorkspaceSettings(schema=schema)
    assert settings.keys() == ['foo']
    assert settings.get('foo') is False
    settings.toggle('foo')
    assert settings.get('foo') is True


def test_ui_scale_auto_uses_the_detected_factor():
    settings = WorkspaceSettings(detected_scale_factor=1.25)
    assert settings.ui_scale_choice == 'auto'
    assert settings.ui_scale == 1.25


def test_ui_scale_choice_overrides_the_detected_factor():
    settings = WorkspaceSettings(values={'ui_scale': '2'}, detected_scale_factor=1.25)
    assert settings.ui_scale == 2.0


def test_ui_scale_clamps_to_the_supported_range():
    assert WorkspaceSettings(values={'ui_scale': '4'}).ui_scale == MAXIMUM_UI_SCALE
    assert WorkspaceSettings(values={'ui_scale': 'wide'}).ui_scale == MINIMUM_UI_SCALE
    assert WorkspaceSettings(detected_scale_factor=6.0).ui_scale == MAXIMUM_UI_SCALE


def test_ui_scale_cycles_through_the_overlay_choices():
    settings = WorkspaceSettings()
    settings.cycle('ui_scale')
    assert settings.ui_scale_choice == '1'
    settings.cycle('ui_scale')
    assert settings.ui_scale_choice == '1.25'


def test_ui_scale_steps_and_resets_and_tracks_live_display_updates():
    settings = WorkspaceSettings(detected_scale_factor=1.25, detected_refresh_rate=60)
    assert settings.ui_scale == 1.25
    assert settings.frame_rate == 60

    assert settings.set_detected_scale_factor(1.75) is True
    assert settings.set_detected_scale_factor(1.75) is False
    assert settings.ui_scale == 1.75
    assert settings.set_detected_refresh_rate(120) is True
    assert settings.frame_rate == 120

    assert settings.step_ui_scale(1) == 2.0
    assert settings.ui_scale_choice == '2'
    assert settings.step_ui_scale(1) == 2.0
    assert settings.step_ui_scale(-1) == 1.75
    assert settings.ui_scale_choice == '1.75'
    assert settings.step_ui_scale(-1) == 1.5
    assert settings.step_ui_scale(-1) == 1.25
    assert settings.step_ui_scale(-1) == 1.0
    assert settings.step_ui_scale(-1) == 1.0

    assert settings.reset_ui_scale() == 1.75
    assert settings.ui_scale_choice == 'auto'


def test_tube_tv_levels_and_legacy_crt_migration():
    settings = WorkspaceSettings()
    assert settings.holds('appearance.crt_effect') is None
    assert settings.tube_tv == 'off'
    assert settings.tube_tv_active is False
    assert settings.crt_effect is False
    assert settings.kind('tube_tv') == 'choice'
    assert settings.label('tube_tv') == 'Tube TV'
    assert settings.choices('tube_tv') == ['off', 'subtle', 'normal', 'heavy', 'vintage']
    assert settings.display('tube_tv') == 'Off'

    for raw, label in (
        ('subtle', 'Subtle'),
        ('normal', 'Normal'),
        ('heavy', 'Heavy'),
        ('vintage', 'Vintage'),
        ('off', 'Off'),
    ):
        settings.cycle('tube_tv')
        assert settings.tube_tv == raw
        assert settings.tube_tv_active is (raw != 'off')
        assert settings.display('tube_tv') == label

    assert WorkspaceSettings(values={'crt_effect': True}).tube_tv == 'normal'
    assert WorkspaceSettings(values={'appearance': {'crt_effect': True}}).tube_tv == 'normal'
    assert WorkspaceSettings(values={'crt_effect': True}).crt_effect is True


def test_creative_effects_cycle_levels_and_track_animation_state():
    settings = WorkspaceSettings()
    assert settings.has_animated_effects is False

    for key, expected_label, expected_choices in (
        ('desk_moths', 'Desk Moths', ['off', 'single', 'pair', 'flock']),
        ('caustics', 'Water Caustics', ['off', 'gentle', 'lagoon', 'deep']),
        ('blueprint', 'Blueprint', ['off', 'trace', 'classic', 'vellum']),
        ('koi_pond', 'Koi Pond', ['off', 'quiet', 'pond', 'lively']),
        ('retro_neon', 'Retro Neon', ['off', 'arcade', 'outrun', 'cyberpunk']),
        ('autumn_breeze', 'Autumn Breeze', ['off', 'breeze', 'gust', 'squall']),
    ):
        assert settings.kind(key) == 'choice'
        assert settings.label(key) == expected_label
        assert settings.choices(key) == expected_choices
        assert settings.display(key) == 'Off'
        settings.cycle(key)
        assert settings.display(key) == expected_choices[1].capitalize()

    assert settings.desk_moths == 'single'
    assert settings.caustics == 'gentle'
    assert settings.blueprint == 'trace'
    assert settings.koi_pond == 'quiet'
    assert settings.retro_neon == 'arcade'
    assert settings.autumn_breeze == 'breeze'
    assert settings.has_animated_effects is True


def test_rain_effect_cycles_levels_and_displays_capitalized_labels():
    settings = WorkspaceSettings()
    assert settings.rain_effect == 'off'
    assert settings.rain_effect_active is False
    assert settings.kind('rain_effect') == 'choice'
    assert settings.label('rain_effect') == 'Rain Effect'
    assert settings.label('effects') == 'Effects'
    assert settings.choices('rain_effect') == ['off', 'light', 'normal', 'heavy', 'storm']
    assert settings.display('rain_effect') == 'Off'

    expected = [
        ('light', 'Light'),
        ('normal', 'Normal'),
        ('heavy', 'Heavy'),
        ('storm', 'Storm'),
        ('off', 'Off'),
    ]
    for raw, label in expected:
        settings.cycle('rain_effect')
        assert settings.rain_effect == raw
        assert settings.rain_effect_active is (raw != 'off')
        assert settings.display('rain_effect') == label

    settings.rain_effect = 'invalid_level'
    assert settings.rain_effect == 'off'
    assert WorkspaceSettings(values={'effects': {'rain_effect': 'storm'}}).rain_effect == 'storm'


def test_theme_defaults_to_the_system_choice():
    settings = WorkspaceSettings()
    assert settings.theme_choice == 'system'
    assert settings.kind('theme') == 'choice'
    assert settings.label('theme') == 'Theme'
    assert settings.choices('theme') == [
        'system',
        'light',
        'dark',
        'cyan_light',
        'one_dark',
        'rose_pine',
    ]


def test_system_theme_follows_the_detected_desktop_mode():
    assert WorkspaceSettings(detected_theme_mode='light').theme_mode == 'light'
    assert WorkspaceSettings(detected_theme_mode='dark').theme_mode == 'dark'
    assert WorkspaceSettings().theme_mode == 'dark'


def test_the_system_pill_shows_what_the_desktop_resolved_to():
    assert WorkspaceSettings(detected_theme_mode='light').display('theme') == 'system (light)'
    assert WorkspaceSettings(values={'theme': 'dark'}).display('theme') == 'dark'
    assert WorkspaceSettings(values={'theme': 'cyan_light'}).display('theme') == 'Cyan Light'
    assert WorkspaceSettings(values={'theme': 'one_dark'}).display('theme') == 'One Dark'
    assert WorkspaceSettings(values={'theme': 'rose_pine'}).display('theme') == 'Rosé Pine'
    assert WorkspaceSettings().display('key_repeat_speed') == 'normal'


def test_schema_groups_open_as_flyouts():
    settings = WorkspaceSettings()
    assert settings.at_root()
    assert settings.entries_at(()) == [
        'appearance',
        'sounds',
        'notifications',
        'effects',
        'typography',
        'terminal',
        'performance',
        'app_controls',
        'keybindings',
        'intelligence',
    ]
    assert settings.kind('appearance') == 'group'
    assert settings.label('appearance') == 'Appearance'
    settings.open_group('appearance')
    assert settings.menu == ('appearance',)
    assert settings.menu_levels() == [(), ('appearance',)]
    assert settings.entries_at(('appearance',)) == [
        'appearance.theme',
        'appearance.ui_scale',
        'appearance.animations',
    ]
    assert settings.is_open('appearance') is True
    assert settings.label('appearance.theme') == 'Theme'


def test_clicking_another_group_switches_the_flyout():
    settings = WorkspaceSettings()
    settings.open_group('appearance')
    settings.open_group('agent')
    assert settings.menu == ('agent',)
    assert settings.menu_levels() == [(), ('agent',)]
    settings.open_group('agent')
    assert settings.at_root()


def test_flyouts_nest_as_deep_as_the_schema_does():
    schema = {
        'outer': {
            'type': 'object',
            'title': 'Outer',
            'properties': {
                'inner': {
                    'type': 'object',
                    'title': 'Inner',
                    'properties': {'deep': {'type': 'boolean', 'default': True, 'title': 'Deep'}},
                }
            },
        }
    }
    settings = WorkspaceSettings(schema=schema)
    settings.open_group('outer.inner')
    assert settings.menu == ('outer', 'inner')
    assert settings.menu_levels() == [(), ('outer',), ('outer', 'inner')]
    assert settings.entries_at(('outer', 'inner')) == ['outer.inner.deep']
    settings.leave()
    assert settings.menu == ('outer',)
    settings.go_root()
    assert settings.at_root()


def test_a_setting_resolves_from_a_path_or_a_logical_name():
    settings = WorkspaceSettings()
    settings.open_group('appearance')
    assert settings.get('appearance.theme') == 'system'
    assert settings.get('theme') == 'system'
    settings.set('animations', False)
    assert settings.animations is False
    assert settings.is_group('appearance.animations') is False
    assert settings.is_group('app_controls') is True


def test_values_are_saved_in_the_schema_shape():
    settings = WorkspaceSettings()
    settings.theme_choice = 'dark'
    settings.sound = False
    assert settings.values() == {
        'appearance': {'theme': 'dark', 'ui_scale': 'auto', 'animations': True},
        'sounds': {
            'sound': False,
            'spec_complete': True,
            'complete': True,
            'create': True,
            'deviation': True,
            'error': True,
            'select': True,
            'panel_switch': True,
            'navigate': True,
            'reorder_up': True,
            'reorder_down': True,
            'open_overlay': True,
            'close_overlay': True,
            'terminal_bell': True,
        },
        'notifications': {
            'enabled': True,
            'when': 'unfocused',
            'spec_complete': True,
            'plan_complete': True,
            'questions_ready': True,
            'deviation': True,
            'discover_reply': True,
            'error': True,
        },
        'effects': {
            'tube_tv': 'off',
            'rain_effect': 'off',
            'desk_moths': 'off',
            'caustics': 'off',
            'blueprint': 'off',
            'koi_pond': 'off',
            'retro_neon': 'off',
            'synapse': 'off',
            'terminal_climate': 'off',
            'data_goblin': 'off',
            'autumn_breeze': 'off',
        },
        'typography': {
            'interface_font': 'Iosevka Mono',
            'code_font': 'Iosevka Mono',
            'interface_font_size': '13',
            'code_font_size': '13',
        },
        'terminal': {
            'shell_profile': 'auto',
            'scrollback_lines': '5000',
            'cursor_style': 'block',
            'cursor_blink': True,
            'auto_activate_venv': False,
        },
        'performance': {'frame_rate': 'auto'},
        'app_controls': {
            'key_repeat': True,
            'key_repeat_speed': 'normal',
            'scroll_speed': 'normal',
        },
        'intelligence': {'challenge_level': 'balanced'},
    }


def test_a_flat_values_file_from_an_older_build_still_loads():
    settings = WorkspaceSettings(
        values={'theme': 'light', 'key_repeat_speed': 'fast', 'crt_effect': True, 'unknown': 1}
    )
    assert settings.theme_choice == 'light'
    assert settings.key_repeat_speed == 'fast'
    assert settings.crt_effect is True
    assert settings.has_value('theme') is True
    assert settings.has_value('ui_scale') is False
    assert 'unknown' not in settings.values()


def test_a_retired_nested_value_is_dropped_on_load():
    settings = WorkspaceSettings(
        values={'performance': {'frame_rate': '60', 'legacy_boost': False}}
    )
    assert settings.frame_rate_choice == '60'
    assert 'legacy_boost' not in settings.keys()
    assert not hasattr(settings, 'legacy_boost')
    assert 'legacy_boost' not in settings.values()['performance']
    with pytest.raises(UnknownSettingUsageError):
        settings.get('legacy_boost')


def test_an_unknown_setting_key_is_rejected():
    settings = WorkspaceSettings()
    with pytest.raises(UnknownSettingUsageError):
        settings.get('nonexistent')


def test_a_pinned_theme_ignores_the_detected_desktop_mode():
    settings = WorkspaceSettings(values={'theme': 'dark'}, detected_theme_mode='light')
    assert settings.theme_choice == 'dark'
    assert settings.theme_mode == 'dark'
    settings.theme_choice = 'light'
    assert settings.theme_mode == 'light'


def test_theme_cycles_through_system_light_dark():
    settings = WorkspaceSettings()
    for expected in ('light', 'dark', 'cyan_light', 'one_dark', 'rose_pine', 'system'):
        settings.cycle('theme')
        assert settings.theme_choice == expected


def test_app_controls_declares_repeat_defaults_and_keybindings_declares_window_chords():
    settings = WorkspaceSettings()
    assert settings.entries_at(('app_controls',)) == [
        'app_controls.key_repeat',
        'app_controls.key_repeat_speed',
        'app_controls.scroll_speed',
    ]
    assert settings.label('app_controls') == 'Controls'
    assert settings.label('keybindings') == 'Keybindings'
    assert settings.entries_at(('keybindings',)) == [
        f'keybindings.{category}' for category in CATEGORIES
    ]
    assert 'keybindings.window.maximize_window' in settings.entries_at(('keybindings', 'window'))
    assert 'keybindings.window.toggle_full_screen' in settings.entries_at(('keybindings', 'window'))
    assert settings.holds('keybindings.maximize_window') == 'keybindings.window.maximize_window'
    assert settings.chord_command('maximize_window') == 'maximize_window'
    assert settings.chord_command('toggle_full_screen') == 'toggle_full_screen'
    assert settings.get('maximize_window') == 'alt+enter'
    assert settings.get('toggle_full_screen') == 'ctrl+alt+enter'
    assert settings.key_repeat is True
    assert settings.key_repeat_speed == 'normal'
    assert settings.key_repeat_millis == (400, 33)
    assert settings.kind('key_repeat_speed') == 'choice'
    assert settings.display('key_repeat') == 'on'
    assert settings.scroll_speed == 'normal'
    assert settings.scroll_speed_multiplier == 1.0
    assert settings.choices('scroll_speed') == ['slow', 'normal', 'fast']
    assert settings.is_segmented_choice('app_controls.scroll_speed') is True
    settings.scroll_speed = 'slow'
    assert settings.scroll_speed_multiplier < 1.0
    settings.scroll_speed = 'fast'
    assert settings.scroll_speed_multiplier > 1.0


def test_chord_rows_mirror_the_keymap_and_are_never_persisted():
    settings = WorkspaceSettings(
        values={
            'keybindings': {'maximize_window': 'ctrl+shift+up', 'toggle_full_screen': 'f11'},
            'app_controls': {'key_repeat': False, 'key_repeat_speed': 'fast'},
        }
    )
    assert settings.get('maximize_window') == 'alt+enter'
    assert settings.has_value('maximize_window') is False
    assert 'keybindings' not in settings.values()
    assert 'maximize_window' not in settings.values()['app_controls']
    assert settings.key_repeat_millis is None
    settings.key_repeat = True
    assert settings.key_repeat_millis == (250, 16)
    settings.cycle('key_repeat_speed')
    assert settings.key_repeat_millis == (600, 60)


def test_a_bound_chord_shows_the_live_binding_once_resolved():
    settings = WorkspaceSettings()
    settings.bind_chord_resolver(
        lambda command: {'maximize_window': 'alt+ctrl+return'}.get(command, 'unbound')
    )
    assert settings.display('maximize_window') == 'alt+ctrl+return'
    assert settings.display('toggle_full_screen') == 'unbound'
    assert settings.display('key_repeat') == 'on'


def test_repeat_speed_reports_inactive_when_key_repeat_is_disabled():
    settings = WorkspaceSettings()
    assert settings.is_inactive('key_repeat_speed') is False
    assert settings.is_inactive('key_repeat') is False

    settings.key_repeat = False
    assert settings.is_inactive('app_controls.key_repeat_speed') is True
    assert settings.is_inactive('key_repeat') is False


def test_typography_settings_defaults_cycling_and_display():
    settings = WorkspaceSettings()
    assert settings.label('typography') == 'Typography'
    assert settings.entries_at(('typography',)) == [
        'typography.interface_font',
        'typography.code_font',
        'typography.interface_font_size',
        'typography.code_font_size',
    ]
    assert settings.label('code_font') == 'Code Font'
    assert settings.label('code_font_size') == 'Code Font Size'
    assert settings.interface_font == 'Iosevka Mono'
    assert settings.code_font == 'Iosevka Mono'
    assert settings.interface_font_size == 13
    assert settings.code_font_size == 13
    assert settings.display('interface_font') == 'Iosevka Mono'
    assert settings.display('interface_font_size') == '13px'
    assert settings.display('code_font_size') == '13px'

    settings.cycle('interface_font')
    settings.cycle('code_font_size')
    assert settings.interface_font == 'JetBrains Mono'
    assert settings.code_font_size == 14
    assert settings.display('code_font_size') == '14px'

    settings.interface_font_size = 99
    settings.code_font_size = 2
    assert settings.interface_font_size == 24
    assert settings.code_font_size == 10

    migrated = WorkspaceSettings(
        values={'typography': {'reading_font': 'Fira Code', 'reading_font_size': '16'}}
    )
    assert migrated.code_font == 'Fira Code'
    assert migrated.code_font_size == 16
    assert 'reading_font' not in migrated.values()['typography']
    assert migrated.values()['typography']['code_font'] == 'Fira Code'


def test_performance_frame_rate_defaults_display_cycling_and_clamping():
    settings = WorkspaceSettings(detected_refresh_rate=144)
    assert settings.label('performance') == 'Performance'
    assert settings.entries_at(('performance',)) == ['performance.frame_rate']
    assert settings.kind('frame_rate') == 'choice'
    assert settings.choices('frame_rate') == ['auto', '60', '120', '144', '240', 'unlimited']
    assert settings.frame_rate_choice == 'auto'
    assert settings.frame_rate == 144
    assert settings.display('frame_rate') == 'auto (144 fps)'

    for expected_choice, expected_fps, expected_display in (
        ('60', 60, '60 fps'),
        ('120', 120, '120 fps'),
        ('144', 144, '144 fps'),
        ('240', 240, '240 fps'),
        ('unlimited', 0, 'unlimited'),
        ('auto', 144, 'auto (144 fps)'),
    ):
        settings.cycle('frame_rate')
        assert settings.frame_rate_choice == expected_choice
        assert settings.frame_rate == expected_fps
        assert settings.display('frame_rate') == expected_display

    assert WorkspaceSettings(detected_refresh_rate=5).frame_rate == 30
    assert WorkspaceSettings(detected_refresh_rate=999).frame_rate == 360
    assert (
        WorkspaceSettings(
            values={'performance': {'frame_rate': 'bogus'}}, detected_refresh_rate=120
        ).frame_rate
        == 120
    )


def test_settings_dropdown_and_segmented_control_state() -> None:
    settings = WorkspaceSettings(detected_theme_mode='dark', detected_refresh_rate=120)

    assert settings.is_dropdown_choice('appearance.theme') is True
    assert settings.is_dropdown_choice('typography.interface_font') is True
    assert settings.is_dropdown_choice('effects.tube_tv') is True
    assert settings.is_dropdown_choice('sounds.sound') is False
    assert settings.is_segmented_choice('app_controls.key_repeat_speed') is True
    assert settings.is_dropdown_choice('app_controls.key_repeat_speed') is False

    assert settings.display_choice('appearance.theme', 'system') == 'system (dark)'
    assert settings.display_choice('appearance.theme', 'one_dark') == 'One Dark'
    assert settings.display_choice('performance.frame_rate', 'auto') == 'auto (120 fps)'
    assert settings.display_choice('performance.frame_rate', '60') == '60 fps'
    assert settings.display_choice('effects.tube_tv', 'vintage') == 'Vintage'

    assert settings.open_dropdown is None
    assert settings.toggle_dropdown('appearance.theme') is True
    assert settings.open_dropdown == 'appearance.theme'
    assert settings.scroll_dropdown_by(2, max_scroll=3) == 2
    assert settings.scroll_dropdown_by(5, max_scroll=3) == 3

    settings.set('appearance.theme', 'one_dark')
    assert settings.open_dropdown is None
    assert settings.dropdown_scroll == 0

    assert settings.toggle_dropdown('typography.interface_font') is True
    settings.select_group('effects')
    assert settings.open_dropdown is None

    assert settings.toggle_dropdown('effects.tube_tv') is True
    settings.scroll_by(24, max_scroll=100)
    assert settings.open_dropdown is None


def test_sounds_group_per_event_toggles_inactive_state_and_legacy_migration() -> None:
    settings = WorkspaceSettings()
    assert settings.label('sounds') == 'Sounds'
    assert settings.label('sounds.sound') == 'All Sounds'
    assert settings.sound_event('sounds.sound') is None
    assert settings.sound_event('sounds.spec_complete') is FeedbackEvent.SPEC_COMPLETE
    assert settings.sound_event('appearance.animations') is None

    for event in FeedbackEvent:
        assert settings.is_sound_enabled(event) is True
        assert settings.is_inactive(f'sounds.{event.value}') is False

    settings.toggle('sounds.navigate')
    assert settings.is_sound_enabled(FeedbackEvent.NAVIGATE) is False
    assert settings.is_sound_enabled(FeedbackEvent.SPEC_COMPLETE) is True
    assert settings.is_inactive('sounds.navigate') is False

    settings.sound = False
    assert settings.is_inactive('sounds.sound') is False
    for event in FeedbackEvent:
        assert settings.is_sound_enabled(event) is False
        assert settings.is_inactive(f'sounds.{event.value}') is True

    migrated = WorkspaceSettings(values={'appearance': {'sound': False}})
    assert migrated.sound is False
    assert 'sound' not in migrated.values()['appearance']
    assert migrated.values()['sounds']['sound'] is False


def test_notifications_group_settings_focus_gating_and_inactive_state() -> None:
    settings = WorkspaceSettings()
    assert settings.label('notifications') == 'Notifications'
    assert settings.label('notifications.enabled') == 'Desktop Notifications'
    assert settings.display('notifications.when') == 'When Unfocused'
    assert settings.notification_kind('notifications.enabled') is None
    assert settings.notification_kind('notifications.when') is None
    assert (
        settings.notification_kind('notifications.spec_complete') is NotificationKind.SPEC_COMPLETE
    )

    for kind in NotificationKind:
        assert settings.is_notification_enabled(kind, window_focused=True) is False
        assert settings.is_notification_enabled(kind, window_focused=False) is True
        assert settings.is_inactive(f'notifications.{kind.value}') is False

    settings.notifications_when = 'always'
    assert settings.display('notifications.when') == 'Always'
    assert (
        settings.is_notification_enabled(NotificationKind.PLAN_COMPLETE, window_focused=True)
        is True
    )

    settings.toggle('notifications.discover_reply')
    assert (
        settings.is_notification_enabled(NotificationKind.DISCOVER_REPLY, window_focused=False)
        is False
    )
    assert (
        settings.is_notification_enabled(NotificationKind.PLAN_COMPLETE, window_focused=False)
        is True
    )

    settings.notifications_enabled = False
    assert settings.is_inactive('notifications.enabled') is False
    assert settings.is_inactive('notifications.when') is True
    for kind in NotificationKind:
        assert settings.is_notification_enabled(kind, window_focused=False) is False
        assert settings.is_inactive(f'notifications.{kind.value}') is True


def test_synapse_effect_setting_choices_and_active_flag() -> None:
    settings = WorkspaceSettings()
    assert settings.label('effects.synapse') == 'Synapse'
    assert settings.synapse == 'off'
    assert settings.synapse_active is False

    for choice in ('pulse', 'circuit', 'surge'):
        settings.synapse = choice
        assert settings.synapse == choice
        assert settings.synapse_active is True
        assert settings.display('effects.synapse') == choice.capitalize()

    settings.synapse = 'unknown'
    assert settings.synapse == 'off'
    assert settings.synapse_active is False


def test_terminal_climate_setting_choices_active_flag_and_animated_state() -> None:
    settings = WorkspaceSettings()
    assert settings.label('effects.terminal_climate') == 'Terminal Climate'
    assert settings.terminal_climate == 'off'
    assert settings.terminal_climate_active is False
    assert settings.has_animated_effects is False

    for choice in ('subtle', 'normal', 'intense'):
        settings.terminal_climate = choice
        assert settings.terminal_climate == choice
        assert settings.terminal_climate_active is True
        assert settings.has_animated_effects is True
        assert settings.display('effects.terminal_climate') == choice.capitalize()

    settings.terminal_climate = 'unknown'
    assert settings.terminal_climate == 'off'
    assert settings.terminal_climate_active is False
    assert settings.has_animated_effects is False


def test_data_goblin_setting_choices_active_flag_and_animated_state() -> None:
    settings = WorkspaceSettings()
    assert settings.label('effects.data_goblin') == 'Data Goblin'
    assert settings.data_goblin == 'off'
    assert settings.data_goblin_active is False
    assert settings.has_animated_effects is False

    for choice in ('prospector', 'hoarder', 'swarm'):
        settings.data_goblin = choice
        assert settings.data_goblin == choice
        assert settings.data_goblin_active is True
        assert settings.has_animated_effects is True
        assert settings.display('effects.data_goblin') == choice.capitalize()

    settings.data_goblin = 'unknown'
    assert settings.data_goblin == 'off'
    assert settings.data_goblin_active is False
    assert settings.has_animated_effects is False


def test_autumn_breeze_setting_choices_active_flag_and_animated_state() -> None:
    settings = WorkspaceSettings()
    assert settings.label('effects.autumn_breeze') == 'Autumn Breeze'
    assert settings.kind('effects.autumn_breeze') == 'choice'
    assert settings.choices('effects.autumn_breeze') == ['off', 'breeze', 'gust', 'squall']
    assert settings.autumn_breeze == 'off'
    assert settings.autumn_breeze_active is False
    assert settings.has_animated_effects is False

    for choice in ('breeze', 'gust', 'squall'):
        settings.autumn_breeze = choice
        assert settings.autumn_breeze == choice
        assert settings.autumn_breeze_active is True
        assert settings.has_animated_effects is True
        assert settings.display('effects.autumn_breeze') == choice.capitalize()

    settings.autumn_breeze = 'unknown'
    assert settings.autumn_breeze == 'off'
    assert settings.autumn_breeze_active is False
    assert settings.has_animated_effects is False
