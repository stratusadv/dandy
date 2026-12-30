from dataclasses import dataclass, field

from dandy_ide.domain.terminal.screen import TerminalScreen

MAX_TERMINAL_SEARCH_MATCHES = 2000


@dataclass(frozen=True)
class TerminalSearchMatch:
    absolute_line: int
    start_column: int
    end_column: int


@dataclass
class TerminalSearchState:
    open: bool = False
    query: str = ''
    case_sensitive: bool = False
    matches: list[TerminalSearchMatch] = field(default_factory=list)
    current_index: int = 0

    def reset(self) -> None:
        self.open = False
        self.query = ''
        self.matches.clear()
        self.current_index = 0

    @property
    def current_match(self) -> TerminalSearchMatch | None:
        if not self.matches:
            return None
        clamped = max(0, min(self.current_index, len(self.matches) - 1))
        return self.matches[clamped]

    def step(self, delta: int) -> TerminalSearchMatch | None:
        if not self.matches:
            self.current_index = 0
            return None
        self.current_index = (self.current_index + delta) % len(self.matches)
        return self.matches[self.current_index]


def find_terminal_matches(
    screen: TerminalScreen, query: str, *, case_sensitive: bool = False
) -> list[TerminalSearchMatch]:
    if not query:
        return []
    needle = query if case_sensitive else query.lower()
    needle_len = len(needle)
    matches: list[TerminalSearchMatch] = []
    total = screen.total_line_count
    for absolute_line in range(total):
        row = screen.row_at_absolute(absolute_line)
        if row is None:
            continue
        haystack = row.plain_text(trim_trailing_spaces=False)
        searchable = haystack if case_sensitive else haystack.lower()
        search_start = 0
        while True:
            found = searchable.find(needle, search_start)
            if found < 0:
                break
            matches.append(
                TerminalSearchMatch(
                    absolute_line=absolute_line, start_column=found, end_column=found + needle_len
                )
            )
            if len(matches) >= MAX_TERMINAL_SEARCH_MATCHES:
                return matches
            search_start = found + max(1, needle_len)
    return matches
