from dandy_ide.domain.keymap.chord import KeyChord, parse_chord
from dandy_ide.domain.keymap.commands import COMMANDS, GLOBAL_SCOPE

UNBOUND_CHORD = ''
UNBOUND_LABEL = 'unbound'


class Keymap:
    def __init__(self, chords: dict[str, KeyChord | None] | None = None) -> None:
        supplied = chords if chords is not None else {}
        self._chords: dict[str, KeyChord | None] = {}
        for identifier, spec in COMMANDS.items():
            if identifier in supplied:
                self._chords[identifier] = supplied[identifier]
            else:
                self._chords[identifier] = parse_chord(spec.default_chord)

    @classmethod
    def from_mapping(cls, chords: object) -> 'Keymap':
        supplied: dict[str, KeyChord | None] = {}
        if not isinstance(chords, dict):
            return cls(supplied)
        for key, value in chords.items():
            if key not in COMMANDS:
                continue
            # verified-live: a hand-edited keymap.json can hold either "" (a deliberate unbind) or a
            # typo like "crtl+k"; the first must clear the command, the second must leave it on the
            # shipped default rather than mute it.
            if value is None or value == UNBOUND_CHORD:
                supplied[key] = None
                continue
            parsed = parse_chord(value)
            if parsed is not None:
                supplied[key] = parsed
        return cls(supplied)

    def commands(self, scope: str | None = None) -> list[str]:
        return [
            identifier
            for identifier, spec in COMMANDS.items()
            if scope is None or spec.scope == scope
        ]

    def title(self, command: str) -> str:
        return COMMANDS[command].title

    def scope(self, command: str) -> str:
        return COMMANDS[command].scope

    def holds(self, command: str) -> bool:
        return command in COMMANDS

    def chord_for(self, command: str) -> KeyChord | None:
        return self._chords[command]

    def chord_text(self, command: str) -> str:
        chord = self._chords[command]
        return UNBOUND_CHORD if chord is None else str(chord)

    def display(self, command: str) -> str:
        chord = self._chords[command]
        return UNBOUND_LABEL if chord is None else str(chord)

    def command_for(self, chord: KeyChord | None, scope: str = GLOBAL_SCOPE) -> str | None:
        if chord is None:
            return None
        for identifier in self.commands(scope):
            if self._chords[identifier] == chord:
                return identifier
        return None

    def rebind(self, command: str, chord: KeyChord) -> bool:
        if command not in COMMANDS:
            return False
        for other in self.commands(COMMANDS[command].scope):
            if other != command and self._chords[other] == chord:
                self._chords[other] = None
        self._chords[command] = chord
        return True

    def bindings(self) -> dict[str, str]:
        return {identifier: self.chord_text(identifier) for identifier in COMMANDS}
