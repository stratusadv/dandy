import json

from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.settings import WorkspaceSettings, key_repeat_millis
from dandy_ide.infrastructure.json.settings import JsonSettingsRepository
from dandy_ide.infrastructure.state_paths import bundled_settings_schema_path


def test_load_schema_properties_and_missing_values(tmp_path):
    schema_path = tmp_path / 's.schema.json'
    schema_path.write_text(json.dumps({'properties': {'x': {'type': 'boolean', 'default': True}}}))
    repository = JsonSettingsRepository(schema_path, tmp_path / 's.json')
    assert repository.load_schema() == {'x': {'type': 'boolean', 'default': True}}
    assert repository.load_values() == {}


def test_save_creates_parents_and_round_trips(tmp_path):
    repository = JsonSettingsRepository(tmp_path / 's.schema.json', tmp_path / 'nested' / 's.json')
    repository.save_values({'x': True})
    assert repository.load_values() == {'x': True}


def test_shipped_schema_app_controls_declares_repeat_behaviour(tmp_path):
    repository = JsonSettingsRepository(bundled_settings_schema_path(), tmp_path / 'values.json')
    controls = repository.load_schema()['app_controls']['properties']
    assert controls['key_repeat'] == {'type': 'boolean', 'default': True, 'title': 'Key Repeat'}
    assert controls['key_repeat_speed']['enum'] == ['slow', 'normal', 'fast']
    assert controls['key_repeat_speed']['default'] == 'normal'
    assert controls['scroll_speed'] == {
        'type': 'string',
        'enum': ['slow', 'normal', 'fast'],
        'default': 'normal',
        'title': 'Scroll Speed',
    }
    assert WorkspaceSettings().key_repeat_millis == key_repeat_millis('normal')
    assert (
        WorkspaceSettings(values={'app_controls': {'key_repeat': False}}).key_repeat_millis is None
    )


def test_shipped_schema_declares_typography_group(tmp_path):
    repository = JsonSettingsRepository(bundled_settings_schema_path(), tmp_path / 'values.json')
    typography = repository.load_schema()['typography']
    assert typography['title'] == 'Typography'
    assert list(typography['properties']) == [
        'interface_font',
        'code_font',
        'interface_font_size',
        'code_font_size',
    ]


def test_shipped_schema_declares_performance_group(tmp_path):
    repository = JsonSettingsRepository(bundled_settings_schema_path(), tmp_path / 'values.json')
    performance = repository.load_schema()['performance']
    assert performance['title'] == 'Performance'
    assert list(performance['properties']) == ['frame_rate']
    frame_rate = performance['properties']['frame_rate']
    assert frame_rate['default'] == 'auto'
    assert frame_rate['enum'] == ['auto', '60', '120', '144', '240', 'unlimited']


def test_retired_values_never_round_trip_through_the_file(tmp_path):
    values_path = tmp_path / 'values.json'
    values_path.write_text(json.dumps({'performance': {'frame_rate': '60', 'legacy_boost': True}}))
    repository = JsonSettingsRepository(bundled_settings_schema_path(), values_path)
    settings = WorkspaceSettings(schema=repository.load_schema(), values=repository.load_values())
    repository.save_values(settings.values())
    saved = json.loads(values_path.read_text())
    assert saved['performance']['frame_rate'] == '60'
    assert 'legacy_boost' not in saved['performance']


def test_shipped_schema_declares_effects_group(tmp_path):
    repository = JsonSettingsRepository(bundled_settings_schema_path(), tmp_path / 'values.json')
    schema = repository.load_schema()
    assert 'crt_effect' not in schema['appearance']['properties']
    effects = schema['effects']
    assert effects['title'] == 'Effects'
    assert list(effects['properties']) == [
        'tube_tv',
        'rain_effect',
        'desk_moths',
        'caustics',
        'blueprint',
        'koi_pond',
        'retro_neon',
        'synapse',
        'terminal_climate',
        'data_goblin',
        'autumn_breeze',
    ]
    tube_tv = effects['properties']['tube_tv']
    assert tube_tv['title'] == 'Tube TV'
    assert tube_tv['default'] == 'off'
    assert tube_tv['enum'] == ['off', 'subtle', 'normal', 'heavy', 'vintage']
    rain = effects['properties']['rain_effect']
    assert rain['title'] == 'Rain Effect'
    assert rain['default'] == 'off'
    assert rain['enum'] == ['off', 'light', 'normal', 'heavy', 'storm']
    assert effects['properties']['desk_moths']['enum'] == ['off', 'single', 'pair', 'flock']
    assert effects['properties']['caustics']['enum'] == ['off', 'gentle', 'lagoon', 'deep']
    assert effects['properties']['blueprint']['enum'] == ['off', 'trace', 'classic', 'vellum']
    assert effects['properties']['koi_pond']['enum'] == ['off', 'quiet', 'pond', 'lively']
    assert effects['properties']['retro_neon']['title'] == 'Retro Neon'
    assert effects['properties']['retro_neon']['enum'] == ['off', 'arcade', 'outrun', 'cyberpunk']
    assert effects['properties']['synapse']['title'] == 'Synapse'
    assert effects['properties']['synapse']['default'] == 'off'
    assert effects['properties']['synapse']['enum'] == ['off', 'pulse', 'circuit', 'surge']
    assert effects['properties']['terminal_climate']['title'] == 'Terminal Climate'
    assert effects['properties']['terminal_climate']['default'] == 'off'
    assert effects['properties']['terminal_climate']['enum'] == [
        'off',
        'subtle',
        'normal',
        'intense',
    ]
    assert effects['properties']['data_goblin']['title'] == 'Data Goblin'
    assert effects['properties']['data_goblin']['default'] == 'off'
    assert effects['properties']['data_goblin']['enum'] == ['off', 'prospector', 'hoarder', 'swarm']
    assert effects['properties']['autumn_breeze']['title'] == 'Autumn Breeze'
    assert effects['properties']['autumn_breeze']['default'] == 'off'
    assert effects['properties']['autumn_breeze']['enum'] == ['off', 'breeze', 'gust', 'squall']


def test_shipped_schema_declares_sounds_group(tmp_path):
    repository = JsonSettingsRepository(bundled_settings_schema_path(), tmp_path / 'values.json')
    schema = repository.load_schema()
    assert 'sound' not in schema['appearance']['properties']
    sounds = schema['sounds']
    assert sounds['title'] == 'Sounds'
    props = sounds['properties']
    assert props['sound'] == {'type': 'boolean', 'default': True, 'title': 'All Sounds'}
    declared_events = {
        spec['sound_event']
        for key, spec in props.items()
        if key != 'sound' and 'sound_event' in spec
    }
    assert declared_events == {event.value for event in FeedbackEvent}


def test_corrupt_settings_recovers_from_backup_or_falls_back_to_empty(tmp_path):
    values_path = tmp_path / 'settings.json'
    repository = JsonSettingsRepository(bundled_settings_schema_path(), values_path)
    repository.save_values({'appearance': {'theme': 'light'}})
    repository.save_values({'appearance': {'theme': 'dark'}})

    values_path.write_text('{corrupt', encoding='utf-8')
    recovered = repository.load_values()
    assert recovered == {'appearance': {'theme': 'light'}}
    assert repository.consume_recovery_notice() is not None

    (tmp_path / 'settings.json.bak').unlink()
    values_path.write_text('{still-corrupt', encoding='utf-8')
    assert repository.load_values() == {}
    assert repository.consume_recovery_notice() is not None
