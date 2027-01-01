from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from dandy_ide.domain.animation import PulseState, clamp, ease_out_cubic
from dandy_ide.domain.explorer.text_selection import TextPosition, TextSelection, word_selection
from dandy_ide.domain.terminal.links import TerminalLink
from dandy_ide.domain.terminal.parser import VtParser
from dandy_ide.domain.terminal.screen import (
    DEFAULT_SCROLLBACK_LINES,
    DEFAULT_TERMINAL_COLUMNS,
    DEFAULT_TERMINAL_ROWS,
    TerminalScreen,
)
from dandy_ide.domain.terminal.search import TerminalSearchState

TERMINAL_COLLAPSED_HEIGHT = 30
TERMINAL_DEFAULT_HEIGHT = 260
TERMINAL_MIN_HEIGHT = 140
TERMINAL_MAX_HEIGHT = 1600
TERMINAL_MAX_HEIGHT_RATIO = 0.80
TERMINAL_MAXIMIZED_RATIO = TERMINAL_MAX_HEIGHT_RATIO
TERMINAL_TRANSITION_SECONDS = 0.18
TERMINAL_CURSOR_BLINK_SECONDS = 0.55
MAX_SPLIT_PANES = 4
MIN_SPLIT_RATIO = 0.15


class TerminalStatus(StrEnum):
    IDLE = 'idle'
    BUSY = 'busy'
    ERROR = 'error'


@dataclass(frozen=True)
class ShellProfile:
    identifier: str
    title: str
    command: str
    args: tuple[str, ...] = ()


@dataclass(frozen=True)
class HoveredTerminalLink:
    pane_id: str
    absolute_line: int
    link: TerminalLink


