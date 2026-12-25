from dataclasses import dataclass, field

from dandy_ide.domain.animation import SmoothScroll


@dataclass(frozen=True)
class InFileMatch:
    line_index: int
    start_col: int
    end_col: int


def find_in_lines(
    lines: tuple[str, ...], query: str, *, case_sensitive: bool = False, max_matches: int = 2000
) -> tuple[InFileMatch, ...]:
    if not query or not lines:
        return ()
    needle = query if case_sensitive else query.casefold()
    needle_len = len(query)
    found: list[InFileMatch] = []
    for line_index, raw_line in enumerate(lines):
        haystack = raw_line if case_sensitive else raw_line.casefold()
        start = 0
        while True:
            idx = haystack.find(needle, start)
            if idx < 0:
                break
            found.append(InFileMatch(line_index, idx, idx + needle_len))
            if len(found) >= max_matches:
                return tuple(found)
            start = idx + max(1, needle_len)
    return tuple(found)


@dataclass
class InFileSearchState:
    open: bool = False
    query: str = ''
    case_sensitive: bool = False
    matches: tuple[InFileMatch, ...] = ()
    current_index: int = 0

    @property
    def current_match(self) -> InFileMatch | None:
        if not self.matches:
            return None
        idx = max(0, min(self.current_index, len(self.matches) - 1))
        return self.matches[idx]

    @property
    def status_label(self) -> str:
        if not self.query:
            return ''
        if not self.matches:
            return '0/0'
        return f'{self.current_index + 1}/{len(self.matches)}'

    def recompute(self, lines: tuple[str, ...]) -> None:
        self.matches = find_in_lines(lines, self.query, case_sensitive=self.case_sensitive)
        if not self.matches:
            self.current_index = 0
        else:
            self.current_index = max(0, min(self.current_index, len(self.matches) - 1))

    def set_query(self, query: str, lines: tuple[str, ...]) -> InFileMatch | None:
        self.query = query
        self.current_index = 0
        self.recompute(lines)
        return self.current_match

    def toggle_case_sensitive(self, lines: tuple[str, ...]) -> InFileMatch | None:
        self.case_sensitive = not self.case_sensitive
        self.current_index = 0
        self.recompute(lines)
        return self.current_match

    def step(self, delta: int) -> InFileMatch | None:
        if not self.matches:
            return None
        self.current_index = (self.current_index + delta) % len(self.matches)
        return self.matches[self.current_index]

    def close(self) -> None:
        self.open = False

    def matches_by_line(self) -> dict[int, list[tuple[int, int, bool]]]:
        if not self.open or not self.matches:
            return {}
        by_line: dict[int, list[tuple[int, int, bool]]] = {}
        for idx, match in enumerate(self.matches):
            by_line.setdefault(match.line_index, []).append(
                (match.start_col, match.end_col, idx == self.current_index)
            )
        return by_line


@dataclass(frozen=True)
class RepoSearchMatch:
    path: str
    relative_path: str
    line_number: int
    column: int
    line_text: str
    match_length: int


@dataclass
class RepoSearchState:
    open: bool = False
    query: str = ''
    case_sensitive: bool = False
    matches: tuple[RepoSearchMatch, ...] = ()
    selected_index: int = 0
    _scroll: SmoothScroll = field(default_factory=SmoothScroll, repr=False, compare=False)
    files_searched: int = 0
    truncated: bool = False

    @property
    def scroll(self) -> int:
        return self._scroll.int_value

    @scroll.setter
    def scroll(self, value: float) -> None:
        self._scroll.snap(value)

    @property
    def is_animating(self) -> bool:
        return self._scroll.is_animating

    def scroll_by(self, delta: float, *, max_scroll: int, animated: bool = False) -> int:
        self._scroll.scroll_by(delta, max_scroll=float(max(0, max_scroll)), animated=animated)
        return self.scroll

    def tick(self, dt: float, animated: bool = True) -> None:
        self._scroll.tick(dt, animated=animated)

    @property
    def selected_match(self) -> RepoSearchMatch | None:
        if not self.matches:
            return None
        idx = max(0, min(self.selected_index, len(self.matches) - 1))
        return self.matches[idx]

    def set_results(
        self,
        query: str,
        matches: tuple[RepoSearchMatch, ...],
        *,
        files_searched: int = 0,
        truncated: bool = False,
    ) -> None:
        self.query = query
        self.matches = matches
        self.selected_index = 0
        self.scroll = 0
        self.files_searched = files_searched
        self.truncated = truncated

    def move(self, delta: int, *, visible_rows: int = 10) -> None:
        if not self.matches:
            self.selected_index = 0
            self.scroll = 0
            return
        self.selected_index = max(0, min(len(self.matches) - 1, self.selected_index + delta))
        capacity = max(1, visible_rows)
        if self.selected_index < self.scroll:
            self.scroll = self.selected_index
        elif self.selected_index >= self.scroll + capacity:
            self.scroll = self.selected_index - capacity + 1

    def select_index(self, index: int) -> RepoSearchMatch | None:
        if not self.matches:
            return None
        self.selected_index = max(0, min(len(self.matches) - 1, index))
        return self.matches[self.selected_index]

    def close(self) -> None:
        self.open = False


@dataclass
class GoToLineState:
    open: bool = False
    query: str = ''

    def close(self) -> None:
        self.open = False
        self.query = ''


@dataclass(frozen=True)
class RepoSearchResult:
    matches: tuple[RepoSearchMatch, ...] = field(default_factory=tuple)
    files_searched: int = 0
    truncated: bool = False
