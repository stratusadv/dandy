from dataclasses import dataclass
from enum import StrEnum

from dandy_ide.domain.animation import PulseState, SmoothScroll, smooth_approach


class PaletteCategory(StrEnum):
    FILE = 'file'
    CHAT = 'chat'
    SPEC = 'spec'
    PLAN = 'plan'
    TASK = 'task'
    DEVIATION = 'deviation'
    SETTING = 'setting'
    COMMAND = 'command'

    @property
    def badge(self) -> str:
        return CATEGORY_BADGES[self]


CATEGORY_BADGES: dict[PaletteCategory, str] = {
    PaletteCategory.FILE: 'FILE',
    PaletteCategory.CHAT: 'CHAT',
    PaletteCategory.SPEC: 'SPEC',
    PaletteCategory.PLAN: 'PLAN',
    PaletteCategory.TASK: 'TASK',
    PaletteCategory.DEVIATION: 'DEV',
    PaletteCategory.SETTING: 'SET',
    PaletteCategory.COMMAND: 'CMD',
}

CATEGORY_LABELS: dict[PaletteCategory, str] = {
    PaletteCategory.FILE: 'File',
    PaletteCategory.CHAT: 'Chat',
    PaletteCategory.SPEC: 'Spec',
    PaletteCategory.PLAN: 'Plan',
    PaletteCategory.TASK: 'Task',
    PaletteCategory.DEVIATION: 'Deviation',
    PaletteCategory.SETTING: 'Setting',
    PaletteCategory.COMMAND: 'Command',
}

PALETTE_FILTER_ORDER: tuple[PaletteCategory | None, ...] = (
    None,
    PaletteCategory.FILE,
    PaletteCategory.CHAT,
    PaletteCategory.SPEC,
    PaletteCategory.PLAN,
    PaletteCategory.TASK,
    PaletteCategory.DEVIATION,
    PaletteCategory.COMMAND,
    PaletteCategory.SETTING,
)


@dataclass(frozen=True)
class PaletteItem:
    id: str
    category: PaletteCategory
    title: str
    subtitle: str = ''
    target_id: str = ''
    shortcut: str = ''


def match_positions(query: str, text: str) -> tuple[int, ...]:
    needle = query.strip().lower()
    if not needle or not text:
        return ()
    haystack = text.lower()
    match_index = haystack.find(needle)
    if match_index != -1:
        return tuple(range(match_index, match_index + len(needle)))
    tokens = needle.split()
    if len(tokens) > 1:
        hits: set[int] = set()
        for token in tokens:
            token_index = haystack.find(token)
            if token_index != -1:
                hits.update(range(token_index, token_index + len(token)))
        if hits:
            return tuple(sorted(hits))
    positions: list[int] = []
    search_position = 0
    for character in needle:
        found = haystack.find(character, search_position)
        if found == -1:
            return ()
        positions.append(found)
        search_position = found + 1
    return tuple(positions)


def _score_precomputed(
    needle: str, tokens: tuple[str, ...], title_lower: str, combined_lower: str
) -> int | None:
    if not needle:
        return 100
    if title_lower == needle:
        return 1000
    if title_lower.startswith(needle):
        return 800 - len(title_lower)
    title_idx = title_lower.find(needle)
    if title_idx != -1:
        return 600 - title_idx
    combined_idx = combined_lower.find(needle)
    if combined_idx != -1:
        return 400 - combined_idx

    if len(tokens) > 1 and all(token in combined_lower for token in tokens):
        return 500 - len(title_lower)

    search_position = 0
    for character in needle:
        found = title_lower.find(character, search_position)
        if found == -1:
            return None
        search_position = found + 1
    return 200 - (search_position - len(needle))


def match_score(query: str, item: PaletteItem) -> int | None:
    needle = query.strip().lower()
    if not needle:
        return 100
    title_lower = item.title.lower()
    combined_lower = f'{item.category.value} {title_lower} {item.subtitle.lower()}'
    tokens = tuple(needle.split()) if ' ' in needle else (needle,)
    return _score_precomputed(needle, tokens, title_lower, combined_lower)


