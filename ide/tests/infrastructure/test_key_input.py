import pygame

from dandy_ide.infrastructure.key_input import chord_of


def keydown(key, mod=0):
    return pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod, unicode='', scancode=0)


def test_plain_key_becomes_a_bare_chord():
    assert chord_of(keydown(pygame.K_1)).key == '1'
    assert str(chord_of(keydown(pygame.K_a))) == 'a'
    assert str(chord_of(keydown(pygame.K_ESCAPE))) == 'escape'
    assert str(chord_of(keydown(pygame.K_RETURN))) == 'return'
    assert str(chord_of(keydown(pygame.K_LEFT))) == 'left'
    assert str(chord_of(keydown(pygame.K_SPACE))) == 'space'


def test_modifier_bits_become_chord_prefixes():
    assert str(chord_of(keydown(pygame.K_k, pygame.KMOD_CTRL))) == 'ctrl+k'
    assert str(chord_of(keydown(pygame.K_TAB, pygame.KMOD_SHIFT))) == 'shift+tab'
    assert str(chord_of(keydown(pygame.K_UP, pygame.KMOD_ALT))) == 'alt+up'
    assert str(chord_of(keydown(pygame.K_s, pygame.KMOD_CTRL | pygame.KMOD_ALT))) == 'alt+ctrl+s'


def test_caps_lock_typing_keeps_the_shift_modifier():
    assert str(chord_of(keydown(pygame.K_a, pygame.KMOD_SHIFT))) == 'shift+a'
    assert str(chord_of(keydown(pygame.K_1, pygame.KMOD_SHIFT))) == 'shift+1'


def test_numpad_and_two_word_names_are_folded():
    assert str(chord_of(keydown(pygame.K_KP_3))) == 'kp_3'
    assert str(chord_of(keydown(pygame.K_KP_PERIOD))) == 'kp_period'
    assert str(chord_of(keydown(pygame.K_KP_MINUS))) == 'kp_minus'
    assert str(chord_of(keydown(pygame.K_PAGEUP))) == 'pageup'
    assert str(chord_of(keydown(pygame.K_KP_ENTER))) == 'return'


def test_lone_modifiers_and_unknown_keys_produce_no_chord():
    assert chord_of(keydown(pygame.K_LCTRL)) is None
    assert chord_of(keydown(pygame.K_RSHIFT)) is None
    assert chord_of(keydown(pygame.K_MODE)) is None
    assert chord_of(keydown(0)) is None
