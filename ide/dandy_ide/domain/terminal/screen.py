from collections import deque
from dataclasses import dataclass, replace
from enum import StrEnum
from urllib.parse import unquote, urlparse

from dandy_ide.domain.explorer.text_selection import TextSelection
from dandy_ide.domain.terminal.cells import (
    DEFAULT_ASCII_CELLS,
    DEFAULT_CELL_STYLE,
    CellStyle,
    TerminalCell,
    TerminalRow,
    ascii_cells_for_style,
    blank_cell,
    character_display_width,
)
from dandy_ide.domain.terminal.sgr import apply_sgr

DEFAULT_TERMINAL_COLUMNS = 80
DEFAULT_TERMINAL_ROWS = 24
DEFAULT_SCROLLBACK_LINES = 5000
MIN_SCROLLBACK_LINES = 200
MAX_SCROLLBACK_LINES = 50000

_DEC_SPECIAL_GRAPHICS: dict[str, str] = {
    '`': '◆',
    'a': '▒',
    'f': '°',
    'g': '±',
    'j': '┘',
    'k': '┐',
    'l': '┌',
    'm': '└',
    'n': '┼',
    'o': '⎺',
    'p': '⎻',
    'q': '─',
    'r': '⎼',
    's': '⎽',
    't': '├',
    'u': '┤',
    'v': '┴',
    'w': '┬',
    'x': '│',
    'y': '≤',
    'z': '≥',
    '{': 'π',
    '|': '≠',
    '}': '£',
    '~': '·',
}


class CursorStyle(StrEnum):
    BLOCK = 'block'
    BAR = 'bar'
    UNDERLINE = 'underline'


class MouseTrackingMode(StrEnum):
    OFF = 'off'
    X10 = 'x10'
    NORMAL = 'normal'
    BUTTON_EVENT = 'button_event'
    ANY_EVENT = 'any_event'


@dataclass
class TerminalModes:
    origin_mode: bool = False
    auto_wrap: bool = True
    cursor_visible: bool = True
    application_cursor_keys: bool = False
    application_keypad: bool = False
    bracketed_paste: bool = False
    focus_reporting: bool = False
    synchronized_output: bool = False
    mouse_mode: MouseTrackingMode = MouseTrackingMode.OFF
    mouse_sgr: bool = False
    alternate_screen: bool = False
    linefeed_newline: bool = False
    insert_mode: bool = False
    cursor_style: CursorStyle = CursorStyle.BLOCK


@dataclass(frozen=True)
class _SavedCursor:
    row: int
    column: int
    style: CellStyle
    origin_mode: bool
    auto_wrap: bool
    wrap_pending: bool
    charset_g0: str
    charset_g1: str
    active_charset: int


