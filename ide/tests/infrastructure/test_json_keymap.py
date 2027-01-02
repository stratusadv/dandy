import json
from pathlib import Path

from dandy_ide.domain.keymap import CATEGORIES, COMMANDS, Keymap, display_spelling, parse_chord
from dandy_ide.domain.settings import (
    APP_CONTROLS_GROUP,
    DEFAULT_SCHEMA,
    KEYBINDINGS_GROUP,
    WorkspaceSettings,
)
from dandy_ide.infrastructure.json.keymap import JsonKeymapRepository, default_chords
from dandy_ide.infrastructure.state_paths import (
    bundled_keymap_defaults_path,
    bundled_settings_schema_path,
    keymap_defaults_path,
    keymap_path,
)


def repository(root: Path) -> JsonKeymapRepository:
    return JsonKeymapRepository(keymap_defaults_path(root), keymap_path(root))


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')


def test_defaults_file_alone_loads_the_shipped_map(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    assert repository(tmp_path).load() == default_chords()


def test_user_file_overrides_the_defaults_file(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    write(keymap_path(tmp_path), json.dumps({'panel_build': 'ctrl+t'}))
    chords = repository(tmp_path).load()
    assert chords['panel_build'] == 'ctrl+t'
    assert chords['panel_explore'] == ['1', 'e']
    assert Keymap.from_mapping(chords).chord_text('panel_build') == 'ctrl+t'


def test_missing_files_load_empty(tmp_path):
    assert repository(tmp_path).load() == {}


def test_truncated_or_non_object_files_fall_back_to_empty(tmp_path):
    write(keymap_defaults_path(tmp_path), '{"panel_task": "ctrl+t"')
    write(keymap_path(tmp_path), '[1, 2]')
    assert repository(tmp_path).load() == {}


def test_save_writes_the_whole_map_to_the_user_file_only(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    keymap = Keymap.from_mapping(repository(tmp_path).load())
    keymap.rebind('panel_explore', parse_chord('ctrl+e'))
    repository(tmp_path).save(keymap.bindings())
    saved = json.loads(keymap_path(tmp_path).read_text(encoding='utf-8'))
    assert saved['panel_explore'] == 'ctrl+e'
    assert saved['panel_build'] == ['3', 'b']
    assert (
        json.loads(keymap_defaults_path(tmp_path).read_text(encoding='utf-8')) == default_chords()
    )


def test_saved_file_round_trips_through_the_aggregate(tmp_path):
    keymap = Keymap.from_mapping({'keybindings': ['ctrl+shift+k', 'f1'], 'field_backspace': ''})
    repository(tmp_path).save(keymap.bindings())
    reloaded = Keymap.from_mapping(repository(tmp_path).load())
    assert reloaded.bindings() == keymap.bindings()
    assert reloaded.display('field_backspace') == 'unbound'
    assert reloaded.chords_text('keybindings') == ('ctrl+shift+k', 'f1')


def test_shipped_defaults_file_matches_the_registry():
    assert (
        json.loads(bundled_keymap_defaults_path().read_text(encoding='utf-8')) == default_chords()
    )


def test_keybindings_chords_exist_nowhere_but_the_keymap_artifacts():
    schema_props = json.loads(bundled_settings_schema_path().read_text(encoding='utf-8'))[
        'properties'
    ]
    assert schema_props['app_controls']['properties'] == APP_CONTROLS_GROUP['properties']
    assert DEFAULT_SCHEMA['app_controls'] == APP_CONTROLS_GROUP
    assert 'maximize_window' not in APP_CONTROLS_GROUP['properties']
    assert 'toggle_full_screen' not in APP_CONTROLS_GROUP['properties']

    declared_categories = schema_props['keybindings']['properties']
    assert declared_categories == KEYBINDINGS_GROUP['properties']
    assert DEFAULT_SCHEMA['keybindings'] == KEYBINDINGS_GROUP
    assert list(declared_categories) == list(CATEGORIES)

    shipped_keymap = json.loads(bundled_keymap_defaults_path().read_text(encoding='utf-8'))
    seen_commands: set[str] = set()
    settings = WorkspaceSettings()
    for category_id, category_node in declared_categories.items():
        assert category_node['type'] == 'object'
        assert category_node['title'] == CATEGORIES[category_id].title
        for row_name, spec in category_node['properties'].items():
            command = spec.get('command')
            assert isinstance(command, str), f'{category_id}.{row_name} must link a keymap command'
            assert 'default' not in spec, f'{category_id}.{row_name} must not restate its chord'
            registry = COMMANDS[command]
            assert registry.category == category_id
            seen_commands.add(command)
            shipped_raw = shipped_keymap[command]
            shipped_list = shipped_raw if isinstance(shipped_raw, list) else [shipped_raw]
            shipped_chords = [parse_chord(item) for item in shipped_list]
            registry_chords = [parse_chord(item) for item in registry.default_chords]
            assert shipped_chords == registry_chords
            mirrored_text = str(settings.get(f'keybindings.{category_id}.{row_name}'))
            mirrored_chords = [parse_chord(part.strip()) for part in mirrored_text.split(',')]
            assert mirrored_chords == shipped_chords
    assert seen_commands == set(COMMANDS)


def test_a_rebinded_chord_shows_in_the_settings_row_immediately():
    keymap = Keymap()
    keymap.rebind('maximize_window', parse_chord('alt+ctrl+return'))
    label_by_command = {
        command: display_spelling(keymap.display(command))
        for command in ('maximize_window', 'toggle_full_screen')
    }
    settings = WorkspaceSettings()
    settings.bind_chord_resolver(label_by_command.get)
    assert settings.display('maximize_window') == 'alt+ctrl+enter'
    assert settings.values()['app_controls']['key_repeat'] is True
