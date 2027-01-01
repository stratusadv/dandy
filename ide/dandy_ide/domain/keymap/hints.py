from collections.abc import Sequence

from dandy_ide.domain.keymap.bindings import Keymap
from dandy_ide.domain.keymap.chord import (
    CHORD_SEPARATOR,
    HINT_MODIFIER_LABELS,
    HINT_MODIFIER_ORDER,
    KeyChord,
    format_hint_chord,
    format_hint_key,
)

_ARROW_KEYS: frozenset[str] = frozenset({'up', 'down', 'left', 'right'})


def hint_key(keymap: Keymap, command: str) -> str:
    return keymap.primary_hint(command)


def hint_item(keymap: Keymap, command: str, label: str) -> str:
    key = hint_key(keymap, command)
    if not key:
        return ''
    return f'{key} {label}' if label else key


def _shared_modifier_prefix(chords: Sequence[KeyChord]) -> str | None:
    if len(chords) < 2:
        return None
    first = chords[0]
    if not (first.control or first.alt or first.shift):
        return None
    if any(
        chord.control != first.control or chord.alt != first.alt or chord.shift != first.shift
        for chord in chords[1:]
    ):
        return None
    flags = {'ctrl': first.control, 'alt': first.alt, 'shift': first.shift}
    return CHORD_SEPARATOR.join(
        HINT_MODIFIER_LABELS[name] for name in HINT_MODIFIER_ORDER if flags[name]
    )


def hint_keys(keymap: Keymap, commands: Sequence[str], *, separator: str = '/') -> str:
    chords = [chord for cmd in commands if (chord := keymap.chord_for(cmd)) is not None]
    if not chords:
        return ''
    if len(chords) == 1:
        return format_hint_chord(chords[0])
    all_arrows = all(chord.key in _ARROW_KEYS for chord in chords)
    shared_prefix = _shared_modifier_prefix(chords)
    if shared_prefix is not None:
        inner_sep = '' if all_arrows and len(chords) == 2 else separator
        key_parts = [format_hint_key(chord.key, has_modifiers=True) for chord in chords]
        return f'{shared_prefix}{CHORD_SEPARATOR}{inner_sep.join(key_parts)}'
    if (
        all_arrows
        and all(not (chord.control or chord.alt or chord.shift) for chord in chords)
        and len(chords) == 2
    ):
        return ''.join(format_hint_chord(chord) for chord in chords)
    return separator.join(format_hint_chord(chord) for chord in chords)


def hint_group(keymap: Keymap, commands: Sequence[str], label: str, *, separator: str = '/') -> str:
    keys = hint_keys(keymap, commands, separator=separator)
    if not keys:
        return ''
    return f'{keys} {label}' if label else keys


def join_hints(*parts: str, separator: str = ' · ') -> str:
    return separator.join(part for part in parts if part)
