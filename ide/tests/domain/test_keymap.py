from dandy_ide.domain.keymap import (
    COMMANDS,
    FIELD_SCOPE,
    GLOBAL_SCOPE,
    KeyChord,
    Keymap,
    parse_chord,
)


def test_chord_round_trip_is_canonical():
    assert str(parse_chord("ctrl+shift+left")) == "ctrl+shift+left"
    assert str(parse_chord("k")) == "k"
    assert parse_chord("ctrl+shift+left") == KeyChord(
        key="left", control=True, shift=True
    )


def test_chord_accepts_any_modifier_order_and_case():
    assert parse_chord("Left+CTRL+Shift") == parse_chord("ctrl+shift+left")
    assert parse_chord("a+alt") == KeyChord(key="a", alt=True)


def test_chord_aliases_fold_to_canonical():
    assert parse_chord("Esc") == KeyChord(key="escape")
    assert parse_chord("Enter") == KeyChord(key="return")
    assert parse_chord("control+k") == KeyChord(key="k", control=True)
    assert parse_chord("option+del") == KeyChord(key="delete", alt=True)
    assert parse_chord("pgup") == KeyChord(key="pageup")
    assert parse_chord("pgdn") == KeyChord(key="pagedown")
    assert parse_chord("kp1") == parse_chord("kp_1") == KeyChord(key="kp_1")
    assert parse_chord("num3") == KeyChord(key="kp_3")


def test_chord_rejects_malformed_spelling():
    assert parse_chord("") is None
    assert parse_chord("ctrl") is None
    assert parse_chord("a+b") is None
    assert parse_chord("shift+shift+a") is None
    assert parse_chord("hyper+a") is None
    assert parse_chord(None) is None
    assert parse_chord(5) is None


def test_default_keymap_covers_the_whole_registry():
    keymap = Keymap()
    assert keymap.commands() == list(COMMANDS)
    assert keymap.chord_text("panel_explore") == "1"
    assert keymap.chord_text("panel_discover") == "2"
    assert keymap.chord_text("panel_spec") == "3"
    assert keymap.chord_text("panel_plan") == "4"
    assert keymap.chord_text("command_palette") == "ctrl+p"
    assert keymap.chord_text("command_palette_commands") == "ctrl+shift+p"
    assert keymap.chord_text("keybindings") == "ctrl+k"
    assert keymap.chord_text("promote_plan") == "ctrl+up"
    assert keymap.chord_text("demote_plan") == "ctrl+down"
    assert keymap.chord_text("archive_item") == "ctrl+shift+a"
    assert keymap.chord_text("toggle_archived") == "alt+h"
    assert keymap.chord_text("field_commit") == "return"
    assert keymap.scope("field_cancel") == FIELD_SCOPE


def test_override_wins_and_unknown_entries_are_ignored():
    keymap = Keymap.from_mapping(
        {"panel_plan": "ctrl+t", "panel_nonsense": "ctrl+x", "bogus": "+"}
    )
    assert keymap.chord_text("panel_plan") == "ctrl+t"
    assert keymap.chord_text("panel_explore") == "1"
    assert keymap.bindings().keys() == set(COMMANDS)


def test_unparseable_chord_keeps_the_default_but_an_empty_one_unbinds():
    keymap = Keymap.from_mapping({"panel_spec": "ctrl+", "panel_explore": ""})
    assert keymap.chord_text("panel_spec") == "3"
    assert keymap.chord_text("panel_explore") == ""
    assert keymap.display("panel_explore") == "unbound"
    assert keymap.command_for(KeyChord(key="3"), GLOBAL_SCOPE) == "panel_spec"


def test_command_for_only_answers_in_its_own_scope():
    keymap = Keymap()
    assert keymap.command_for(KeyChord(key="escape"), GLOBAL_SCOPE) == "escape"
    assert keymap.command_for(KeyChord(key="escape"), FIELD_SCOPE) == "field_cancel"
    assert keymap.command_for(KeyChord(key="1"), FIELD_SCOPE) is None
    assert keymap.command_for(KeyChord(key="return"), GLOBAL_SCOPE) is None
    assert keymap.command_for(None) is None


def test_rebind_steals_the_chord_from_the_command_that_had_it():
    keymap = Keymap()
    assert keymap.rebind("panel_explore", KeyChord(key="4")) is True
    assert keymap.chord_text("panel_explore") == "4"
    assert keymap.chord_text("panel_plan") == ""
    assert keymap.command_for(KeyChord(key="4"), GLOBAL_SCOPE) == "panel_explore"


def test_rebind_across_scopes_keeps_both_commands():
    keymap = Keymap()
    assert keymap.rebind("panel_explore", KeyChord(key="escape")) is True
    assert keymap.chord_text("panel_explore") == "escape"
    assert keymap.command_for(KeyChord(key="escape"), GLOBAL_SCOPE) == "panel_explore"
    assert keymap.command_for(KeyChord(key="escape"), FIELD_SCOPE) == "field_cancel"


def test_rebind_rejects_unknown_commands():
    keymap = Keymap()
    assert keymap.rebind("panel_nonsense", KeyChord(key="k")) is False
    assert keymap.command_for(KeyChord(key="k"), GLOBAL_SCOPE) is None


def test_bindings_round_trip_through_mapping():
    keymap = Keymap.from_mapping(
        {"quit": "ctrl+q", "keybindings": "ctrl+shift+k", "field_backspace": "ctrl+h"}
    )
    assert Keymap.from_mapping(keymap.bindings()).bindings() == keymap.bindings()
