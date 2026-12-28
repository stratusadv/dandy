import json
from pathlib import Path

from dandy_ide.domain.keymap import COMMANDS, Keymap, display_spelling, parse_chord
from dandy_ide.domain.settings import (
    APP_CONTROLS_GROUP,
    DEFAULT_SCHEMA,
    KEYBINDINGS_GROUP,
    WorkspaceSettings,
)
from dandy_ide.infrastructure.json_keymap import JsonKeymapRepository, default_chords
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
    path.write_text(content, encoding="utf-8")


def test_defaults_file_alone_loads_the_shipped_map(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    assert repository(tmp_path).load() == default_chords()


def test_user_file_overrides_the_defaults_file(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    write(keymap_path(tmp_path), json.dumps({"panel_plan": "ctrl+t"}))
    chords = repository(tmp_path).load()
    assert chords["panel_plan"] == "ctrl+t"
    assert chords["panel_explore"] == "1"
    assert Keymap.from_mapping(chords).chord_text("panel_plan") == "ctrl+t"


def test_missing_files_load_empty(tmp_path):
    assert repository(tmp_path).load() == {}


def test_truncated_or_non_object_files_fall_back_to_empty(tmp_path):
    write(keymap_defaults_path(tmp_path), '{"panel_task": "ctrl+t"')
    write(keymap_path(tmp_path), "[1, 2]")
    assert repository(tmp_path).load() == {}


def test_save_writes_the_whole_map_to_the_user_file_only(tmp_path):
    write(keymap_defaults_path(tmp_path), json.dumps(default_chords()))
    keymap = Keymap.from_mapping(repository(tmp_path).load())
    keymap.rebind("panel_explore", parse_chord("ctrl+e"))
    repository(tmp_path).save(keymap.bindings())
    saved = json.loads(keymap_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["panel_explore"] == "ctrl+e"
    assert saved["panel_spec"] == "3"
    assert (
        json.loads(keymap_defaults_path(tmp_path).read_text(encoding="utf-8"))
        == default_chords()
    )


def test_saved_file_round_trips_through_the_aggregate(tmp_path):
    keymap = Keymap.from_mapping({"keybindings": "ctrl+shift+k", "field_backspace": ""})
    repository(tmp_path).save(keymap.bindings())
    reloaded = Keymap.from_mapping(repository(tmp_path).load())
    assert reloaded.bindings() == keymap.bindings()
    assert reloaded.display("field_backspace") == "unbound"


def test_shipped_defaults_file_matches_the_registry():
    assert (
        json.loads(bundled_keymap_defaults_path().read_text(encoding="utf-8"))
        == default_chords()
    )


def test_keybindings_chords_exist_nowhere_but_the_keymap_artifacts():
    schema_props = json.loads(bundled_settings_schema_path().read_text(encoding="utf-8"))[
        "properties"
    ]
    assert schema_props["app_controls"]["properties"] == APP_CONTROLS_GROUP["properties"]
    assert DEFAULT_SCHEMA["app_controls"] == APP_CONTROLS_GROUP
    assert "maximize_window" not in APP_CONTROLS_GROUP["properties"]
    assert "toggle_full_screen" not in APP_CONTROLS_GROUP["properties"]

    declared = schema_props["keybindings"]["properties"]
    assert declared == KEYBINDINGS_GROUP["properties"]
    assert DEFAULT_SCHEMA["keybindings"] == KEYBINDINGS_GROUP
    assert set(declared) == set(COMMANDS)
    shipped_keymap = json.loads(bundled_keymap_defaults_path().read_text(encoding="utf-8"))
    for row_name, spec in declared.items():
        command = spec.get("command")
        assert isinstance(command, str), f"{row_name} must link a keymap command"
        assert "default" not in spec, f"{row_name} must not restate its chord"
        registry = COMMANDS[command]
        shipped_chord = parse_chord(shipped_keymap[command])
        assert shipped_chord == parse_chord(registry.default_chord)
        mirrored = parse_chord(WorkspaceSettings().get(f"keybindings.{row_name}"))
        assert mirrored == shipped_chord


def test_a_rebinded_chord_shows_in_the_settings_row_immediately():
    keymap = Keymap()
    keymap.rebind("maximize_window", parse_chord("alt+ctrl+return"))
    label_by_command = {
        command: display_spelling(keymap.display(command))
        for command in ("maximize_window", "toggle_full_screen")
    }
    settings = WorkspaceSettings()
    settings.bind_chord_resolver(label_by_command.get)
    assert settings.display("maximize_window") == "alt+ctrl+enter"
    assert settings.values()["app_controls"]["key_repeat"] is True