class TerminalPane:
    """Single interactive PTY-backed terminal pane inside a tab."""

    def __init__(
        self,
        *,
        pane_id: str | None = None,
        title: str = 'Shell',
        cwd: str = '',
        shell_profile: str = 'auto',
        columns: int = DEFAULT_TERMINAL_COLUMNS,
        rows: int = DEFAULT_TERMINAL_ROWS,
        max_scrollback: int = DEFAULT_SCROLLBACK_LINES,
    ) -> None:
        self.pane_id: str = pane_id if pane_id is not None else uuid4().hex[:10]
        self.default_title: str = title
        self.initial_cwd: str = cwd
        self.shell_profile: str = shell_profile
        self.screen: TerminalScreen = TerminalScreen(
            columns=columns, rows=rows, max_scrollback=max_scrollback
        )
        self.parser: VtParser = VtParser(self.screen)
        self.scroll_offset: int = 0
        self.follow_tail: bool = True
        self.selection: TextSelection | None = None
        self.exited: bool = False
        self.exit_code: int | None = None
        self.foreground_busy: bool = False
        self.bell_pulse: PulseState = PulseState(duration=0.35)
        self.cursor_blink_elapsed: float = 0.0
        self.cursor_blink_visible: bool = True
        self._last_bell_count: int = 0

    @property
    def title(self) -> str:
        return self.screen.title or self.default_title

    @property
    def cwd(self) -> str:
        return self.screen.cwd or self.initial_cwd

    @property
    def short_cwd(self) -> str:
        resolved = self.cwd
        if not resolved:
            return ''
        name = Path(resolved).name
        return name or resolved

    @property
    def status(self) -> TerminalStatus:
        if self.exited:
            if self.exit_code is not None and self.exit_code != 0:
                return TerminalStatus.ERROR
            return TerminalStatus.IDLE
        if self.foreground_busy or self.screen.command_running:
            return TerminalStatus.BUSY
        if (
            self.screen.last_command_exit_code is not None
            and self.screen.last_command_exit_code != 0
        ):
            return TerminalStatus.ERROR
        return TerminalStatus.IDLE

    @property
    def revision(self) -> int:
        return self.screen.revision

    @property
    def has_selection(self) -> bool:
        return self.selection is not None and not self.selection.is_empty

    def feed_bytes(self, data: bytes) -> list[bytes]:
        if not data:
            return []
        was_at_bottom = self.follow_tail or self.scroll_offset == 0
        old_scrollback = self.screen.scrollback_count
        self.parser.feed_bytes(data)
        if self.screen.bell_count != self._last_bell_count:
            self._last_bell_count = self.screen.bell_count
            self.bell_pulse.trigger('bell')
        if was_at_bottom or self.screen.modes.alternate_screen:
            self.scroll_offset = 0
            self.follow_tail = True
        else:
            delta_lines = self.screen.scrollback_count - old_scrollback
            if delta_lines > 0:
                self.scroll_offset = min(
                    self.screen.scrollback_count, self.scroll_offset + delta_lines
                )
        return self.screen.drain_responses()

    def notify_user_input(self) -> None:
        self.cursor_blink_elapsed = 0.0
        self.cursor_blink_visible = True
        if not self.follow_tail:
            self.scroll_to_bottom()

    def scroll_lines(self, delta_up: int) -> None:
        if self.screen.modes.alternate_screen:
            return
        max_offset = self.screen.scrollback_count
        updated = max(0, min(max_offset, self.scroll_offset + delta_up))
        self.scroll_offset = updated
        self.follow_tail = updated == 0

    def scroll_to_bottom(self) -> None:
        self.scroll_offset = 0
        self.follow_tail = True

    def scroll_to_absolute_line(self, absolute_line: int) -> None:
        if self.screen.modes.alternate_screen:
            return
        scrollback_len = self.screen.scrollback_count
        desired_top = max(0, absolute_line - self.screen.rows // 3)
        offset = max(0, min(scrollback_len, scrollback_len - desired_top))
        self.scroll_offset = offset
        self.follow_tail = offset == 0

    def clear_selection(self) -> None:
        self.selection = None

    def set_selection(
        self, anchor: TextPosition, focus: TextPosition, *, line_mode: bool = False
    ) -> None:
        total = max(1, self.screen.total_line_count)
        clamped_anchor = TextPosition(
            line=max(0, min(total - 1, anchor.line)),
            column=max(0, min(self.screen.columns, anchor.column)),
        )
        clamped_focus = TextPosition(
            line=max(0, min(total - 1, focus.line)),
            column=max(0, min(self.screen.columns, focus.column)),
        )
        if line_mode:
            self.selection = TextSelection(
                anchor=TextPosition(clamped_anchor.line, 0),
                focus=TextPosition(clamped_focus.line, self.screen.columns),
                line_mode=True,
            )
        else:
            self.selection = TextSelection(
                anchor=clamped_anchor, focus=clamped_focus, line_mode=False
            )

    def extend_selection(self, focus: TextPosition, *, line_mode: bool | None = None) -> None:
        if self.selection is None:
            self.set_selection(focus, focus, line_mode=bool(line_mode))
            return
        use_line_mode = self.selection.line_mode if line_mode is None else line_mode
        self.set_selection(self.selection.anchor, focus, line_mode=use_line_mode)

    def select_word_at(self, absolute_line: int, column: int) -> None:
        row = self.screen.row_at_absolute(absolute_line)
        if row is None:
            self.clear_selection()
            return
        text = row.plain_text(trim_trailing_spaces=False)
        selected = word_selection([text], 0, column)
        if selected is None:
            self.clear_selection()
            return
        self.selection = TextSelection(
            anchor=TextPosition(absolute_line, selected.anchor.column),
            focus=TextPosition(absolute_line, selected.focus.column),
            line_mode=False,
        )

    def select_line(self, absolute_line: int) -> None:
        self.set_selection(
            TextPosition(absolute_line, 0),
            TextPosition(absolute_line, self.screen.columns),
            line_mode=True,
        )

    def selected_text(self) -> str:
        if self.selection is None or self.selection.is_empty:
            return ''
        return self.screen.extract_text(self.selection)

    def tick(self, dt: float, *, focused: bool, blink_enabled: bool) -> None:
        dt = max(0.0, dt)
        self.bell_pulse.tick(dt)
        if not focused or not blink_enabled or self.exited:
            self.cursor_blink_elapsed = 0.0
            self.cursor_blink_visible = True
            return
        self.cursor_blink_elapsed += dt
        if self.cursor_blink_elapsed >= TERMINAL_CURSOR_BLINK_SECONDS:
            self.cursor_blink_elapsed %= TERMINAL_CURSOR_BLINK_SECONDS
            self.cursor_blink_visible = not self.cursor_blink_visible


@dataclass
class TerminalTab:
    tab_id: str
    panes: list[TerminalPane] = field(default_factory=list)
    active_pane_id: str = ''
    split_ratios: list[float] = field(default_factory=list)
    custom_title: str = ''

    def __post_init__(self) -> None:
        if self.panes and not self.active_pane_id:
            self.active_pane_id = self.panes[0].pane_id
        self.normalize_split_ratios()

    @property
    def active_pane(self) -> TerminalPane | None:
        for pane in self.panes:
            if pane.pane_id == self.active_pane_id:
                return pane
        return self.panes[0] if self.panes else None

    @property
    def status(self) -> TerminalStatus:
        if any(pane.status == TerminalStatus.BUSY for pane in self.panes):
            return TerminalStatus.BUSY
        if any(pane.status == TerminalStatus.ERROR for pane in self.panes):
            return TerminalStatus.ERROR
        return TerminalStatus.IDLE

    @property
    def title(self) -> str:
        if self.custom_title:
            return self.custom_title
        pane = self.active_pane
        if pane is None:
            return 'Terminal'
        if len(self.panes) > 1:
            return f'{pane.title} ({len(self.panes)})'
        return pane.title

    def normalize_split_ratios(self) -> None:
        count = len(self.panes)
        if count <= 0:
            self.split_ratios = []
            return
        if len(self.split_ratios) != count or sum(self.split_ratios) <= 0.0:
            equal = 1.0 / float(count)
            self.split_ratios = [equal] * count
            return
        total = sum(self.split_ratios)
        self.split_ratios = [max(MIN_SPLIT_RATIO, ratio / total) for ratio in self.split_ratios]
        total = sum(self.split_ratios)
        self.split_ratios = [ratio / total for ratio in self.split_ratios]

    def add_split_pane(self, pane: TerminalPane) -> bool:
        if len(self.panes) >= MAX_SPLIT_PANES:
            return False
        self.panes.append(pane)
        self.active_pane_id = pane.pane_id
        equal = 1.0 / float(len(self.panes))
        self.split_ratios = [equal] * len(self.panes)
        return True

    def remove_pane(self, pane_id: str) -> TerminalPane | None:
        removed: TerminalPane | None = None
        removed_index = -1
        for index, pane in enumerate(self.panes):
            if pane.pane_id == pane_id:
                removed = self.panes.pop(index)
                removed_index = index
                break
        if removed is None:
            return None
        if 0 <= removed_index < len(self.split_ratios):
            self.split_ratios.pop(removed_index)
        self.normalize_split_ratios()
        if self.active_pane_id == pane_id:
            if self.panes:
                next_index = min(removed_index, len(self.panes) - 1)
                self.active_pane_id = self.panes[next_index].pane_id
            else:
                self.active_pane_id = ''
        return removed

    def step_active_pane(self, delta: int) -> TerminalPane | None:
        if not self.panes:
            return None
        current_index = 0
        for index, pane in enumerate(self.panes):
            if pane.pane_id == self.active_pane_id:
                current_index = index
                break
        next_index = (current_index + delta) % len(self.panes)
        self.active_pane_id = self.panes[next_index].pane_id
        return self.panes[next_index]

    def adjust_divider(self, divider_index: int, fraction_of_total: float) -> None:
        if divider_index < 0 or divider_index >= len(self.panes) - 1:
            return
        self.normalize_split_ratios()
        prefix = sum(self.split_ratios[:divider_index])
        pair_total = self.split_ratios[divider_index] + self.split_ratios[divider_index + 1]
        min_side = min(MIN_SPLIT_RATIO, pair_total * 0.45)
        left_ratio = clamp(fraction_of_total - prefix, min_side, pair_total - min_side)
        self.split_ratios[divider_index] = left_ratio
        self.split_ratios[divider_index + 1] = pair_total - left_ratio


@dataclass
class ProjectTerminalWorkspace:
    project_root: str
    tabs: list[TerminalTab] = field(default_factory=list)
    active_tab_id: str = ''
    search: TerminalSearchState = field(default_factory=TerminalSearchState)

    @property
    def active_tab(self) -> TerminalTab | None:
        for tab in self.tabs:
            if tab.tab_id == self.active_tab_id:
                return tab
        return self.tabs[0] if self.tabs else None

    @property
    def active_pane(self) -> TerminalPane | None:
        tab = self.active_tab
        return tab.active_pane if tab is not None else None

    def all_panes(self) -> list[TerminalPane]:
        result: list[TerminalPane] = []
        for tab in self.tabs:
            result.extend(tab.panes)
        return result

    def find_pane(self, pane_id: str) -> tuple[TerminalTab, TerminalPane] | None:
        for tab in self.tabs:
            for pane in tab.panes:
                if pane.pane_id == pane_id:
                    return (tab, pane)
        return None


class TerminalDrawerState:
    def __init__(
        self,
        expanded_height: int = TERMINAL_DEFAULT_HEIGHT,
        transition_seconds: float = TERMINAL_TRANSITION_SECONDS,
    ) -> None:
        self.open: bool = False
        self.maximized: bool = False
        self.focused: bool = False
        self.expanded_height: int = int(
            clamp(expanded_height, TERMINAL_MIN_HEIGHT, TERMINAL_MAX_HEIGHT)
        )
        self.transition_seconds: float = transition_seconds
        self.profile_menu_open: bool = False
        self.hovered_link: HoveredTerminalLink | None = None
        self._from_fraction: float = 0.0
        self._to_fraction: float = 0.0
        self._progress: float = 1.0

    @property
    def is_animating(self) -> bool:
        return self._progress < 1.0

    def height_fraction(self) -> float:
        eased = ease_out_cubic(self._progress)
        return self._from_fraction + (self._to_fraction - self._from_fraction) * eased

    def is_visible_expanded(self) -> bool:
        return self.open or self.height_fraction() > 0.02

    def expand(self, *, animated: bool = True, focus: bool = True) -> bool:
        changed = not self.open
        if changed:
            self._from_fraction = self.height_fraction()
            self.open = True
            self._to_fraction = 1.0
            self._progress = 0.0 if animated and self.transition_seconds > 0 else 1.0
        if focus:
            self.focused = True
        return changed

    def collapse(self, *, animated: bool = True) -> bool:
        self.focused = False
        self.profile_menu_open = False
        self.hovered_link = None
        if not self.open:
            return False
        self._from_fraction = self.height_fraction()
        self.open = False
        self._to_fraction = 0.0
        self._progress = 0.0 if animated and self.transition_seconds > 0 else 1.0
        return True

    def set_expanded_height(self, height: int) -> int:
        clamped = int(clamp(height, TERMINAL_MIN_HEIGHT, TERMINAL_MAX_HEIGHT))
        self.expanded_height = clamped
        self.maximized = False
        return clamped

    def toggle_maximized(self) -> bool:
        self.maximized = not self.maximized
        return self.maximized

    def tick(self, dt: float, *, animated: bool = True) -> None:
        dt = max(0.0, dt)
        if self._progress < 1.0:
            if not animated or self.transition_seconds <= 0:
                self._progress = 1.0
            else:
                self._progress = min(1.0, self._progress + dt / self.transition_seconds)
