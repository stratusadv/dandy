from collections import defaultdict

from dandy_ide.domain.keymap import (
    CATEGORIES,
    COMMANDS,
    FIELD_SCOPE,
    GLOBAL_SCOPE,
    KeyChord,
    Keymap,
    format_hint_chord,
    hint_group,
    hint_item,
    hint_key,
    join_hints,
    parse_chord,
)


def test_chord_round_trip_is_canonical():
    assert str(parse_chord('ctrl+shift+left')) == 'ctrl+shift+left'
    assert str(parse_chord('k')) == 'k'
    assert parse_chord('ctrl+shift+left') == KeyChord(key='left', control=True, shift=True)


def test_chord_accepts_any_modifier_order_and_case():
    assert parse_chord('Left+CTRL+Shift') == parse_chord('ctrl+shift+left')
    assert parse_chord('a+alt') == KeyChord(key='a', alt=True)


def test_chord_aliases_fold_to_canonical():
    assert parse_chord('Esc') == KeyChord(key='escape')
    assert parse_chord('Enter') == KeyChord(key='return')
    assert parse_chord('control+k') == KeyChord(key='k', control=True)
    assert parse_chord('option+del') == KeyChord(key='delete', alt=True)
    assert parse_chord('pgup') == KeyChord(key='pageup')
    assert parse_chord('pgdn') == KeyChord(key='pagedown')
    assert parse_chord('kp1') == parse_chord('kp_1') == KeyChord(key='kp_1')
    assert parse_chord('num3') == KeyChord(key='kp_3')


def test_chord_rejects_malformed_spelling():
    assert parse_chord('') is None
    assert parse_chord('ctrl') is None
    assert parse_chord('a+b') is None
    assert parse_chord('shift+shift+a') is None
    assert parse_chord('hyper+a') is None
    assert parse_chord(None) is None
    assert parse_chord(5) is None


def test_default_keymap_covers_the_whole_registry_with_no_same_scope_collisions():
    keymap = Keymap()
    assert keymap.commands() == list(COMMANDS)
    assert keymap.categories() == list(CATEGORIES)
    assert keymap.chord_text('panel_explore') == '1'
    assert keymap.chords_text('panel_explore') == ('1', 'e')
    assert keymap.chord_text('panel_chat') == '2'
    assert keymap.chords_text('panel_chat') == ('2', 'c')
    assert keymap.chord_text('panel_build') == '3'
    assert keymap.chords_text('panel_build') == ('3', 'b')
    assert keymap.chord_text('navigate_back') == 'p'
    assert keymap.chord_text('command_palette') == 'ctrl+p'
    assert keymap.chord_text('command_palette_commands') == 'ctrl+shift+p'
    assert keymap.chord_text('keybindings') == 'ctrl+k'
    assert keymap.chord_text('promote_plan') == 'ctrl+up'
    assert keymap.chord_text('demote_plan') == 'ctrl+down'
    assert keymap.chord_text('archive_item') == 'ctrl+shift+a'
    assert keymap.chord_text('toggle_archived') == 'alt+h'
    assert keymap.chord_text('field_commit') == 'return'
    assert keymap.scope('field_cancel') == FIELD_SCOPE

    seen_by_scope: dict[str, dict[KeyChord, str]] = defaultdict(dict)
    for identifier, spec in COMMANDS.items():
        assert spec.category in CATEGORIES
        chords = keymap.chords_for(identifier)
        assert chords, f'{identifier} must have at least one default chord'
        for chord in chords:
            assert chord not in seen_by_scope[spec.scope], (
                f'Collision in {spec.scope}: {chord} shared by '
                f'{seen_by_scope[spec.scope][chord]} and {identifier}'
            )
            seen_by_scope[spec.scope][chord] = identifier


def test_override_wins_and_unknown_entries_are_ignored():
    keymap = Keymap.from_mapping(
        {'panel_build': 'ctrl+t', 'panel_nonsense': 'ctrl+x', 'bogus': '+'}
    )
    assert keymap.chord_text('panel_build') == 'ctrl+t'
    assert keymap.chord_text('panel_explore') == '1'
    assert keymap.bindings().keys() == set(COMMANDS)


def test_multi_key_mapping_loads_and_matches_all_chords():
    keymap = Keymap.from_mapping({'panel_build': ['alt+3', 'f3'], 'panel_explore': []})
    assert keymap.chords_text('panel_build') == ('alt+3', 'f3')
    assert keymap.chord_text('panel_build') == 'alt+3'
    assert keymap.display('panel_build') == 'alt+3, f3'
    assert keymap.primary_hint('panel_build') == 'Alt+3'
    assert keymap.command_for(parse_chord('alt+3'), GLOBAL_SCOPE) == 'panel_build'
    assert keymap.command_for(parse_chord('f3'), GLOBAL_SCOPE) == 'panel_build'
    assert keymap.chords_for('panel_explore') == ()
    assert keymap.display('panel_explore') == 'unbound'


