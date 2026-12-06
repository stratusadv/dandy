class MiniScreen:
    """A minimal VT emulator for asserting what a Tui write sequence shows on screen.

    Supports the sequences the Tui emits: printable text, CR, LF (with scroll,
    returning to the left margin as real terminals do),
    CSI K (clear to end of line), CSI A/B/C/D (relative cursor movement),
    CSI G (column absolute), CSI d (line absolute), CSI r (the DECSTBM scroll
    region), CSI s/u (save/restore cursor), and CSI m (SGR, ignored). With a
    scroll region set, region-relative semantics apply the way xterm does
    without DECOM: vertical movement and scrolling stay inside the region
    while absolute line addressing still reaches the whole screen.
    A full line wraps on the next character or line
    break (delayed wrap, like xterm). Other CSI sequences (device status
    queries, mode reports) are consumed and ignored, matching a real terminal,
    as are DCS/OSC/SOS/PM string sequences (blessed emits kitty-keyboard and
    color queries on startup, and a real terminal never prints their
    payloads).
    `char_widths` maps characters to rendered column widths, so tests can
    simulate a terminal whose font renders a character (e.g. the prompt
    bullet) wider or narrower than the Tui's own measurement.
    """

    def __init__(
        self, width: int = 80, height: int = 24, char_widths: dict[str, int] | None = None
    ) -> None:
        self.width = width
        self.height = height
        self.char_widths = char_widths or {}
        self.lines = [[' '] * width for _ in range(height)]
        self.row = 0
        self.col = 0
        # provider-documented: DECSTBM scroll region, 0-based and inclusive; a
        # normal screen scrolls as a whole, so the region starts as the full screen.
        self.region_top = 0
        self.region_bottom = height - 1
        self._saved: tuple[int, int] | None = None

    def feed(self, data: str) -> None:
        index = 0
        size = len(data)

        while index < size:
            char = data[index]

            if char == '\x1b' and data.startswith('\x1b[', index):
                index = self._feed_csi(data, index + 2)
            elif char == '\x1b' and data[index + 1] in 'P]^X':
                index = self._feed_string(data, index)
            elif char == '\r':
                self.col = 0
                index += 1
            elif char == '\n':
                self._line_feed()
                index += 1
            else:
                self._put(char)
                index += 1

    def _feed_string(self, data: str, index: int) -> int:
        terminator = data.find('\x1b\\', index + 2)

        if data[index + 1] == ']':
            bell = data.find('\x07', index + 2)

            if bell != -1 and (terminator == -1 or bell < terminator):
                return bell + 1

        return len(data) if terminator == -1 else terminator + 2

    def _feed_csi(self, data: str, index: int) -> int:
        final_index = index

        while final_index < len(data) and not '\x40' <= data[final_index] <= '\x7e':
            final_index += 1

        if final_index >= len(data):
            return len(data)

        params = data[index:final_index]
        final = data[final_index]
        digits = ''.join(char for char in params if char.isdigit())
        amount = int(digits) if digits else 1
        values = [int(part) for part in params.split(';') if part.isdigit()]

        if final == 'K':
            for column in range(self.col, self.width):
                self.lines[self.row][column] = ' '
        elif final == 'J':
            self._clear_display(amount)
        elif final == 'A':
            floor = self.region_top if self.row >= self.region_top else 0
            self.row = max(floor, self.row - amount)
        elif final == 'B':
            self.row = min(self.height - 1, self.row + amount)
        elif final == 'C':
            self.col = min(self.width - 1, self.col + amount)
        elif final == 'D':
            self.col = max(0, self.col - amount)
        elif final in 'Hf':
            self.row = min(self.height - 1, (values[0] if values else 1) - 1)
            self.col = min(self.width - 1, (values[1] if len(values) > 1 else 1) - 1)
        elif final == 'd':
            self.row = min(self.height - 1, amount - 1)
        elif final == 'G':
            self.col = min(self.width - 1, amount - 1)
        elif final == 'r':
            self._set_region(values)
        elif final == 's':
            self._saved = (self.row, self.col)
        elif final == 'u' and self._saved is not None:
            self.row, self.col = self._saved

        return final_index + 1

    def _set_region(self, values: list[int]) -> None:
        if not values:
            self.region_top = 0
            self.region_bottom = self.height - 1
        elif len(values) == 1:
            self.region_top = 0
            self.region_bottom = min(self.height - 1, values[0] - 1)
        else:
            self.region_top = min(self.height - 1, values[0] - 1)
            self.region_bottom = min(self.height - 1, values[1] - 1)

        # provider-documented: setting a DECSTBM region homes the cursor.
        self.row = 0
        self.col = 0

    def _clear_display(self, amount: int) -> None:
        if amount == 2:
            rows = range(self.height)
        elif amount == 0:
            rows = list(range(self.row + 1))
        else:
            rows = list(range(self.row))

        for row in rows:
            self.lines[row] = [' '] * self.width

    def _put(self, char: str) -> None:
        if self.col >= self.width:
            # provider-documented: pending-wrap mode -- once the line is full
            # the cursor moves down exactly once, whether the next event is a
            # character or a line break.
            self._line_feed()

        width = self.char_widths.get(char, 1)

        self.lines[self.row][self.col] = char

        for offset in range(1, width):
            if self.col + offset < self.width:
                self.lines[self.row][self.col + offset] = ' '

        self.col += width

    def _line_feed(self) -> None:
        if self.row > self.region_bottom:
            # provider-documented: below a DECSTBM region a line feed or a
            # wrap just moves down, never scrolling the region above.
            self.row = min(self.height - 1, self.row + 1)
            self.col = 0

            return

        if self.row < self.region_bottom:
            self.row += 1
            self.col = 0

            return

        # provider-documented: at the region's bottom row the screen scrolls
        # the region by one line (the row above the region, if any, is never
        # touched) and the cursor stays on the region's bottom row.
        if self.region_bottom > self.region_top:
            del self.lines[self.region_top]
            self.lines.insert(self.region_bottom, [' '] * self.width)
        else:
            # provider-documented: a one-line region just erases it.
            self.lines[self.region_top] = [' '] * self.width

        self.row = self.region_bottom
        self.col = 0

    def line(self, row: int) -> str:
        return ''.join(self.lines[row]).rstrip()

    def row_starting_with(self, text: str) -> int:
        for row in range(self.height):
            if self.line(row).startswith(text):
                return row

        message = f'no line starts with {text!r}'
        raise ValueError(message)

    def text(self) -> str:
        return '\n'.join(self.line(row) for row in range(self.height)).rstrip('\n')


class ScreenStdout:
    """A stdout stand-in that feeds every write into a MiniScreen."""

    def __init__(self, screen: MiniScreen) -> None:
        self.screen = screen

    def write(self, data: str) -> int:
        self.screen.feed(data)
        return len(data)

    def flush(self) -> None:
        pass
