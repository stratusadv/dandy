from dataclasses import dataclass

from dandy_ide.domain.animation import PulseState, SmoothScroll, smooth_approach
from dandy_ide.domain.palette.categories import (
    CATEGORY_BADGES,
    CATEGORY_LABELS,
    PALETTE_FILTER_ORDER,
    PaletteCategory,
)
from dandy_ide.domain.palette.matching import (
    PaletteMatch,
    ParsedPaletteQuery,
    match_positions,
    parse_palette_query,
    score_palette_item,
    score_palette_item_score,
    text_char_mask,
)

__all__ = [
    'CATEGORY_BADGES',
    'CATEGORY_LABELS',
    'PALETTE_FILTER_ORDER',
    'CommandPalette',
    'PaletteCategory',
    'PaletteItem',
    'PaletteMatch',
    'ParsedPaletteQuery',
    'match_positions',
    'match_score',
    'parse_palette_query',
]


@dataclass(frozen=True)
class PaletteItem:
    id: str
    category: PaletteCategory
    title: str
    subtitle: str = ''
    target_id: str = ''
    shortcut: str = ''
    priority: int = 0


def match_score(query: str, item: PaletteItem) -> int | None:
    parsed = parse_palette_query(query)
    if parsed.category_override is not None and item.category != parsed.category_override:
        return None
    matched = score_palette_item(
        parsed,
        title=item.title,
        title_lower=item.title.lower(),
        subtitle=item.subtitle,
        subtitle_lower=item.subtitle.lower(),
        category_value=item.category.value,
        base_priority=item.priority,
    )
    return matched.score if matched is not None else None


