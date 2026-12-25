from dandy_ide.domain.settings_schema import PATH_SEPARATOR, LevelIndex, MenuPath, path_of


class Menu:
    def __init__(self, levels: LevelIndex) -> None:
        self._levels = levels
        self._open_path: list[str] = []

    @property
    def path(self) -> MenuPath:
        return tuple(self._open_path)

    def levels(self) -> list[MenuPath]:
        return [tuple(self._open_path[:index]) for index in range(len(self._open_path) + 1)]

    def entries_at(self, prefix: MenuPath) -> list[str]:
        return [path_of((*prefix, name)) for name in self._levels.get(prefix, [])]

    def at_root(self) -> bool:
        return not self._open_path

    def open_group(self, path: str) -> None:
        parts = tuple(path.split(PATH_SEPARATOR))
        self._open_path = [] if self._open_path == list(parts) else list(parts)

    def select_group(self, path: str) -> None:
        parts = [part for part in path.split(PATH_SEPARATOR) if part]
        self._open_path = parts

    def leave(self) -> None:
        if self._open_path:
            self._open_path.pop()

    def go_root(self) -> None:
        self._open_path = []

    def is_open(self, path: str) -> bool:
        return path_of(tuple(self._open_path)) == path
