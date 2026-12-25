from dandy_ide.domain.keymap import GLOBAL_SCOPE, KeyChord, Keymap
from dandy_ide.domain.repositories import KeymapRepository


class KeymapService:
    def __init__(self, keymap: Keymap, repository: KeymapRepository | None = None) -> None:
        self.keymap = keymap
        self._repository = repository
        self.capturing: str | None = None

    def command_for(self, chord: KeyChord | None, scope: str = GLOBAL_SCOPE) -> str | None:
        return self.keymap.command_for(chord, scope)

    def commands(self, scope: str | None = None) -> list[str]:
        return self.keymap.commands(scope)

    def title(self, command: str) -> str:
        return self.keymap.title(command)

    def scope(self, command: str) -> str:
        return self.keymap.scope(command)

    def chord_display(self, command: str) -> str:
        return self.keymap.display(command)

    def begin_capture(self, command: str) -> None:
        if not self.keymap.holds(command):
            return
        self.capturing = None if self.capturing == command else command

    def cancel_capture(self) -> None:
        self.capturing = None

    def apply_capture(self, chord: KeyChord | None) -> bool:
        command = self.capturing
        self.capturing = None
        if command is None or chord is None:
            return False
        if not self.keymap.rebind(command, chord):
            return False
        self._save()
        return True

    def reset(self) -> None:
        self.keymap = Keymap()
        self.capturing = None
        self._save()

    def _save(self) -> None:
        if self._repository is not None:
            self._repository.save(self.keymap.bindings())
