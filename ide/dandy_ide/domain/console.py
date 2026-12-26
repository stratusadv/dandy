from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from dandy_ide.domain.agent import ActivityBeat
from dandy_ide.domain.animation import (
    SMOOTH_SCROLL_SPEED,
    PulseState,
    clamp,
    ease_out_cubic,
    smooth_approach,
)
from dandy_ide.domain.explorer.text_selection import (
    TextPosition,
    TextSelection,
    clamp_text_position,
    full_line_selection,
    word_selection,
)

CONSOLE_COLLAPSED_HEIGHT = 30
CONSOLE_DEFAULT_HEIGHT = 220
CONSOLE_MIN_HEIGHT = 120
CONSOLE_MAX_HEIGHT = 440
CONSOLE_TRANSITION_SECONDS = 0.20
CONSOLE_MAX_ENTRIES = 400
CONSOLE_SCROLL_SPEED = 16.0

CONSOLE_FILTERS: tuple[str, ...] = ('all', 'tools', 'narration', 'deviations', 'system')

CONSOLE_FILTER_LABELS: dict[str, str] = {
    'all': 'All',
    'tools': 'Tools',
    'narration': 'Narration',
    'deviations': 'Deviations',
    'system': 'System',
}


class ConsoleEntryKind(StrEnum):
    TOOL = 'tool'
    WRITE = 'write'
    SHELL = 'shell'
    NARRATION = 'narration'
    DEVIATION = 'deviation'
    BOT = 'bot'
    TASK = 'task'
    ERROR = 'error'
    SYSTEM = 'system'

    @property
    def badge(self) -> str:
        return _BADGE_BY_KIND[self]


_BADGE_BY_KIND: dict[ConsoleEntryKind, str] = {
    ConsoleEntryKind.TOOL: 'TOOL',
    ConsoleEntryKind.WRITE: 'WRITE',
    ConsoleEntryKind.SHELL: 'SHELL',
    ConsoleEntryKind.NARRATION: 'NOTE',
    ConsoleEntryKind.DEVIATION: 'DEV',
    ConsoleEntryKind.BOT: 'BOT',
    ConsoleEntryKind.TASK: 'TASK',
    ConsoleEntryKind.ERROR: 'ERR',
    ConsoleEntryKind.SYSTEM: 'SYS',
}

_KINDS_BY_FILTER: dict[str, frozenset[ConsoleEntryKind]] = {
    'all': frozenset(ConsoleEntryKind),
    'tools': frozenset({ConsoleEntryKind.TOOL, ConsoleEntryKind.WRITE, ConsoleEntryKind.SHELL}),
    'narration': frozenset({ConsoleEntryKind.NARRATION, ConsoleEntryKind.BOT}),
    'deviations': frozenset({ConsoleEntryKind.DEVIATION, ConsoleEntryKind.ERROR}),
    'system': frozenset(
        {
            ConsoleEntryKind.TASK,
            ConsoleEntryKind.SYSTEM,
            ConsoleEntryKind.BOT,
            ConsoleEntryKind.ERROR,
        }
    ),
}


@dataclass(frozen=True)
class ConsoleEntry:
    timestamp: str
    kind: ConsoleEntryKind
    source: str
    message: str
    plan_id: str | None = None
    task_id: str | None = None
    session_key: str | None = None
    is_dangerous: bool = False
    can_mutate_state: bool = False


def format_console_entry(entry: ConsoleEntry) -> str:
    parts = [f'[{entry.timestamp}]', f'[{entry.kind.badge}]']
    if entry.source:
        parts.append(f'{entry.source}:')
    if entry.message:
        parts.append(entry.message)
    return ' '.join(parts)


def current_timestamp() -> str:
    return datetime.now().astimezone().strftime('%H:%M:%S')


def _flatten_single_line(text: str) -> str:
    if '\n' not in text and '\r' not in text:
        return text.strip()
    return ' '.join(part.strip() for part in text.splitlines() if part.strip())


