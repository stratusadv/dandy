from dandy_ide.domain.keymap import GLOBAL_SCOPE, KeyChord, Keymap
from dandy_ide.domain.repositories import KeymapRepository

CAPTURE_MODE_REPLACE = 'replace'
CAPTURE_MODE_ADD = 'add'


class KeymapService:
    def __init__(self, keymap: Keymap, repository: KeymapRepository | None = None) -> None:
        self.keymap = keymap
        self._repository = repository
        self.capturing: str | None = None
        self.capturing_mode: str = CAPTURE_MODE_REPLACE
        self.revision: int = 0

    def command_for(self, chord: KeyChord | None, scope: str = GLOBAL_SCOPE) -> str | None:
        return self.keymap.command_for(chord, scope)

    def matches(self, command: str, chord: KeyChord | None) -> bool:
        return self.keymap.matches(command, chord)

    def categories(self) -> list[str]:
        return self.keymap.categories()

    def category_title(self, category: str) -> str:
        return self.keymap.category_title(category)

    def commands(self, scope: str | None = None, *, category: str | None = None) -> list[str]:
        return self.keymap.commands(scope, category=category)

    def title(self, command: str) -> str:
        return self.keymap.title(command)

    def scope(self, command: str) -> str:
        return self.keymap.scope(command)

    def category(self, command: str) -> str:
        return self.keymap.category(command)

    def chords_for(self, command: str) -> tuple[KeyChord, ...]:
        return self.keymap.chords_for(command)

    def chord_display(self, command: str) -> str:
        return self.keymap.display(command)

    def primary_hint(self, command: str) -> str:
        return self.keymap.primary_hint(command)

    def begin_capture(self, command: str, *, mode: str = CAPTURE_MODE_REPLACE) -> None:
        if not self.keymap.holds(command):
            return
        if self.capturing == command and self.capturing_mode == mode:
            self.capturing = None
            self.capturing_mode = CAPTURE_MODE_REPLACE
            return
        self.capturing = command
        self.capturing_mode = mode

    def begin_add_capture(self, command: str) -> None:
        self.begin_capture(command, mode=CAPTURE_MODE_ADD)

    def cancel_capture(self) -> None:
        self.capturing = None
        self.capturing_mode = CAPTURE_MODE_REPLACE

    def apply_capture(self, chord: KeyChord | None) -> bool:
        command = self.capturing
        mode = self.capturing_mode
        self.capturing = None
        self.capturing_mode = CAPTURE_MODE_REPLACE
        if command is None or chord is None:
            return False
        ok = (
            self.keymap.add_binding(command, chord)
            if mode == CAPTURE_MODE_ADD
            else self.keymap.rebind(command, chord)
        )
        if not ok:
            return False
        self._save()
        return True

    def remove_last_binding(self, command: str) -> bool:
        if not self.keymap.remove_last_binding(command):
            return False
        self.cancel_capture()
        self._save()
        return True

    def unbind(self, command: str) -> bool:
        if not self.keymap.unbind(command):
            return False
        self.cancel_capture()
        self._save()
        return True

    def reset(self) -> None:
        self.keymap = Keymap()
        self.cancel_capture()
        self._save()

    def _save(self) -> None:
        self.revision += 1
        if self._repository is not None:
            self._repository.save(self.keymap.bindings())