class CommandPalette:
    def __init__(self) -> None:
        self.open: bool = False
        self.query: str = ''
        self.cursor: int = 0
        self.category_filter: PaletteCategory | None = None
        self.items: list[PaletteItem] = []
        self.selected_index: int = 0
        self._scroll = SmoothScroll()
        self.highlight_index: float = 0.0
        self.open_progress: float = 0.0
        self.impact = PulseState(duration=0.32)
        self._items_version: int = 0
        self._search_index_version: int = -1
        self._search_index: list[tuple[PaletteCategory, str, str, int, PaletteItem]] = []
        self._filtered_cache_key: tuple[int, str, PaletteCategory | None, int] | None = None
        self._filtered_cache: list[PaletteItem] = []

    @property
    def scroll_offset(self) -> int:
        return self._scroll.int_value

    @scroll_offset.setter
    def scroll_offset(self, value: float) -> None:
        self._scroll.snap(value)

    @property
    def is_animating(self) -> bool:
        if self.impact.active or self._scroll.is_animating:
            return True
        target_open = 1.0 if self.open else 0.0
        if abs(target_open - self.open_progress) >= 1e-4:
            return True
        return self.open and abs(float(self.selected_index) - self.highlight_index) >= 1e-4

    def show(self, items: list[PaletteItem], *, category: PaletteCategory | None = None) -> None:
        self.open = True
        self.query = ''
        self.cursor = 0
        self.category_filter = category
        self.items = list(items)
        self._items_version += 1
        self.selected_index = 0
        self.scroll_offset = 0
        self.highlight_index = 0.0
        self.open_progress = 0.0

    def close(self) -> None:
        self.open = False
        self.query = ''
        self.cursor = 0
        self.category_filter = None
        self.scroll_offset = 0

    def set_items(self, items: list[PaletteItem]) -> None:
        self.items = list(items)
        self._items_version += 1
        self._clamp_selection()

    def set_category_filter(self, category: PaletteCategory | None) -> None:
        if self.category_filter == category:
            return
        self.category_filter = category
        self.selected_index = 0
        self.scroll_offset = 0
        self.highlight_index = 0.0
        self._clamp_selection()

    def cycle_category(self, delta: int = 1) -> PaletteCategory | None:
        try:
            current_index = PALETTE_FILTER_ORDER.index(self.category_filter)
        except ValueError:
            current_index = 0
        next_category = PALETTE_FILTER_ORDER[(current_index + delta) % len(PALETTE_FILTER_ORDER)]
        self.set_category_filter(next_category)
        return next_category

    def set_query(self, query: str, cursor: int | None = None) -> None:
        self.query = query
        self.cursor = len(query) if cursor is None else max(0, min(cursor, len(query)))
        self.selected_index = 0
        self.scroll_offset = 0
        self._clamp_selection()

    def set_cursor(self, cursor: int) -> None:
        self.cursor = max(0, min(cursor, len(self.query)))

    def _ensure_search_index(self) -> list[tuple[PaletteCategory, str, str, int, PaletteItem]]:
        if self._search_index_version == self._items_version and len(self._search_index) == len(
            self.items
        ):
            return self._search_index
        index: list[tuple[PaletteCategory, str, str, int, PaletteItem]] = []
        for item_index, item in enumerate(self.items):
            title_lower = item.title.lower()
            combined_lower = f'{item.category.value} {title_lower} {item.subtitle.lower()}'
            index.append((item.category, title_lower, combined_lower, -item_index, item))
        self._search_index = index
        self._search_index_version = self._items_version
        return index

    def filtered(self) -> list[PaletteItem]:
        cache_key = (self._items_version, self.query, self.category_filter, len(self.items))
        if self._filtered_cache_key == cache_key:
            return self._filtered_cache
        needle = self.query.strip().lower()
        category_filter = self.category_filter
        if not needle:
            if category_filter is None:
                result = list(self.items)
            else:
                result = [item for item in self.items if item.category == category_filter]
            self._filtered_cache_key = cache_key
            self._filtered_cache = result
            return result

        tokens = tuple(needle.split()) if ' ' in needle else (needle,)
        search_index = self._ensure_search_index()
        scored: list[tuple[int, int, PaletteItem]] = []
        for item_category, title_lower, combined_lower, neg_index, item in search_index:
            if category_filter is not None and item_category != category_filter:
                continue
            score = _score_precomputed(needle, tokens, title_lower, combined_lower)
            if score is not None:
                scored.append((score, neg_index, item))
        scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
        result = [item for _, _, item in scored]
        self._filtered_cache_key = cache_key
        self._filtered_cache = result
        return result

    def selected_item(self) -> PaletteItem | None:
        results = self.filtered()
        if not results:
            return None
        index = max(0, min(self.selected_index, len(results) - 1))
        return results[index]

    def ensure_visible(self, visible_rows: int = 10) -> None:
        total = len(self.filtered())
        cap = max(1, visible_rows)
        max_scroll = max(0, total - cap)
        self.scroll_offset = max(0, min(self.scroll_offset, max_scroll))
        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        elif self.selected_index >= self.scroll_offset + cap:
            self.scroll_offset = self.selected_index - cap + 1
        self.scroll_offset = max(0, min(self.scroll_offset, max_scroll))

    def scroll_by(self, delta: float, visible_rows: int = 10, *, animated: bool = False) -> int:
        total = len(self.filtered())
        cap = max(1, visible_rows)
        max_scroll = max(0, total - cap)
        self._scroll.scroll_by(delta, max_scroll=float(max_scroll), animated=animated)
        return self.scroll_offset

    def move(self, delta: int, visible_rows: int = 10) -> bool:
        results = self.filtered()
        if not results:
            return False
        previous = self.selected_index
        self.selected_index = (self.selected_index + delta) % len(results)
        self.ensure_visible(visible_rows)
        return self.selected_index != previous

    def select_index(self, index: int) -> PaletteItem | None:
        results = self.filtered()
        if 0 <= index < len(results):
            self.selected_index = index
            return results[index]
        return None

    def trigger_impact(self, label: str = '') -> None:
        self.impact.trigger(label)

    def tick(self, dt: float, animated: bool = True) -> None:
        self.impact.tick(dt)
        self._scroll.tick(dt, animated=animated)
        if not animated:
            self.highlight_index = float(self.selected_index)
            self.open_progress = 1.0 if self.open else 0.0
            return
        self.highlight_index = smooth_approach(
            self.highlight_index, float(self.selected_index), dt, speed=26.0
        )
        target_open = 1.0 if self.open else 0.0
        self.open_progress = smooth_approach(self.open_progress, target_open, dt, speed=22.0)

    def _clamp_selection(self) -> None:
        count = len(self.filtered())
        if count == 0:
            self.selected_index = 0
            self.scroll_offset = 0
        else:
            self.selected_index = max(0, min(self.selected_index, count - 1))
            self.scroll_offset = max(0, min(self.scroll_offset, count - 1))