class CommandPalette:
    def __init__(self) -> None:
        self.open: bool = False
        self.query: str = ''
        self.cursor: int = 0
        self.selection_anchor: int | None = None
        self.category_filter: PaletteCategory | None = None
        self.items: list[PaletteItem] = []
        self.selected_index: int = 0
        self._scroll = SmoothScroll()
        self.highlight_index: float = 0.0
        self.open_progress: float = 0.0
        self.impact = PulseState(duration=0.32)
        self._items_version: int = 0
        self._search_index_version: int = -1
        self._search_index: list[
            tuple[PaletteCategory, str, str, str, int, int, int, int, PaletteItem]
        ] = []
        self._parsed_query_source: str | None = None
        self._parsed_query_cache: ParsedPaletteQuery = ParsedPaletteQuery(
            raw='', text='', tokens=()
        )
        self._filtered_cache_key: tuple[int, str, PaletteCategory | None, int] | None = None
        self._filtered_cache: list[PaletteItem] = []
        self._positions_cache_query: str = ''
        self._positions_cache: dict[str, tuple[tuple[int, ...], tuple[int, ...]]] = {}

    @property
    def parsed_query(self) -> ParsedPaletteQuery:
        if self._parsed_query_source != self.query:
            self._parsed_query_cache = parse_palette_query(self.query)
            self._parsed_query_source = self.query
        return self._parsed_query_cache

    @property
    def effective_category_filter(self) -> PaletteCategory | None:
        override = self.parsed_query.category_override
        return override if override is not None else self.category_filter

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
        self.selection_anchor = None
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
        self.selection_anchor = None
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

    @property
    def selection_range(self) -> tuple[int, int] | None:
        if self.selection_anchor is None:
            return None
        start = max(0, min(self.selection_anchor, len(self.query)))
        end = max(0, min(self.cursor, len(self.query)))
        if start == end:
            return None
        return (min(start, end), max(start, end))

    def set_query(self, query: str, cursor: int | None = None) -> None:
        self.query = query
        self.cursor = len(query) if cursor is None else max(0, min(cursor, len(query)))
        self.selection_anchor = None
        self.selected_index = 0
        self.scroll_offset = 0
        self._clamp_selection()

    def set_cursor(self, cursor: int, *, extend_selection: bool = False) -> None:
        clamped = max(0, min(cursor, len(self.query)))
        if extend_selection:
            if self.selection_anchor is None:
                self.selection_anchor = self.cursor
        else:
            self.selection_anchor = None
        self.cursor = clamped

    def set_selection(self, anchor: int | None, cursor: int) -> None:
        self.cursor = max(0, min(cursor, len(self.query)))
        self.selection_anchor = None if anchor is None else max(0, min(anchor, len(self.query)))

    def _ensure_search_index(
        self,
    ) -> list[tuple[PaletteCategory, str, str, str, int, int, int, int, PaletteItem]]:
        if self._search_index_version == self._items_version and len(self._search_index) == len(
            self.items
        ):
            return self._search_index
        index: list[tuple[PaletteCategory, str, str, str, int, int, int, int, PaletteItem]] = []
        category_masks: dict[str, int] = {}
        for item_index, item in enumerate(self.items):
            category_value = item.category.value
            cat_mask = category_masks.get(category_value)
            if cat_mask is None:
                cat_mask = text_char_mask(category_value)
                category_masks[category_value] = cat_mask
            title_lower = item.title.lower()
            subtitle_lower = item.subtitle.lower()
            index.append(
                (
                    item.category,
                    category_value,
                    title_lower,
                    subtitle_lower,
                    text_char_mask(title_lower),
                    text_char_mask(subtitle_lower),
                    cat_mask,
                    -item_index,
                    item,
                )
            )
        self._search_index = index
        self._search_index_version = self._items_version
        return index

    def filtered(self) -> list[PaletteItem]:
        cache_key = (self._items_version, self.query, self.category_filter, len(self.items))
        if self._filtered_cache_key == cache_key:
            return self._filtered_cache

        parsed = self.parsed_query
        active_filter = (
            parsed.category_override
            if parsed.category_override is not None
            else self.category_filter
        )

        if not parsed.tokens:
            # measured: skip building lowercase/bitmask search index on empty query so opening
            # Command Palette on 15k+ file repos stays under ~3ms instead of ~50ms.
            if active_filter is None:
                source_items = self.items
            else:
                source_items = [item for item in self.items if item.category == active_filter]
            if any(item.priority != 0 for item in source_items):
                candidates = [
                    (item.priority, -index, item) for index, item in enumerate(source_items)
                ]
                candidates.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
                result = [item for _, _, item in candidates]
            else:
                result = list(source_items)
            self._filtered_cache_key = cache_key
            self._filtered_cache = result
            self._positions_cache_query = self.query
            self._positions_cache = {}
            return result

        search_index = self._ensure_search_index()

        # measured: score-only ranking + ASCII bitmask rejection cuts 18k-item keystroke filtering
        # from ~180ms to <15ms; highlight positions are computed lazily only for visible rows.
        token_masks = tuple(text_char_mask(token) for token in parsed.tokens)
        combined_mask = 0
        for mask in token_masks:
            combined_mask |= mask

        scored: list[tuple[int, int, PaletteItem]] = []
        for (
            item_category,
            category_value,
            title_lower,
            subtitle_lower,
            title_mask,
            subtitle_mask,
            category_mask,
            neg_index,
            item,
        ) in search_index:
            if active_filter is not None and item_category != active_filter:
                continue
            if ((title_mask | subtitle_mask | category_mask) & combined_mask) != combined_mask:
                continue
            score = score_palette_item_score(
                parsed,
                title=item.title,
                title_lower=title_lower,
                subtitle=item.subtitle,
                subtitle_lower=subtitle_lower,
                category_value=category_value,
                title_mask=title_mask,
                subtitle_mask=subtitle_mask,
                category_mask=category_mask,
                token_masks=token_masks,
                base_priority=item.priority,
            )
            if score is not None:
                scored.append((score, neg_index, item))
        scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
        result = [item for _, _, item in scored]
        self._filtered_cache_key = cache_key
        self._filtered_cache = result
        self._positions_cache_query = self.query
        self._positions_cache = {}
        return result

    def match_positions_for(self, item: PaletteItem) -> tuple[tuple[int, ...], tuple[int, ...]]:
        if self._positions_cache_query != self.query:
            self._positions_cache_query = self.query
            self._positions_cache = {}
        cached = self._positions_cache.get(item.id)
        if cached is not None:
            return cached
        parsed = self.parsed_query
        if not parsed.tokens:
            return ((), ())
        matched = score_palette_item(
            parsed,
            title=item.title,
            title_lower=item.title.lower(),
            subtitle=item.subtitle,
            subtitle_lower=item.subtitle.lower(),
            category_value=item.category.value,
            base_priority=item.priority,
        )
        positions = (
            (matched.title_positions, matched.subtitle_positions)
            if matched is not None
            else (match_positions(parsed.text, item.title), ())
        )
        self._positions_cache[item.id] = positions
        return positions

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
