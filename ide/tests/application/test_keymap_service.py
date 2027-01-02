from dandy_ide.application.keymap_service import CAPTURE_MODE_ADD, KeymapService
from dandy_ide.domain.keymap import FIELD_SCOPE, GLOBAL_SCOPE, Keymap, parse_chord


class FakeKeymapFile:
    def __init__(self, chords=None):
        self.chords = dict(chords or {})
        self.saves = []

    def load(self):
        return dict(self.chords)

    def save(self, chords):
        self.chords = dict(chords)
        self.saves.append(dict(chords))


def service(chords=None):
    file = FakeKeymapFile(chords)
    return KeymapService(Keymap.from_mapping(file.load()), file), file


def test_defaults_answer_without_a_file():
    keymap_service, file = service()
    assert keymap_service.command_for(parse_chord('3'), GLOBAL_SCOPE) == 'panel_build'
    assert keymap_service.command_for(parse_chord('b'), GLOBAL_SCOPE) == 'panel_build'
    assert keymap_service.command_for(parse_chord('ctrl+p'), GLOBAL_SCOPE) == 'command_palette'
    assert keymap_service.command_for(parse_chord('backspace'), FIELD_SCOPE) == 'field_backspace'
    assert file.saves == []


def test_rebind_persists_through_the_repository():
    keymap_service, file = service()
    keymap_service.begin_capture('panel_explore')
    assert keymap_service.capturing == 'panel_explore'
    assert keymap_service.apply_capture(parse_chord('ctrl+e')) is True
    assert keymap_service.capturing is None
    assert file.saves[-1]['panel_explore'] == 'ctrl+e'
    assert keymap_service.command_for(parse_chord('ctrl+e'), GLOBAL_SCOPE) == 'panel_explore'
    assert keymap_service.command_for(parse_chord('1'), GLOBAL_SCOPE) is None


def test_add_and_remove_alternate_binding_persists():
    keymap_service, file = service()
    keymap_service.begin_add_capture('command_palette')
    assert keymap_service.capturing == 'command_palette'
    assert keymap_service.capturing_mode == CAPTURE_MODE_ADD
    assert keymap_service.apply_capture(parse_chord('alt+p')) is True
    assert keymap_service.chord_display('command_palette') == 'ctrl+p, alt+p'
    assert keymap_service.primary_hint('command_palette') == 'Ctrl+P'
    assert file.saves[-1]['command_palette'] == ['ctrl+p', 'alt+p']

    assert keymap_service.remove_last_binding('command_palette') is True
    assert keymap_service.chord_display('command_palette') == 'ctrl+p'
    assert file.saves[-1]['command_palette'] == 'ctrl+p'


def test_capture_can_be_cancelled_or_toggled_off():
    keymap_service, file = service()
    keymap_service.begin_capture('panel_build')
    keymap_service.begin_capture('panel_build')
    assert keymap_service.capturing is None
    keymap_service.begin_capture('panel_build')
    keymap_service.cancel_capture()
    assert keymap_service.apply_capture(parse_chord('k')) is False
    assert keymap_service.command_for(parse_chord('k'), GLOBAL_SCOPE) is None
    assert file.saves == []


def test_capture_ignores_unknown_commands_and_empty_chords():
    keymap_service, file = service()
    keymap_service.begin_capture('panel_nonsense')
    assert keymap_service.capturing is None
    keymap_service.begin_capture('panel_build')
    assert keymap_service.apply_capture(None) is False
    assert keymap_service.chord_display('panel_build') == '3, b'
    assert keymap_service.primary_hint('panel_build') == '3'
    assert file.saves == []


def test_reset_restores_the_shipped_defaults():
    keymap_service, file = service({'panel_build': 'ctrl+t', 'keybindings': ''})
    keymap_service.reset()
    assert keymap_service.chord_display('panel_build') == '3, b'
    assert keymap_service.chord_display('keybindings') == 'ctrl+k'
    assert keymap_service.chord_display('field_cancel') == 'escape'
    assert keymap_service.scope('field_cancel') == FIELD_SCOPE
    assert file.chords == Keymap().bindings()


def test_an_unbound_command_can_be_rebound_again():
    keymap_service, file = service({'panel_explore': ''})
    assert keymap_service.chord_display('panel_explore') == 'unbound'
    keymap_service.begin_capture('panel_explore')
    assert keymap_service.apply_capture(parse_chord('2')) is True
    assert keymap_service.chord_display('panel_explore') == '2'
