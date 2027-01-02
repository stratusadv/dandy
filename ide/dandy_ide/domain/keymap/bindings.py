from collections.abc import Mapping, Sequence

from dandy_ide.domain.keymap.chord import (
    CHORD_LIST_SEPARATOR,
    KeyChord,
    format_hint_chord,
    parse_chord,
)
from dandy_ide.domain.keymap.commands import CATEGORIES, COMMANDS, GLOBAL_SCOPE

UNBOUND_CHORD = ''
UNBOUND_LABEL = 'unbound'

SerializedChordValue = str | list[str]
SerializedKeymap = dict[str, SerializedChordValue]


def _normalize_chord_sequence(value: KeyChord | Sequence[KeyChord] | None) -> tuple[KeyChord, ...]:
    if value is None:
        return ()
    if isinstance(value, KeyChord):
        return (value,)
    unique: list[KeyChord] = []
    for chord in value:
        if chord not in unique:
            unique.append(chord)
    return tuple(unique)


def _parse_default_chords(chords: Sequence[str]) -> tuple[KeyChord, ...]:
    parsed: list[KeyChord] = []
    for raw in chords:
        chord = parse_chord(raw)
        if chord is not None and chord not in parsed:
            parsed.append(chord)
    return tuple(parsed)


class Keymap:
    def __init__(
        self, chords: Mapping[str, KeyChord | Sequence[KeyChord] | None] | None = None
    ) -> None:
        supplied = chords if chords is not None else {}
        self._chords: dict[str, tuple[KeyChord, ...]] = {}
        for identifier, spec in COMMANDS.items():
            if identifier in supplied:
                self._chords[identifier] = _normalize_chord_sequence(supplied[identifier])
            else:
                self._chords[identifier] = _parse_default_chords(spec.default_chords)
        if supplied:
            self._resolve_default_collisions(set(supplied))

    def _resolve_default_collisions(self, explicit_commands: set[str]) -> None:
        for identifier in explicit_commands:
            if identifier not in COMMANDS:
                continue
            scope = COMMANDS[identifier].scope
            claimed = self._chords.get(identifier, ())
            if not claimed:
                continue
            for other in self.commands(scope):
                if other == identifier or other in explicit_commands:
                    continue
                filtered = tuple(
                    existing_chord
                    for existing_chord in self._chords[other]
                    if existing_chord not in claimed
                )
                if len(filtered) != len(self._chords[other]):
                    self._chords[other] = filtered

    @classmethod
    def from_mapping(cls, chords: object) -> 'Keymap':
        supplied: dict[str, tuple[KeyChord, ...]] = {}
        if not isinstance(chords, dict):
            return cls(supplied)
        for raw_key, value in chords.items():
            key = str(raw_key)
            if key not in COMMANDS:
                continue
            # verified-live: a hand-edited keymap.json can hold "" / [] / null (a deliberate unbind)
            # or a typo like "crtl+k"; deliberate unbinds clear the command, while unparsable values
            # leave it on the shipped defaults rather than silently muting it.
            if value is None or value == UNBOUND_CHORD:
                supplied[key] = ()
                continue
            if isinstance(value, (list, tuple)):
                if len(value) == 0:
                    supplied[key] = ()
                    continue
                parsed_list: list[KeyChord] = []
                for item in value:
                    parsed_item = parse_chord(item)
                    if parsed_item is not None and parsed_item not in parsed_list:
                        parsed_list.append(parsed_item)
                if parsed_list:
                    supplied[key] = tuple(parsed_list)
                continue
            parsed = parse_chord(value)
            if parsed is not None:
                supplied[key] = (parsed,)
        return cls(supplied)

    def categories(self) -> list[str]:
        return list(CATEGORIES)

    def category_title(self, category: str) -> str:
        return CATEGORIES[category].title

    def commands(self, scope: str | None = None, *, category: str | None = None) -> list[str]:
        return [
            identifier
            for identifier, spec in COMMANDS.items()
            if (scope is None or spec.scope == scope)
            and (category is None or spec.category == category)
        ]

    def title(self, command: str) -> str:
        return COMMANDS[command].title

    def scope(self, command: str) -> str:
        return COMMANDS[command].scope

    def category(self, command: str) -> str:
        return COMMANDS[command].category

    def holds(self, command: str) -> bool:
        return command in COMMANDS

    def chords_for(self, command: str) -> tuple[KeyChord, ...]:
        return self._chords[command]

    def chord_for(self, command: str) -> KeyChord | None:
        chords = self._chords[command]
        return chords[0] if chords else None

    def chord_text(self, command: str) -> str:
        chord = self.chord_for(command)
        return UNBOUND_CHORD if chord is None else str(chord)

    def chords_text(self, command: str) -> tuple[str, ...]:
        return tuple(str(chord) for chord in self._chords[command])

    def primary_display(self, command: str) -> str:
        chord = self.chord_for(command)
        return UNBOUND_LABEL if chord is None else str(chord)

    def display(self, command: str) -> str:
        chords = self._chords[command]
        if not chords:
            return UNBOUND_LABEL
        return CHORD_LIST_SEPARATOR.join(str(chord) for chord in chords)

    def primary_hint(self, command: str) -> str:
        if command not in self._chords:
            return ''
        return format_hint_chord(self.chord_for(command))

    def matches(self, command: str, chord: KeyChord | None) -> bool:
        if chord is None or command not in self._chords:
            return False
        return chord in self._chords[command]

    def command_for(self, chord: KeyChord | None, scope: str = GLOBAL_SCOPE) -> str | None:
        if chord is None:
            return None
        for identifier in self.commands(scope):
            if chord in self._chords[identifier]:
                return identifier
        return None

    def _steal_from_scope(self, command: str, chord: KeyChord) -> None:
        scope = COMMANDS[command].scope
        for other in self.commands(scope):
            if other != command and chord in self._chords[other]:
                self._chords[other] = tuple(
                    existing for existing in self._chords[other] if existing != chord
                )

    def rebind(self, command: str, chord: KeyChord) -> bool:
        if command not in COMMANDS:
            return False
        self._steal_from_scope(command, chord)
        self._chords[command] = (chord,)
        return True

    def add_binding(self, command: str, chord: KeyChord) -> bool:
        if command not in COMMANDS:
            return False
        self._steal_from_scope(command, chord)
        existing = self._chords[command]
        if chord not in existing:
            self._chords[command] = (*existing, chord)
        return True

    def remove_last_binding(self, command: str) -> bool:
        if command not in COMMANDS:
            return False
        existing = self._chords[command]
        if not existing:
            return False
        self._chords[command] = existing[:-1]
        return True

    def unbind(self, command: str) -> bool:
        if command not in COMMANDS:
            return False
        if not self._chords[command]:
            return False
        self._chords[command] = ()
        return True

    def bindings(self) -> SerializedKeymap:
        serialized: SerializedKeymap = {}
        for identifier in COMMANDS:
            chords = self._chords[identifier]
            if not chords:
                serialized[identifier] = UNBOUND_CHORD
            elif len(chords) == 1:
                serialized[identifier] = str(chords[0])
            else:
                serialized[identifier] = [str(chord) for chord in chords]
        return serialized