def console_entry_from_beat(
    beat: ActivityBeat,
    *,
    plan_id: str | None = None,
    task_id: str | None = None,
    session_key: str | None = None,
    timestamp: str | None = None,
) -> ConsoleEntry:
    resolved_time = timestamp if timestamp is not None else current_timestamp()
    source = _flatten_single_line(beat.label or beat.kind or 'Agent')
    message = _flatten_single_line(beat.description or beat.label or '')
    if beat.deviation:
        kind = ConsoleEntryKind.DEVIATION
        message = _flatten_single_line(beat.deviation)
    elif beat.kind == 'narration':
        kind = ConsoleEntryKind.NARRATION
    elif beat.is_dangerous or beat.can_affect_system:
        kind = ConsoleEntryKind.SHELL
    elif beat.can_mutate_state:
        kind = ConsoleEntryKind.WRITE
    else:
        kind = ConsoleEntryKind.TOOL
    return ConsoleEntry(
        timestamp=resolved_time,
        kind=kind,
        source=source,
        message=message,
        plan_id=plan_id,
        task_id=task_id,
        session_key=session_key,
        is_dangerous=beat.is_dangerous,
        can_mutate_state=beat.can_mutate_state,
    )


class AgentConsole:
    def __init__(
        self,
        expanded_height: int = CONSOLE_DEFAULT_HEIGHT,
        transition_seconds: float = CONSOLE_TRANSITION_SECONDS,
    ) -> None:
        self.open: bool = False
        self.expanded_height: int = int(
            clamp(expanded_height, CONSOLE_MIN_HEIGHT, CONSOLE_MAX_HEIGHT)
        )
        self.transition_seconds: float = transition_seconds
        self.active_filter: str = 'all'
        self.entries: list[ConsoleEntry] = []
        self.follow_tail: bool = True
        self.scroll_offset: float = 0.0
        self.target_scroll_offset: float = 0.0
        self.unread_count: int = 0
        self.unread_errors: int = 0
        self.unread_deviations: int = 0
        self.pulse: PulseState = PulseState(duration=0.45)
        self._from_fraction: float = 0.0
        self._to_fraction: float = 0.0
        self._progress: float = 1.0
        self._entries_version: int = 0
        self._filtered_cache_key: tuple[int, str, int] | None = None
        self._filtered_cache: list[ConsoleEntry] = []
        self.selected_entry_index: int | None = None
        self.text_selection: TextSelection | None = None

    @property
    def entries_version(self) -> int:
        return self._entries_version

    @property
    def is_animating(self) -> bool:
        return (
            self._progress < 1.0
            or self.pulse.active
            or (
                not self.follow_tail and abs(self.target_scroll_offset - self.scroll_offset) > 0.005
            )
        )

    def height_fraction(self) -> float:
        eased = ease_out_cubic(self._progress)
        return self._from_fraction + (self._to_fraction - self._from_fraction) * eased

    def is_visible_expanded(self) -> bool:
        return self.open or self.height_fraction() > 0.02

    def toggle(self, animated: bool = True) -> bool:
        if self.open:
            self.collapse(animated=animated)
        else:
            self.expand(animated=animated)
        return self.open

    def expand(self, animated: bool = True) -> bool:
        if self.open:
            return False
        self._from_fraction = self.height_fraction()
        self.open = True
        self._to_fraction = 1.0
        self._progress = 0.0 if animated and self.transition_seconds > 0 else 1.0
        self.unread_count = 0
        self.unread_errors = 0
        self.unread_deviations = 0
        return True

    def collapse(self, animated: bool = True) -> bool:
        if not self.open:
            return False
        self._from_fraction = self.height_fraction()
        self.open = False
        self._to_fraction = 0.0
        self._progress = 0.0 if animated and self.transition_seconds > 0 else 1.0
        return True

    def set_expanded_height(self, height: int) -> int:
        clamped = int(clamp(height, CONSOLE_MIN_HEIGHT, CONSOLE_MAX_HEIGHT))
        self.expanded_height = clamped
        return clamped

    def append(self, entry: ConsoleEntry) -> None:
        self.entries.append(entry)
        if len(self.entries) > CONSOLE_MAX_ENTRIES:
            trimmed = len(self.entries) - CONSOLE_MAX_ENTRIES
            removed = self.entries[:trimmed]
            self.entries = self.entries[trimmed:]
            if self.active_filter == 'all':
                trimmed_visible = trimmed
            else:
                allowed = _KINDS_BY_FILTER.get(self.active_filter, _KINDS_BY_FILTER['all'])
                trimmed_visible = sum(1 for item in removed if item.kind in allowed)
            self.scroll_offset = max(0.0, self.scroll_offset - trimmed_visible)
            self.target_scroll_offset = max(0.0, self.target_scroll_offset - trimmed_visible)
            self.clear_selection()
        self._entries_version += 1
        if not self.open:
            self.unread_count += 1
            if entry.kind == ConsoleEntryKind.ERROR:
                self.unread_errors += 1
            elif entry.kind == ConsoleEntryKind.DEVIATION:
                self.unread_deviations += 1
        self.pulse.trigger(entry.kind.value)

    def clear(self) -> None:
        self.entries.clear()
        self._entries_version += 1
        self.scroll_offset = 0.0
        self.target_scroll_offset = 0.0
        self.unread_count = 0
        self.unread_errors = 0
        self.unread_deviations = 0
        self.follow_tail = True
        self.clear_selection()

    def clear_selection(self) -> None:
        self.selected_entry_index = None
        self.text_selection = None

    @property
    def has_selection(self) -> bool:
        return (
            self.text_selection is not None and not self.text_selection.is_empty
        ) or self.selected_entry_index is not None

    def _filtered_messages(self) -> list[str]:
        return [entry.message for entry in self.filtered_entries()]

    def select_entry(self, entry_index: int, *, extend: bool = False) -> None:
        filtered = self.filtered_entries()
        if not filtered:
            self.clear_selection()
            return
        clamped = max(0, min(entry_index, len(filtered) - 1))
        messages = [entry.message for entry in filtered]
        if extend and self.selected_entry_index is not None:
            anchor_idx = max(0, min(self.selected_entry_index, len(filtered) - 1))
            self.text_selection = full_line_selection(messages, anchor_idx, clamped)
            self.selected_entry_index = clamped
        else:
            self.selected_entry_index = clamped
            self.text_selection = full_line_selection(messages, clamped)

    def set_text_selection(
        self, anchor: TextPosition, focus: TextPosition, *, line_mode: bool = False
    ) -> None:
        messages = self._filtered_messages()
        if not messages:
            self.clear_selection()
            return
        clamped_anchor = clamp_text_position(messages, anchor)
        clamped_focus = clamp_text_position(messages, focus)
        if line_mode:
            self.text_selection = TextSelection(
                anchor=TextPosition(clamped_anchor.line, 0),
                focus=TextPosition(clamped_focus.line, len(messages[clamped_focus.line])),
                line_mode=True,
            )
        else:
            self.text_selection = TextSelection(
                anchor=clamped_anchor, focus=clamped_focus, line_mode=False
            )
        self.selected_entry_index = clamped_focus.line

    def extend_text_selection(self, focus: TextPosition, *, line_mode: bool | None = None) -> None:
        messages = self._filtered_messages()
        if not messages:
            self.clear_selection()
            return
        if self.text_selection is None:
            clamped = clamp_text_position(messages, focus)
            self.set_text_selection(clamped, clamped, line_mode=bool(line_mode))
            return
        use_line_mode = self.text_selection.line_mode if line_mode is None else line_mode
        self.set_text_selection(self.text_selection.anchor, focus, line_mode=use_line_mode)

    def select_word(self, entry_index: int, column: int) -> None:
        messages = self._filtered_messages()
        sel = word_selection(messages, entry_index, column)
        if sel is None:
            self.clear_selection()
            return
        self.text_selection = sel
        self.selected_entry_index = sel.focus.line

    def select_all_entries(self) -> None:
        messages = self._filtered_messages()
        if not messages:
            self.clear_selection()
            return
        self.text_selection = full_line_selection(messages, 0, len(messages) - 1)
        self.selected_entry_index = len(messages) - 1

    def selected_copy_text(self) -> tuple[str, str] | None:
        """Return (payload, notice) for the active console selection or fallback entry."""
        filtered = self.filtered_entries()
        if not filtered:
            return None
        messages = [entry.message for entry in filtered]
        if self.text_selection is not None and not self.text_selection.is_empty:
            clamped = self.text_selection.clamped(messages)
            if clamped is not None and not clamped.is_empty:
                if clamped.line_mode:
                    lo, hi = clamped.line_range
                    chosen = filtered[lo : hi + 1]
                    payload = '\n'.join(format_console_entry(e) for e in chosen)
                    if len(chosen) == 1:
                        return (payload, 'Copied console entry')
                    return (payload, f'Copied {len(chosen)} console entries')
                extracted = clamped.extract(messages)
                if extracted:
                    return (extracted, 'Copied console selection')
        if self.selected_entry_index is not None and 0 <= self.selected_entry_index < len(filtered):
            entry = filtered[self.selected_entry_index]
            return (format_console_entry(entry), 'Copied console entry')
        latest = filtered[-1]
        return (format_console_entry(latest), 'Copied console entry')

    def all_filtered_text(self) -> str:
        return '\n'.join(format_console_entry(e) for e in self.filtered_entries())

    def set_filter(self, filter_name: str) -> str:
        normalized = filter_name.strip().lower()
        if normalized not in _KINDS_BY_FILTER:
            normalized = 'all'
        self.active_filter = normalized
        self.follow_tail = True
        self.scroll_offset = 0.0
        self.target_scroll_offset = 0.0
        self.clear_selection()
        return self.active_filter

    def cycle_filter(self) -> str:
        current_index = CONSOLE_FILTERS.index(self.active_filter)
        next_filter = CONSOLE_FILTERS[(current_index + 1) % len(CONSOLE_FILTERS)]
        return self.set_filter(next_filter)

    def filtered_entries(self) -> list[ConsoleEntry]:
        cache_key = (self._entries_version, self.active_filter, len(self.entries))
        if self._filtered_cache_key == cache_key:
            return self._filtered_cache
        if self.active_filter == 'all':
            result = list(self.entries)
        else:
            allowed = _KINDS_BY_FILTER.get(self.active_filter, _KINDS_BY_FILTER['all'])
            result = [entry for entry in self.entries if entry.kind in allowed]
        self._filtered_cache_key = cache_key
        self._filtered_cache = result
        return result

    def latest_entry(self) -> ConsoleEntry | None:
        return self.entries[-1] if self.entries else None

    def max_scroll(self, visible_rows: int) -> float:
        total = len(self.filtered_entries())
        return float(max(0, total - max(1, visible_rows)))

    def scroll(self, delta: float, visible_rows: int, animated: bool = True) -> None:
        limit = self.max_scroll(visible_rows)
        if self.follow_tail:
            self.scroll_offset = limit
            self.target_scroll_offset = limit
        else:
            self.scroll_offset = clamp(self.scroll_offset, 0.0, limit)
            self.target_scroll_offset = clamp(self.target_scroll_offset, 0.0, limit)
        target = clamp(self.target_scroll_offset + delta, 0.0, limit)
        self.target_scroll_offset = target
        self.follow_tail = target >= limit - 0.1
        if not animated or self.follow_tail:
            self.scroll_offset = target

    def jump_to_top(self, animated: bool = True) -> None:
        self.follow_tail = False
        self.target_scroll_offset = 0.0
        if not animated:
            self.scroll_offset = 0.0

    def jump_to_bottom(self, visible_rows: int, animated: bool = True) -> None:
        limit = self.max_scroll(visible_rows)
        self.follow_tail = True
        self.target_scroll_offset = limit
        if not animated or self.follow_tail:
            self.scroll_offset = limit

    def toggle_follow(self, visible_rows: int, animated: bool = True) -> bool:
        if self.follow_tail:
            limit = self.max_scroll(visible_rows)
            self.follow_tail = False
            self.scroll_offset = limit
            self.target_scroll_offset = limit
        else:
            self.jump_to_bottom(visible_rows, animated=animated)
        return self.follow_tail

    def effective_scroll(self, visible_rows: int) -> float:
        limit = self.max_scroll(visible_rows)
        if self.follow_tail:
            return limit
        return clamp(self.scroll_offset, 0.0, limit)

    def tick(self, dt: float, animated: bool = True) -> None:
        dt = max(dt, 0.0)
        self.pulse.tick(dt)
        if self._progress < 1.0:
            if not animated or self.transition_seconds <= 0:
                self._progress = 1.0
            else:
                self._progress = min(1.0, self._progress + dt / self.transition_seconds)
        if self.follow_tail or not animated:
            self.scroll_offset = self.target_scroll_offset
        elif abs(self.target_scroll_offset - self.scroll_offset) > 0.005:
            self.scroll_offset = smooth_approach(
                self.scroll_offset, self.target_scroll_offset, dt, speed=SMOOTH_SCROLL_SPEED
            )
            if abs(self.target_scroll_offset - self.scroll_offset) <= 0.005:
                self.scroll_offset = self.target_scroll_offset
        else:
            self.scroll_offset = self.target_scroll_offset