def test_unparseable_chord_keeps_the_default_but_an_empty_one_unbinds():
    keymap = Keymap.from_mapping({'panel_build': 'ctrl+', 'panel_explore': ''})
    assert keymap.chord_text('panel_build') == '3'
    assert keymap.chord_text('panel_explore') == ''
    assert keymap.display('panel_explore') == 'unbound'
    assert keymap.command_for(KeyChord(key='3'), GLOBAL_SCOPE) == 'panel_build'


def test_command_for_only_answers_in_its_own_scope():
    keymap = Keymap()
    assert keymap.command_for(KeyChord(key='escape'), GLOBAL_SCOPE) == 'escape'
    assert keymap.command_for(KeyChord(key='escape'), FIELD_SCOPE) == 'field_cancel'
    assert keymap.command_for(KeyChord(key='1'), FIELD_SCOPE) is None
    assert keymap.command_for(KeyChord(key='return'), GLOBAL_SCOPE) is None
    assert keymap.command_for(None) is None


def test_rebind_steals_only_the_conflicting_chord_from_same_scope():
    keymap = Keymap()
    assert keymap.rebind('panel_explore', KeyChord(key='3')) is True
    assert keymap.chord_text('panel_explore') == '3'
    assert keymap.chords_text('panel_build') == ('b',)
    assert keymap.command_for(KeyChord(key='3'), GLOBAL_SCOPE) == 'panel_explore'
    assert keymap.command_for(KeyChord(key='b'), GLOBAL_SCOPE) == 'panel_build'

    assert keymap.rebind('panel_explore', KeyChord(key='b')) is True
    assert keymap.chord_text('panel_build') == ''


def test_partial_override_steals_colliding_chord_from_default_sibling():
    keymap = Keymap.from_mapping({'panel_explore': 'c'})
    assert keymap.chords_text('panel_explore') == ('c',)
    assert keymap.chords_text('panel_chat') == ('2',)
    assert keymap.command_for(KeyChord(key='c'), GLOBAL_SCOPE) == 'panel_explore'
    assert keymap.command_for(KeyChord(key='2'), GLOBAL_SCOPE) == 'panel_chat'


def test_add_remove_and_unbind_multiple_chords():
    keymap = Keymap()
    assert keymap.add_binding('command_palette', parse_chord('alt+p')) is True
    assert keymap.chords_text('command_palette') == ('ctrl+p', 'alt+p')
    assert keymap.primary_hint('command_palette') == 'Ctrl+P'
    assert keymap.command_for(parse_chord('ctrl+p'), GLOBAL_SCOPE) == 'command_palette'
    assert keymap.command_for(parse_chord('alt+p'), GLOBAL_SCOPE) == 'command_palette'

    assert keymap.remove_last_binding('command_palette') is True
    assert keymap.chords_text('command_palette') == ('ctrl+p',)
    assert keymap.unbind('command_palette') is True
    assert keymap.chords_for('command_palette') == ()
    assert keymap.primary_hint('command_palette') == ''


def test_rebind_across_scopes_keeps_both_commands():
    keymap = Keymap()
    assert keymap.rebind('panel_explore', KeyChord(key='escape')) is True
    assert keymap.chord_text('panel_explore') == 'escape'
    assert keymap.command_for(KeyChord(key='escape'), GLOBAL_SCOPE) == 'panel_explore'
    assert keymap.command_for(KeyChord(key='escape'), FIELD_SCOPE) == 'field_cancel'


def test_rebind_rejects_unknown_commands():
    keymap = Keymap()
    assert keymap.rebind('panel_nonsense', KeyChord(key='k')) is False
    assert keymap.command_for(KeyChord(key='k'), GLOBAL_SCOPE) is None


def test_bindings_round_trip_through_mapping():
    keymap = Keymap.from_mapping(
        {'quit': 'ctrl+q', 'keybindings': ['ctrl+shift+k', 'f1'], 'field_backspace': ''}
    )
    assert Keymap.from_mapping(keymap.bindings()).bindings() == keymap.bindings()


def test_hints_reflect_top_keymap_and_update_on_rebind():
    keymap = Keymap()
    assert format_hint_chord(parse_chord('ctrl+shift+f')) == 'Ctrl+Shift+F'
    assert format_hint_chord(parse_chord('alt+return')) == 'Alt+Enter'
    assert hint_key(keymap, 'panel_explore') == '1'
    assert hint_group(keymap, ('panel_explore', 'panel_chat', 'panel_build'), 'panels') == (
        '1/2/3 panels'
    )
    assert hint_group(keymap, ('promote_plan', 'demote_plan'), 'move') == 'Ctrl+↑↓ move'
    assert hint_group(keymap, ('editor_undo', 'editor_redo'), 'undo') == 'Ctrl+Z/Y undo'
    assert join_hints(
        hint_item(keymap, 'editor_save', 'save'), '', hint_item(keymap, 'escape', 'done')
    ) == ('Ctrl+S save · Esc done')

    keymap.rebind('panel_explore', parse_chord('e'))
    keymap.rebind('panel_chat', parse_chord('d'))
    keymap.rebind('panel_build', parse_chord('s'))
    assert hint_group(keymap, ('panel_explore', 'panel_chat', 'panel_build'), 'panels') == (
        'e/d/s panels'
    )
