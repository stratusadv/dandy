import pygame

from dandy_ide.domain.keymap import KeyChord, canonical_key_name

# verified-live on pygame-ce 2.5.8: pygame.key.name() spells the numpad in brackets ("[1]", "[.]") and
# writes two-word names ("page up"), so names are folded to the canonical keymap spelling here.
NUMPAD_DIGIT_NAMES = {f'[{digit}]': f'kp_{digit}' for digit in range(10)}
NUMPAD_SYMBOL_NAMES = {
    '[-]': 'kp_minus',
    '[+]': 'kp_plus',
    '[*]': 'kp_multiply',
    '[/]': 'kp_divide',
    '[.]': 'kp_period',
}
# verified-live: the modifier keys report their own keydown ("left ctrl", "right shift", "alt gr"), and
# a lone modifier never completes a chord, so those events are dropped before they reach the keymap.
MODIFIER_ONLY_KEYS = frozenset(
    getattr(pygame, name)
    for name in (
        'K_LCTRL',
        'K_RCTRL',
        'K_LSHIFT',
        'K_RSHIFT',
        'K_LALT',
        'K_RALT',
        'K_LMETA',
        'K_RMETA',
        'K_MODE',
    )
)


def event_key_name(key: int) -> str:
    name = pygame.key.name(key).lower()
    if name == '+':
        return 'plus'
    if name in NUMPAD_DIGIT_NAMES:
        name = NUMPAD_DIGIT_NAMES[name]
    elif name in NUMPAD_SYMBOL_NAMES:
        name = NUMPAD_SYMBOL_NAMES[name]
    return canonical_key_name(name.replace(' ', ''))


def chord_of(event: pygame.event.Event) -> KeyChord | None:
    if event.key in MODIFIER_ONLY_KEYS or (event.mod & pygame.KMOD_META):
        return None
    key = event_key_name(event.key)
    if not key:
        return None
    return KeyChord(
        key=key,
        control=bool(event.mod & pygame.KMOD_CTRL),
        shift=bool(event.mod & pygame.KMOD_SHIFT),
        alt=bool(event.mod & pygame.KMOD_ALT),
    )
