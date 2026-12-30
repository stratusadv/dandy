from dataclasses import replace
from functools import lru_cache

from dandy_ide.domain.terminal.cells import (
    DEFAULT_CELL_STYLE,
    DEFAULT_COLOR,
    CellStyle,
    TerminalColor,
    ansi16_color,
    ansi256_color,
    rgb_color,
)


def _decode_extended_color(
    params: list[int], index: int, subparams: dict[int, list[int]]
) -> tuple[TerminalColor | None, int]:
    sub = subparams.get(index)
    if sub:
        mode = sub[0]
        if mode == 5 and len(sub) >= 2:
            return ansi256_color(sub[1]), index + 1
        if mode == 2:
            if len(sub) >= 5:
                return rgb_color(sub[2], sub[3], sub[4]), index + 1
            if len(sub) >= 4:
                return rgb_color(sub[1], sub[2], sub[3]), index + 1
        return None, index + 1

    if index + 1 >= len(params):
        return None, index + 1
    mode = params[index + 1]
    if mode == 5 and index + 2 < len(params):
        return ansi256_color(params[index + 2]), index + 3
    if mode == 2 and index + 4 < len(params):
        return rgb_color(params[index + 2], params[index + 3], params[index + 4]), index + 5
    return None, index + 2


@lru_cache(maxsize=512)
def _apply_sgr_plain_cached(style: CellStyle, params: tuple[int, ...]) -> CellStyle:
    return _apply_sgr_uncached(style, list(params), {})


def apply_sgr(style: CellStyle, params: list[int], subparams: dict[int, list[int]]) -> CellStyle:
    if not subparams:
        if (not params or (len(params) == 1 and params[0] == 0)) and not style.hyperlink:
            return DEFAULT_CELL_STYLE
        return _apply_sgr_plain_cached(style, tuple(params))
    return _apply_sgr_uncached(style, params, subparams)


def _apply_sgr_uncached(
    style: CellStyle, params: list[int], subparams: dict[int, list[int]]
) -> CellStyle:
    if not params:
        return (
            DEFAULT_CELL_STYLE
            if not style.hyperlink
            else replace(DEFAULT_CELL_STYLE, hyperlink=style.hyperlink)
        )
    current = style
    index = 0
    total = len(params)
    while index < total:
        code = params[index]
        if code == 0:
            current = (
                DEFAULT_CELL_STYLE
                if not current.hyperlink
                else replace(DEFAULT_CELL_STYLE, hyperlink=current.hyperlink)
            )
        elif code == 1:
            current = replace(current, bold=True)
        elif code == 2:
            current = replace(current, dim=True)
        elif code == 3:
            current = replace(current, italic=True)
        elif code == 4:
            sub = subparams.get(index)
            current = replace(current, underline=not (sub and sub[0] == 0))
        elif code in (5, 6):
            current = replace(current, blink=True)
        elif code == 7:
            current = replace(current, inverse=True)
        elif code == 8:
            current = replace(current, hidden=True)
        elif code == 9:
            current = replace(current, strikethrough=True)
        elif code == 21:
            current = replace(current, underline=True)
        elif code == 22:
            current = replace(current, bold=False, dim=False)
        elif code == 23:
            current = replace(current, italic=False)
        elif code == 24:
            current = replace(current, underline=False)
        elif code == 25:
            current = replace(current, blink=False)
        elif code == 27:
            current = replace(current, inverse=False)
        elif code == 28:
            current = replace(current, hidden=False)
        elif code == 29:
            current = replace(current, strikethrough=False)
        elif 30 <= code <= 37:
            current = replace(current, foreground=ansi16_color(code - 30))
        elif code == 38:
            color, next_index = _decode_extended_color(params, index, subparams)
            if color is not None:
                current = replace(current, foreground=color)
            index = next_index
            continue
        elif code == 39:
            current = replace(current, foreground=DEFAULT_COLOR)
        elif 40 <= code <= 47:
            current = replace(current, background=ansi16_color(code - 40))
        elif code == 48:
            color, next_index = _decode_extended_color(params, index, subparams)
            if color is not None:
                current = replace(current, background=color)
            index = next_index
            continue
        elif code == 49:
            current = replace(current, background=DEFAULT_COLOR)
        elif 90 <= code <= 97:
            current = replace(current, foreground=ansi16_color(8 + (code - 90)))
        elif 100 <= code <= 107:
            current = replace(current, background=ansi16_color(8 + (code - 100)))
        index += 1
    return current
