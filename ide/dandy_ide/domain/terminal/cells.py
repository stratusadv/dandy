from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
import itertools
import unicodedata

_ROW_ID_COUNTER = itertools.count(1)


class ColorKind(StrEnum):
    DEFAULT = 'default'
    ANSI_16 = 'ansi_16'
    ANSI_256 = 'ansi_256'
    RGB = 'rgb'


@dataclass(frozen=True, slots=True)
class TerminalColor:
    kind: ColorKind = ColorKind.DEFAULT
    index: int = 0
    red: int = 0
    green: int = 0
    blue: int = 0


DEFAULT_COLOR = TerminalColor()


def ansi16_color(index: int) -> TerminalColor:
    return TerminalColor(kind=ColorKind.ANSI_16, index=max(0, min(15, index)))


def ansi256_color(index: int) -> TerminalColor:
    clamped = max(0, min(255, index))
    if clamped < 16:
        return TerminalColor(kind=ColorKind.ANSI_16, index=clamped)
    return TerminalColor(kind=ColorKind.ANSI_256, index=clamped)


def rgb_color(red: int, green: int, blue: int) -> TerminalColor:
    return TerminalColor(
        kind=ColorKind.RGB,
        red=max(0, min(255, red)),
        green=max(0, min(255, green)),
        blue=max(0, min(255, blue)),
    )


def xterm_256_to_rgb(index: int) -> tuple[int, int, int]:
    clamped = max(0, min(255, index))
    if clamped < 16:
        fallback = (
            (0, 0, 0),
            (205, 49, 49),
            (13, 188, 121),
            (229, 229, 16),
            (36, 114, 200),
            (188, 63, 188),
            (17, 168, 205),
            (229, 229, 229),
            (102, 102, 102),
            (241, 76, 76),
            (35, 209, 139),
            (245, 245, 67),
            (59, 142, 234),
            (214, 112, 214),
            (41, 184, 219),
            (255, 255, 255),
        )
        return fallback[clamped]
    if clamped < 232:
        cube_index = clamped - 16
        red_level = cube_index // 36
        green_level = (cube_index % 36) // 6
        blue_level = cube_index % 6
        steps = (0, 95, 135, 175, 215, 255)
        return (steps[red_level], steps[green_level], steps[blue_level])
    gray = 8 + (clamped - 232) * 10
    return (gray, gray, gray)


@dataclass(frozen=True, slots=True)
class CellStyle:
    foreground: TerminalColor = DEFAULT_COLOR
    background: TerminalColor = DEFAULT_COLOR
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False
    blink: bool = False
    inverse: bool = False
    hidden: bool = False
    strikethrough: bool = False
    hyperlink: str = ''


DEFAULT_CELL_STYLE = CellStyle()


@dataclass(frozen=True, slots=True)
class TerminalCell:
    character: str = ' '
    style: CellStyle = DEFAULT_CELL_STYLE
    width: int = 1


BLANK_CELL = TerminalCell()
DEFAULT_ASCII_CELLS: dict[str, TerminalCell] = {
    chr(code): TerminalCell(character=chr(code), style=DEFAULT_CELL_STYLE, width=1)
    for code in range(0x20, 0x7F)
}


@lru_cache(maxsize=64)
def ascii_cells_for_style(style: CellStyle) -> dict[str, TerminalCell]:
    if style == DEFAULT_CELL_STYLE:
        return DEFAULT_ASCII_CELLS
    return {
        chr(code): TerminalCell(character=chr(code), style=style, width=1)
        for code in range(0x20, 0x7F)
    }


def blank_cell(style: CellStyle = DEFAULT_CELL_STYLE) -> TerminalCell:
    if style is DEFAULT_CELL_STYLE or style == DEFAULT_CELL_STYLE:
        return BLANK_CELL
    return TerminalCell(character=' ', style=style, width=1)


def character_display_width(character: str) -> int:
    if not character:
        return 0
    code_point = ord(character[0])
    if 0x20 <= code_point < 0x7F:
        return 1
    if code_point < 32 or 0x7F <= code_point < 0xA0:
        return 0
    if unicodedata.combining(character[0]):
        return 0
    category = unicodedata.category(character[0])
    if category in {'Mn', 'Me', 'Cf'}:
        return 0
    east_asian = unicodedata.east_asian_width(character[0])
    if east_asian in {'W', 'F'}:
        return 2
    return 1


class TerminalRow:
    __slots__ = ('cells', 'has_wide', 'is_blank_default', 'revision', 'row_id', 'wrapped')

    def __init__(
        self,
        columns: int,
        *,
        fill_style: CellStyle = DEFAULT_CELL_STYLE,
        wrapped: bool = False,
        revision: int = 1,
    ) -> None:
        fill = blank_cell(fill_style)
        self.cells: list[TerminalCell] = [fill] * max(1, columns)
        self.wrapped: bool = wrapped
        self.revision: int = revision
        self.row_id: int = next(_ROW_ID_COUNTER)
        self.has_wide: bool = False
        self.is_blank_default: bool = fill_style == DEFAULT_CELL_STYLE

    def touch(self) -> None:
        self.is_blank_default = False
        self.revision += 1

    def resize(self, columns: int, *, fill_style: CellStyle = DEFAULT_CELL_STYLE) -> None:
        target = max(1, columns)
        current = len(self.cells)
        if target == current:
            return
        if target > current:
            self.cells.extend([blank_cell(fill_style)] * (target - current))
            if fill_style != DEFAULT_CELL_STYLE:
                self.is_blank_default = False
        else:
            del self.cells[target:]
            if self.cells and self.cells[-1].width == 2:
                self.cells[-1] = blank_cell(self.cells[-1].style)
        self.revision += 1

    def clear(self, *, fill_style: CellStyle = DEFAULT_CELL_STYLE) -> None:
        fill = blank_cell(fill_style)
        self.cells = [fill] * len(self.cells)
        self.wrapped = False
        self.has_wide = False
        self.is_blank_default = fill_style == DEFAULT_CELL_STYLE
        self.revision += 1

    def clear_range(
        self, start_column: int, end_column: int, *, fill_style: CellStyle = DEFAULT_CELL_STYLE
    ) -> None:
        clamped_start = max(0, start_column)
        clamped_end = min(len(self.cells), end_column)
        if clamped_start >= clamped_end:
            return
        fill = blank_cell(fill_style)
        self.cells[clamped_start:clamped_end] = [fill] * (clamped_end - clamped_start)
        if fill_style != DEFAULT_CELL_STYLE:
            self.is_blank_default = False
        elif clamped_start == 0 and clamped_end == len(self.cells):
            self.has_wide = False
            self.is_blank_default = True
        self.revision += 1

    def plain_text(self, *, trim_trailing_spaces: bool = True) -> str:
        if self.is_blank_default:
            return '' if trim_trailing_spaces else ' ' * len(self.cells)
        if not self.has_wide:
            rendered = ''.join(cell.character for cell in self.cells)
            return rendered.rstrip(' ') if trim_trailing_spaces else rendered
        pieces: list[str] = []
        for cell in self.cells:
            if cell.width == 0:
                continue
            pieces.append(cell.character)
        rendered = ''.join(pieces)
        return rendered.rstrip(' ') if trim_trailing_spaces else rendered

    def clone(self) -> 'TerminalRow':
        copied = TerminalRow.__new__(TerminalRow)
        copied.cells = list(self.cells)
        copied.wrapped = self.wrapped
        copied.revision = self.revision
        copied.row_id = next(_ROW_ID_COUNTER)
        copied.has_wide = self.has_wide
        copied.is_blank_default = self.is_blank_default
        return copied