class TerminalScreen:
    """In-memory VT500 / xterm screen buffer with scrollback and alternate screen."""

    def __init__(
        self,
        columns: int = DEFAULT_TERMINAL_COLUMNS,
        rows: int = DEFAULT_TERMINAL_ROWS,
        *,
        max_scrollback: int = DEFAULT_SCROLLBACK_LINES,
    ) -> None:
        self.columns: int = max(2, columns)
        self.rows: int = max(2, rows)
        self.max_scrollback: int = max(
            MIN_SCROLLBACK_LINES, min(MAX_SCROLLBACK_LINES, max_scrollback)
        )
        self.modes: TerminalModes = TerminalModes()
        self.cursor_row: int = 0
        self.cursor_column: int = 0
        self.style: CellStyle = DEFAULT_CELL_STYLE
        self.title: str = ''
        self.cwd: str = ''
        self.command_running: bool = False
        self.last_command_exit_code: int | None = None
        self.bell_count: int = 0
        self.revision: int = 1
        self._wrap_pending: bool = False
        self._scroll_top: int = 0
        self._scroll_bottom: int = self.rows - 1
        self._charset_g0: str = 'B'
        self._charset_g1: str = 'B'
        self._active_charset: int = 0
        self._last_printed_char: str = ' '
        self._tab_stops: set[int] = set(range(8, self.columns, 8))
        self._grid: list[TerminalRow] = [TerminalRow(self.columns) for _ in range(self.rows)]
        self._scrollback: deque[TerminalRow] = deque(maxlen=self.max_scrollback)
        self._saved_primary_grid: list[TerminalRow] | None = None
        self._saved_primary_cursor: _SavedCursor | None = None
        self._saved_cursor: _SavedCursor | None = None
        self._pending_responses: list[bytes] = []

    def set_max_scrollback(self, max_scrollback: int) -> None:
        clamped = max(MIN_SCROLLBACK_LINES, min(MAX_SCROLLBACK_LINES, max_scrollback))
        if clamped == self.max_scrollback:
            return
        self.max_scrollback = clamped
        self._scrollback = deque(self._scrollback, maxlen=clamped)

    def drain_responses(self) -> list[bytes]:
        if not self._pending_responses:
            return []
        out = list(self._pending_responses)
        self._pending_responses.clear()
        return out

    @property
    def scrollback_count(self) -> int:
        return 0 if self.modes.alternate_screen else len(self._scrollback)

    @property
    def total_line_count(self) -> int:
        return self.scrollback_count + self.rows

    def row_at_absolute(self, absolute_index: int) -> TerminalRow | None:
        scrollback_len = self.scrollback_count
        if absolute_index < 0 or absolute_index >= scrollback_len + self.rows:
            return None
        if absolute_index < scrollback_len:
            return self._scrollback[absolute_index]
        return self._grid[absolute_index - scrollback_len]

    def visible_rows(self, scroll_offset_from_bottom: int = 0) -> tuple[int, list[TerminalRow]]:
        """Return (first_absolute_index, rows) for the viewport at scroll_offset_from_bottom."""
        scrollback_len = self.scrollback_count
        clamped_offset = max(0, min(scrollback_len, scroll_offset_from_bottom))
        first_absolute = scrollback_len - clamped_offset
        result: list[TerminalRow] = []
        for offset in range(self.rows):
            row = self.row_at_absolute(first_absolute + offset)
            if row is not None:
                result.append(row)
        return first_absolute, result

    def plain_text_lines(self, *, max_lines: int | None = None) -> list[str]:
        total = self.total_line_count
        start = 0 if max_lines is None else max(0, total - max(1, max_lines))
        lines: list[str] = []
        for index in range(start, total):
            row = self.row_at_absolute(index)
            if row is not None:
                lines.append(row.plain_text())
        while lines and not lines[-1]:
            lines.pop()
        return lines

    def extract_text(self, selection: TextSelection) -> str:
        start_pos, end_pos = selection.ordered
        total = self.total_line_count
        if total == 0:
            return ''
        start_line = max(0, min(start_pos.line, total - 1))
        end_line = max(0, min(end_pos.line, total - 1))
        parts: list[str] = []
        for line_index in range(start_line, end_line + 1):
            row = self.row_at_absolute(line_index)
            if row is None:
                continue
            full_text = row.plain_text(trim_trailing_spaces=False)
            col_start = start_pos.column if line_index == start_line else 0
            col_end = end_pos.column if line_index == end_line else len(full_text)
            segment = full_text[max(0, col_start) : max(0, col_end)]
            if (line_index < end_line and not row.wrapped) or (
                line_index == end_line and selection.line_mode
            ):
                segment = segment.rstrip(' ')
            parts.append(segment)
            if line_index < end_line and not row.wrapped:
                parts.append('\n')
        return ''.join(parts)

    def clear_scrollback(self) -> None:
        if self._scrollback:
            self._scrollback.clear()
            self.revision += 1

    def reset_full(self) -> None:
        self.modes = TerminalModes()
        self.cursor_row = 0
        self.cursor_column = 0
        self.style = DEFAULT_CELL_STYLE
        self._wrap_pending = False
        self._scroll_top = 0
        self._scroll_bottom = self.rows - 1
        self._charset_g0 = 'B'
        self._charset_g1 = 'B'
        self._active_charset = 0
        self._tab_stops = set(range(8, self.columns, 8))
        self._saved_primary_grid = None
        self._saved_primary_cursor = None
        self._saved_cursor = None
        self._grid = [TerminalRow(self.columns) for _ in range(self.rows)]
        self._scrollback.clear()
        self.command_running = False
        self.last_command_exit_code = None
        self.revision += 1

    def resize(self, columns: int, rows: int) -> bool:
        target_cols = max(2, columns)
        target_rows = max(2, rows)
        if target_cols == self.columns and target_rows == self.rows:
            return False

        for row in self._grid:
            row.resize(target_cols)
        if self._saved_primary_grid is not None:
            for row in self._saved_primary_grid:
                row.resize(target_cols)

        if target_rows > self.rows:
            extra = target_rows - self.rows
            if not self.modes.alternate_screen and self._scrollback:
                pulled = min(extra, len(self._scrollback))
                restored: list[TerminalRow] = []
                for _ in range(pulled):
                    old_row = self._scrollback.pop()
                    old_row.resize(target_cols)
                    restored.append(old_row)
                restored.reverse()
                self._grid = restored + self._grid
                self.cursor_row += pulled
                extra -= pulled
            for _ in range(extra):
                self._grid.append(TerminalRow(target_cols))
        elif target_rows < self.rows:
            excess = self.rows - target_rows
            if not self.modes.alternate_screen:
                push_top = min(excess, max(0, self.cursor_row - (target_rows - 1)))
                for _ in range(push_top):
                    self._scrollback.append(self._grid.pop(0))
                self.cursor_row = max(0, self.cursor_row - push_top)
                remaining_excess = excess - push_top
                if remaining_excess > 0:
                    del self._grid[target_rows:]
            else:
                del self._grid[target_rows:]

        self.columns = target_cols
        self.rows = target_rows
        self._scroll_top = 0
        self._scroll_bottom = self.rows - 1
        self.cursor_row = max(0, min(self.rows - 1, self.cursor_row))
        self.cursor_column = max(0, min(self.columns - 1, self.cursor_column))
        self._wrap_pending = False
        self._tab_stops = {stop for stop in self._tab_stops if stop < self.columns}
        for stop in range(8, self.columns, 8):
            self._tab_stops.add(stop)
        self.revision += 1
        return True

    def print_ascii_run(self, text: str) -> None:
        if not text:
            return
        active_set = self._charset_g1 if self._active_charset == 1 else self._charset_g0
        if active_set == '0' or self.modes.insert_mode:
            for character in text:
                self.print_char(character)
            return

        columns = self.columns
        style = self.style
        cell_table = (
            DEFAULT_ASCII_CELLS if style is DEFAULT_CELL_STYLE else ascii_cells_for_style(style)
        )
        auto_wrap = self.modes.auto_wrap
        pos = 0
        total = len(text)
        self._last_printed_char = text[-1]

        while pos < total:
            if self._wrap_pending:
                if auto_wrap:
                    wrapped_row = self._grid[self.cursor_row]
                    wrapped_row.wrapped = True
                    wrapped_row.touch()
                    self.cursor_column = 0
                    self._line_feed()
                self._wrap_pending = False

            row = self._grid[self.cursor_row]
            col = self.cursor_column
            available = columns - col
            chunk = text[pos : pos + available]
            chunk_len = len(chunk)

            if row.has_wide:
                for offset in range(chunk_len):
                    self._clear_overlapping_wide_cell(row, col + offset)

            row.cells[col : col + chunk_len] = list(map(cell_table.__getitem__, chunk))
            row.touch()

            next_col = col + chunk_len
            if next_col >= columns:
                self.cursor_column = columns - 1
                self._wrap_pending = True
            else:
                self.cursor_column = next_col
            pos += chunk_len
            if not auto_wrap and pos < total:
                final_ch = text[-1]
                if row.has_wide:
                    self._clear_overlapping_wide_cell(row, columns - 1)
                row.cells[columns - 1] = cell_table[final_ch]
                row.touch()
                break

        self.revision += 1

    def print_char(self, character: str) -> None:
        active_set = self._charset_g1 if self._active_charset == 1 else self._charset_g0
        if active_set == '0' and character in _DEC_SPECIAL_GRAPHICS:
            character = _DEC_SPECIAL_GRAPHICS[character]

        width = character_display_width(character)
        if width == 0:
            self._attach_combining_character(character)
            return

        self._last_printed_char = character
        if self._wrap_pending:
            if self.modes.auto_wrap:
                self._grid[self.cursor_row].wrapped = True
                self._grid[self.cursor_row].touch()
                self.cursor_column = 0
                self._line_feed()
            self._wrap_pending = False

        if width == 2 and self.cursor_column == self.columns - 1:
            if self.modes.auto_wrap:
                row = self._grid[self.cursor_row]
                row.cells[self.cursor_column] = blank_cell(self.style)
                row.wrapped = True
                row.touch()
                self.cursor_column = 0
                self._line_feed()
            else:
                return

        row = self._grid[self.cursor_row]
        if self.modes.insert_mode:
            self._insert_blank_cells(width)

        if row.has_wide:
            self._clear_overlapping_wide_cell(row, self.cursor_column)
            if width == 2 and self.cursor_column + 1 < self.columns:
                self._clear_overlapping_wide_cell(row, self.cursor_column + 1)

        if width == 1 and self.style == DEFAULT_CELL_STYLE and character in DEFAULT_ASCII_CELLS:
            row.cells[self.cursor_column] = DEFAULT_ASCII_CELLS[character]
        else:
            row.cells[self.cursor_column] = TerminalCell(
                character=character, style=self.style, width=width
            )
        if width == 2 and self.cursor_column + 1 < self.columns:
            row.has_wide = True
            row.cells[self.cursor_column + 1] = TerminalCell(
                character='', style=self.style, width=0
            )
        row.touch()

        if self.cursor_column + width >= self.columns:
            self.cursor_column = self.columns - 1
            self._wrap_pending = True
        else:
            self.cursor_column += width
        self.revision += 1

    def _attach_combining_character(self, character: str) -> None:
        target_col = self.cursor_column if self._wrap_pending else self.cursor_column - 1
        if target_col < 0:
            return
        row = self._grid[self.cursor_row]
        if row.cells[target_col].width == 0 and target_col > 0:
            target_col -= 1
        existing = row.cells[target_col]
        if existing.character and len(existing.character) < 8:
            row.cells[target_col] = replace(existing, character=existing.character + character)
            row.touch()
            self.revision += 1

    def _clear_overlapping_wide_cell(self, row: TerminalRow, column: int) -> None:
        cell = row.cells[column]
        if cell.width == 0 and column > 0:
            row.cells[column - 1] = blank_cell(row.cells[column - 1].style)
            row.cells[column] = blank_cell(cell.style)
        elif cell.width == 2 and column + 1 < self.columns:
            row.cells[column + 1] = blank_cell(row.cells[column + 1].style)

    def execute_control(self, code_point: int) -> None:
        if code_point == 0x07:  # BEL
            self.bell_count += 1
            self.revision += 1
        elif code_point == 0x08:  # BS
            self._wrap_pending = False
            if self.cursor_column > 0:
                self.cursor_column -= 1
                self.revision += 1
        elif code_point == 0x09:  # HT
            self._wrap_pending = False
            next_stops = sorted(stop for stop in self._tab_stops if stop > self.cursor_column)
            self.cursor_column = next_stops[0] if next_stops else self.columns - 1
            self.revision += 1
        elif code_point in (0x0A, 0x0B, 0x0C):  # LF, VT, FF
            self._wrap_pending = False
            self._line_feed()
            if self.modes.linefeed_newline:
                self.cursor_column = 0
            self.revision += 1
        elif code_point == 0x0D:  # CR
            self._wrap_pending = False
            self.cursor_column = 0
            self.revision += 1
        elif code_point == 0x0E:  # SO
            self._active_charset = 1
        elif code_point == 0x0F:  # SI
            self._active_charset = 0

    def esc_dispatch(self, intermediates: str, final_char: str) -> None:
        if intermediates == '(':
            self._charset_g0 = final_char
            return
        if intermediates == ')':
            self._charset_g1 = final_char
            return
        if intermediates:
            return
        if final_char == '7':  # DECSC
            self._save_cursor()
        elif final_char == '8':  # DECRC
            self._restore_cursor()
        elif final_char == 'D':  # IND
            self._wrap_pending = False
            self._line_feed()
            self.revision += 1
        elif final_char == 'E':  # NEL
            self._wrap_pending = False
            self.cursor_column = 0
            self._line_feed()
            self.revision += 1
        elif final_char == 'H':  # HTS
            self._tab_stops.add(self.cursor_column)
        elif final_char == 'M':  # RI
            self._wrap_pending = False
            self._reverse_index()
            self.revision += 1
        elif final_char == 'c':  # RIS
            self.reset_full()
        elif final_char == '=':  # DECKPAM
            self.modes.application_keypad = True
        elif final_char == '>':  # DECKPNM
            self.modes.application_keypad = False

    def csi_dispatch(
        self,
        private_prefix: str,
        params: list[int],
        subparams: dict[int, list[int]],
        intermediates: str,
        final_char: str,
    ) -> None:
        if private_prefix == '?':
            self._dispatch_dec_private(params, final_char)
            return
        if private_prefix == '>':
            if final_char == 'c':
                self._pending_responses.append(b'\x1b[>0;10;1c')
            return
        if intermediates == ' ' and final_char == 'q':
            self._set_cursor_style(params[0] if params else 0)
            return
        if intermediates:
            return

        if final_char == 'm':
            self.style = apply_sgr(self.style, params, subparams)
            return

        first = params[0] if params else 0
        count = max(1, first)

        if final_char == 'A':  # CUU
            self._wrap_pending = False
            top_limit = self._scroll_top if self.cursor_row >= self._scroll_top else 0
            self.cursor_row = max(top_limit, self.cursor_row - count)
        elif final_char == 'B':  # CUD
            self._wrap_pending = False
            bottom_limit = (
                self._scroll_bottom if self.cursor_row <= self._scroll_bottom else self.rows - 1
            )
            self.cursor_row = min(bottom_limit, self.cursor_row + count)
        elif final_char == 'C':  # CUF
            self._wrap_pending = False
            self.cursor_column = min(self.columns - 1, self.cursor_column + count)
        elif final_char == 'D':  # CUB
            self._wrap_pending = False
            self.cursor_column = max(0, self.cursor_column - count)
        elif final_char == 'E':  # CNL
            self._wrap_pending = False
            self.cursor_row = min(self.rows - 1, self.cursor_row + count)
            self.cursor_column = 0
        elif final_char == 'F':  # CPL
            self._wrap_pending = False
            self.cursor_row = max(0, self.cursor_row - count)
            self.cursor_column = 0
        elif final_char in ('G', '`'):  # CHA / HPA
            self._wrap_pending = False
            self.cursor_column = max(0, min(self.columns - 1, count - 1))
        elif final_char in ('H', 'f'):  # CUP / HVP
            self._wrap_pending = False
            target_row = (params[0] if len(params) >= 1 and params[0] > 0 else 1) - 1
            target_col = (params[1] if len(params) >= 2 and params[1] > 0 else 1) - 1
            if self.modes.origin_mode:
                target_row += self._scroll_top
                self.cursor_row = max(self._scroll_top, min(self._scroll_bottom, target_row))
            else:
                self.cursor_row = max(0, min(self.rows - 1, target_row))
            self.cursor_column = max(0, min(self.columns - 1, target_col))
        elif final_char == 'd':  # VPA
            self._wrap_pending = False
            target_row = count - 1
            if self.modes.origin_mode:
                target_row += self._scroll_top
                self.cursor_row = max(self._scroll_top, min(self._scroll_bottom, target_row))
            else:
                self.cursor_row = max(0, min(self.rows - 1, target_row))
        elif final_char == 'J':  # ED
            self._erase_in_display(first)
        elif final_char == 'K':  # EL
            self._erase_in_line(first)
        elif final_char == 'L':  # IL
            self._insert_lines(count)
        elif final_char == 'M':  # DL
            self._delete_lines(count)
        elif final_char == '@':  # ICH
            self._insert_blank_cells(count)
        elif final_char == 'P':  # DCH
            self._delete_cells(count)
        elif final_char == 'X':  # ECH
            self._grid[self.cursor_row].clear_range(
                self.cursor_column, self.cursor_column + count, fill_style=self._erase_style()
            )
        elif final_char == 'S':  # SU
            self._scroll_up(count)
        elif final_char == 'T':  # SD
            self._scroll_down(count)
        elif final_char == 'r':  # DECSTBM
            top = (params[0] if len(params) >= 1 and params[0] > 0 else 1) - 1
            bottom = (params[1] if len(params) >= 2 and params[1] > 0 else self.rows) - 1
            top = max(0, min(self.rows - 1, top))
            bottom = max(0, min(self.rows - 1, bottom))
            if top < bottom:
                self._scroll_top = top
                self._scroll_bottom = bottom
                self.cursor_row = self._scroll_top if self.modes.origin_mode else 0
                self.cursor_column = 0
                self._wrap_pending = False
        elif final_char == 's':  # SCOSC
            self._save_cursor()
        elif final_char == 'u':  # SCORC
            self._restore_cursor()
        elif final_char == 'h':  # SM
            self._set_standard_modes(params, enabled=True)
        elif final_char == 'l':  # RM
            self._set_standard_modes(params, enabled=False)
        elif final_char == 'n':  # DSR
            if first == 5:
                self._pending_responses.append(b'\x1b[0n')
            elif first == 6:
                report_row = (
                    (self.cursor_row - self._scroll_top + 1)
                    if self.modes.origin_mode
                    else (self.cursor_row + 1)
                )
                self._pending_responses.append(
                    f'\x1b[{report_row};{self.cursor_column + 1}R'.encode('ascii')
                )
        elif final_char == 'c':  # DA1
            self._pending_responses.append(b'\x1b[?1;2c')
        elif final_char == 'g':  # TBC
            if first == 0:
                self._tab_stops.discard(self.cursor_column)
            elif first == 3:
                self._tab_stops.clear()
        elif final_char == 'b':  # REP
            for _ in range(min(count, self.columns * self.rows)):
                self.print_char(self._last_printed_char)
        elif final_char == 'I':  # CHT
            for _ in range(count):
                self.execute_control(0x09)
        elif final_char == 'Z':  # CBT
            self._wrap_pending = False
            for _ in range(count):
                prev_stops = [stop for stop in self._tab_stops if stop < self.cursor_column]
                self.cursor_column = max(prev_stops) if prev_stops else 0
        self.revision += 1

    def osc_dispatch(self, command_number: int, payload: str) -> None:
        if command_number in (0, 1, 2):
            self.title = payload.strip()
            self.revision += 1
        elif command_number == 7:
            parsed = urlparse(payload.strip())
            if parsed.scheme == 'file' and parsed.path:
                decoded = unquote(parsed.path)
                if len(decoded) >= 3 and decoded[0] == '/' and decoded[2] == ':':
                    decoded = decoded[1:]
                self.cwd = decoded
                self.revision += 1
        elif command_number == 8:
            separator = payload.find(';')
            if separator >= 0:
                uri = payload[separator + 1 :].strip()
                self.style = replace(self.style, hyperlink=uri)
        elif command_number == 133:
            self._handle_osc_133(payload)
        elif command_number == 3008:
            self._handle_osc_3008(payload)

    def _handle_osc_133(self, payload: str) -> None:
        parts = payload.split(';')
        marker = parts[0].strip() if parts else ''
        if marker == 'C':
            if not self.command_running:
                self.command_running = True
                self.revision += 1
        elif marker == 'D':
            exit_code = 0
            if len(parts) >= 2:
                raw_code = parts[1].strip()
                if raw_code.lstrip('-').isdigit():
                    exit_code = int(raw_code)
            if self.command_running or self.last_command_exit_code != exit_code:
                self.command_running = False
                self.last_command_exit_code = exit_code
                self.revision += 1
        elif marker in ('A', 'B') and self.command_running:
            self.command_running = False
            self.revision += 1

    def _handle_osc_3008(self, payload: str) -> None:
        fields: dict[str, str] = {}
        for part in payload.split(';'):
            eq_index = part.find('=')
            if eq_index > 0:
                fields[part[:eq_index].strip()] = part[eq_index + 1 :].strip()
        if not fields:
            return
        changed = False
        if 'start' in fields and fields.get('type') == 'command':
            if not self.command_running:
                self.command_running = True
                changed = True
        elif 'end' in fields:
            if self.command_running:
                self.command_running = False
                changed = True
            exit_kind = fields.get('exit', '').lower()
            raw_status = fields.get('status', '')
            if exit_kind == 'failure':
                parsed_status = int(raw_status) if raw_status.lstrip('-').isdigit() else 1
                next_code = parsed_status if parsed_status != 0 else 1
                if self.last_command_exit_code != next_code:
                    self.last_command_exit_code = next_code
                    changed = True
            elif exit_kind == 'success':
                if self.last_command_exit_code != 0:
                    self.last_command_exit_code = 0
                    changed = True
            elif raw_status.lstrip('-').isdigit():
                next_code = int(raw_status)
                if self.last_command_exit_code != next_code:
                    self.last_command_exit_code = next_code
                    changed = True
        cwd_value = fields.get('cwd')
        if cwd_value and cwd_value != self.cwd:
            self.cwd = cwd_value
            changed = True
        if changed:
            self.revision += 1

    def _erase_style(self) -> CellStyle:
        return CellStyle(background=self.style.background)

    def _set_cursor_style(self, code: int) -> None:
        if code in (0, 1, 2):
            self.modes.cursor_style = CursorStyle.BLOCK
        elif code in (3, 4):
            self.modes.cursor_style = CursorStyle.UNDERLINE
        elif code in (5, 6):
            self.modes.cursor_style = CursorStyle.BAR
        self.revision += 1

    def _set_standard_modes(self, params: list[int], *, enabled: bool) -> None:
        for mode in params:
            if mode == 4:
                self.modes.insert_mode = enabled
            elif mode == 20:
                self.modes.linefeed_newline = enabled

    def _dispatch_dec_private(self, params: list[int], final_char: str) -> None:
        if final_char not in ('h', 'l'):
            return
        enabled = final_char == 'h'
        for mode in params:
            if mode == 1:
                self.modes.application_cursor_keys = enabled
            elif mode == 6:
                self.modes.origin_mode = enabled
                self.cursor_row = self._scroll_top if enabled else 0
                self.cursor_column = 0
                self._wrap_pending = False
            elif mode == 7:
                self.modes.auto_wrap = enabled
            elif mode == 25:
                self.modes.cursor_visible = enabled
            elif mode == 9:
                self.modes.mouse_mode = MouseTrackingMode.X10 if enabled else MouseTrackingMode.OFF
            elif mode == 1000:
                self.modes.mouse_mode = (
                    MouseTrackingMode.NORMAL if enabled else MouseTrackingMode.OFF
                )
            elif mode == 1002:
                self.modes.mouse_mode = (
                    MouseTrackingMode.BUTTON_EVENT if enabled else MouseTrackingMode.OFF
                )
            elif mode == 1003:
                self.modes.mouse_mode = (
                    MouseTrackingMode.ANY_EVENT if enabled else MouseTrackingMode.OFF
                )
            elif mode == 1004:
                self.modes.focus_reporting = enabled
            elif mode == 1006:
                self.modes.mouse_sgr = enabled
            elif mode == 2004:
                self.modes.bracketed_paste = enabled
            elif mode == 2026:
                self.modes.synchronized_output = enabled
            elif mode in (47, 1047, 1049):
                self._set_alternate_screen(enabled, save_cursor=(mode == 1049))
        self.revision += 1

    def _set_alternate_screen(self, enabled: bool, *, save_cursor: bool) -> None:
        if enabled == self.modes.alternate_screen:
            return
        if enabled:
            if save_cursor:
                self._saved_primary_cursor = self._snapshot_cursor()
            self._saved_primary_grid = self._grid
            self._grid = [TerminalRow(self.columns) for _ in range(self.rows)]
            self.modes.alternate_screen = True
            self._scroll_top = 0
            self._scroll_bottom = self.rows - 1
            self.cursor_row = 0
            self.cursor_column = 0
            self._wrap_pending = False
        else:
            if self._saved_primary_grid is not None:
                self._grid = self._saved_primary_grid
                self._saved_primary_grid = None
                for row in self._grid:
                    row.resize(self.columns)
                while len(self._grid) < self.rows:
                    self._grid.append(TerminalRow(self.columns))
                del self._grid[self.rows :]
            self.modes.alternate_screen = False
            self._scroll_top = 0
            self._scroll_bottom = self.rows - 1
            if save_cursor and self._saved_primary_cursor is not None:
                self._apply_saved_cursor(self._saved_primary_cursor)
                self._saved_primary_cursor = None
            self.cursor_row = max(0, min(self.rows - 1, self.cursor_row))
            self.cursor_column = max(0, min(self.columns - 1, self.cursor_column))
            self._wrap_pending = False

    def _snapshot_cursor(self) -> _SavedCursor:
        return _SavedCursor(
            row=self.cursor_row,
            column=self.cursor_column,
            style=self.style,
            origin_mode=self.modes.origin_mode,
            auto_wrap=self.modes.auto_wrap,
            wrap_pending=self._wrap_pending,
            charset_g0=self._charset_g0,
            charset_g1=self._charset_g1,
            active_charset=self._active_charset,
        )

    def _apply_saved_cursor(self, saved: _SavedCursor) -> None:
        self.cursor_row = max(0, min(self.rows - 1, saved.row))
        self.cursor_column = max(0, min(self.columns - 1, saved.column))
        self.style = saved.style
        self.modes.origin_mode = saved.origin_mode
        self.modes.auto_wrap = saved.auto_wrap
        self._wrap_pending = saved.wrap_pending
        self._charset_g0 = saved.charset_g0
        self._charset_g1 = saved.charset_g1
        self._active_charset = saved.active_charset

    def _save_cursor(self) -> None:
        self._saved_cursor = self._snapshot_cursor()

    def _restore_cursor(self) -> None:
        if self._saved_cursor is not None:
            self._apply_saved_cursor(self._saved_cursor)

    def _line_feed(self) -> None:
        if self.cursor_row == self._scroll_bottom:
            self._scroll_up(1)
        elif self.cursor_row < self.rows - 1:
            self.cursor_row += 1

    def _reverse_index(self) -> None:
        if self.cursor_row == self._scroll_top:
            self._scroll_down(1)
        elif self.cursor_row > 0:
            self.cursor_row -= 1

    def _scroll_up(self, count: int) -> None:
        top = self._scroll_top
        bottom = self._scroll_bottom
        steps = min(max(1, count), bottom - top + 1)
        fill = self._erase_style()
        record_history = not self.modes.alternate_screen and top == 0 and bottom == self.rows - 1
        for _ in range(steps):
            removed = self._grid.pop(top)
            if record_history:
                self._scrollback.append(removed)
            self._grid.insert(bottom, TerminalRow(self.columns, fill_style=fill))

    def _scroll_down(self, count: int) -> None:
        top = self._scroll_top
        bottom = self._scroll_bottom
        steps = min(max(1, count), bottom - top + 1)
        fill = self._erase_style()
        for _ in range(steps):
            self._grid.pop(bottom)
            self._grid.insert(top, TerminalRow(self.columns, fill_style=fill))

    def _insert_lines(self, count: int) -> None:
        if not (self._scroll_top <= self.cursor_row <= self._scroll_bottom):
            return
        steps = min(max(1, count), self._scroll_bottom - self.cursor_row + 1)
        fill = self._erase_style()
        for _ in range(steps):
            self._grid.pop(self._scroll_bottom)
            self._grid.insert(self.cursor_row, TerminalRow(self.columns, fill_style=fill))

    def _delete_lines(self, count: int) -> None:
        if not (self._scroll_top <= self.cursor_row <= self._scroll_bottom):
            return
        steps = min(max(1, count), self._scroll_bottom - self.cursor_row + 1)
        fill = self._erase_style()
        for _ in range(steps):
            self._grid.pop(self.cursor_row)
            self._grid.insert(self._scroll_bottom, TerminalRow(self.columns, fill_style=fill))

    def _insert_blank_cells(self, count: int) -> None:
        row = self._grid[self.cursor_row]
        steps = min(max(1, count), self.columns - self.cursor_column)
        fill = blank_cell(self._erase_style())
        row.cells[self.cursor_column : self.cursor_column] = [fill] * steps
        del row.cells[self.columns :]
        row.touch()

    def _delete_cells(self, count: int) -> None:
        row = self._grid[self.cursor_row]
        steps = min(max(1, count), self.columns - self.cursor_column)
        fill = blank_cell(self._erase_style())
        del row.cells[self.cursor_column : self.cursor_column + steps]
        row.cells.extend([fill] * steps)
        row.touch()

    def _erase_in_display(self, mode: int) -> None:
        fill = self._erase_style()
        if mode == 0:
            self._grid[self.cursor_row].clear_range(
                self.cursor_column, self.columns, fill_style=fill
            )
            for row_index in range(self.cursor_row + 1, self.rows):
                self._grid[row_index].clear(fill_style=fill)
        elif mode == 1:
            for row_index in range(self.cursor_row):
                self._grid[row_index].clear(fill_style=fill)
            self._grid[self.cursor_row].clear_range(0, self.cursor_column + 1, fill_style=fill)
        elif mode == 2:
            for row in self._grid:
                row.clear(fill_style=fill)
        elif mode == 3:
            self._scrollback.clear()

    def _erase_in_line(self, mode: int) -> None:
        fill = self._erase_style()
        row = self._grid[self.cursor_row]
        if mode == 0:
            row.clear_range(self.cursor_column, self.columns, fill_style=fill)
        elif mode == 1:
            row.clear_range(0, self.cursor_column + 1, fill_style=fill)
        elif mode == 2:
            row.clear(fill_style=fill)
