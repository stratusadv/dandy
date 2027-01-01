from dataclasses import dataclass

CHORD_SEPARATOR = '+'
CHORD_LIST_SEPARATOR = ', '
CONTROL_MODIFIER = 'ctrl'
SHIFT_MODIFIER = 'shift'
ALT_MODIFIER = 'alt'
MODIFIER_ORDER = (ALT_MODIFIER, CONTROL_MODIFIER, SHIFT_MODIFIER)
HINT_MODIFIER_ORDER = (CONTROL_MODIFIER, ALT_MODIFIER, SHIFT_MODIFIER)
# verified-live: the event bridge reports only ctrl/shift/alt modifiers, so a meta, super or hyper
# prefix would name a chord that can never be produced and is rejected here instead.
MODIFIER_ALIASES = {
    CONTROL_MODIFIER: CONTROL_MODIFIER,
    'control': CONTROL_MODIFIER,
    SHIFT_MODIFIER: SHIFT_MODIFIER,
    ALT_MODIFIER: ALT_MODIFIER,
    'option': ALT_MODIFIER,
}
# registry block: every accepted spelling that is not the canonical one produced by the event bridge.
# Canonical spelling is the lowercase live key name with spaces removed, kp_<n> for the numpad.
KEY_ALIASES = {
    'esc': 'escape',
    'enter': 'return',
    'del': 'delete',
    'pgup': 'pageup',
    'pgdn': 'pagedown',
    'backquote': '`',
    'grave': '`',
    'kp_decimal': 'kp_period',
    'kp_dot': 'kp_period',
    **{f'kp{digit}': f'kp_{digit}' for digit in range(10)},
    **{f'num{digit}': f'kp_{digit}' for digit in range(10)},
}


@dataclass(frozen=True)
class KeyChord:
    key: str
    control: bool = False
    shift: bool = False
    alt: bool = False

    @property
    def modifiers(self) -> tuple[str, ...]:
        flags = {CONTROL_MODIFIER: self.control, SHIFT_MODIFIER: self.shift, ALT_MODIFIER: self.alt}
        return tuple(name for name in MODIFIER_ORDER if flags[name])

    def __str__(self) -> str:
        return CHORD_SEPARATOR.join([*self.modifiers, self.key])


def canonical_key_name(name: str) -> str:
    return KEY_ALIASES.get(name, name)


# registry block: display-only aliases that undo KEY_ALIASES folding for keys whose canonical live
# spelling reads opaque to users (the event bridge names the Enter key "return"). A spelling
# transform for surfaces that echo a chord back, never a binding or a lookup key.
DISPLAY_KEY_ALIASES = {'return': 'enter'}

# registry block: compact human-readable key labels for inline UI hints and command palette badges.
HINT_MODIFIER_LABELS = {CONTROL_MODIFIER: 'Ctrl', ALT_MODIFIER: 'Alt', SHIFT_MODIFIER: 'Shift'}
HINT_KEY_LABELS = {
    'escape': 'Esc',
    'return': 'Enter',
    'space': 'Space',
    'tab': 'Tab',
    'backspace': 'Backspace',
    'delete': 'Del',
    'insert': 'Ins',
    'up': '↑',
    'down': '↓',
    'left': '←',
    'right': '→',
    'pageup': 'PgUp',
    'pagedown': 'PgDn',
    'home': 'Home',
    'end': 'End',
    'plus': '+',
    'kp_plus': '+',
    'kp_minus': '-',
    'kp_multiply': '*',
    'kp_divide': '/',
    'kp_period': '.',
    **{f'kp_{digit}': str(digit) for digit in range(10)},
    **{f'f{number}': f'F{number}' for number in range(1, 13)},
}


def display_spelling(chord: str) -> str:
    if CHORD_LIST_SEPARATOR in chord:
        return CHORD_LIST_SEPARATOR.join(
            display_spelling(part.strip())
            for part in chord.split(CHORD_LIST_SEPARATOR)
            if part.strip()
        )
    tokens = [token for token in chord.split(CHORD_SEPARATOR) if token]
    if tokens:
        tokens[-1] = DISPLAY_KEY_ALIASES.get(tokens[-1], tokens[-1])
    return CHORD_SEPARATOR.join(tokens)


def format_hint_key(key: str, *, has_modifiers: bool = False) -> str:
    mapped = HINT_KEY_LABELS.get(key)
    if mapped is not None:
        return mapped
    if len(key) == 1 and key.isalpha():
        return key.upper() if has_modifiers else key
    return key


def format_hint_chord(chord: KeyChord | None) -> str:
    if chord is None:
        return ''
    flags = {CONTROL_MODIFIER: chord.control, ALT_MODIFIER: chord.alt, SHIFT_MODIFIER: chord.shift}
    modifiers = [HINT_MODIFIER_LABELS[name] for name in HINT_MODIFIER_ORDER if flags[name]]
    key_label = format_hint_key(chord.key, has_modifiers=bool(modifiers))
    return CHORD_SEPARATOR.join([*modifiers, key_label])


def parse_chord(value: object) -> KeyChord | None:
    if not isinstance(value, str):
        return None
    tokens = [part.strip().lower() for part in value.split(CHORD_SEPARATOR)]
    tokens = [token for token in tokens if token]
    modifiers: list[str] = []
    keys: list[str] = []
    for token in tokens:
        modifier = MODIFIER_ALIASES.get(token)
        if modifier is None:
            keys.append(token)
        else:
            modifiers.append(modifier)
    if len(keys) != 1 or len(set(modifiers)) != len(modifiers):
        return None
    return KeyChord(
        key=canonical_key_name(keys[0]),
        control=CONTROL_MODIFIER in modifiers,
        shift=SHIFT_MODIFIER in modifiers,
        alt=ALT_MODIFIER in modifiers,
    )
