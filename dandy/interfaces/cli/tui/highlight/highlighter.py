from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING, Callable
from weakref import WeakKeyDictionary

from dandy.interfaces.cli.tui.highlight.patterns import LANGUAGE_PATTERNS

if TYPE_CHECKING:
    import re

    from blessed import Terminal

_TERM_STYLES_CACHE: WeakKeyDictionary[Terminal, dict[str, Callable[[str], str]]] = (
    WeakKeyDictionary()
)
_TERM_STYLES_LOCK = threading.Lock()


def _styles_for_terminal(term: Terminal) -> dict[str, Callable[[str], str]]:
    with _TERM_STYLES_LOCK:
        try:
            cached = _TERM_STYLES_CACHE.get(term)
        except TypeError:
            cached = None
    if cached is not None:
        return cached

    styles: dict[str, Callable[[str], str]] = {
        'comment': term.grey,
        'string': term.green,
        'keyword': term.purple,
        'constant': term.cyan,
        'decorator': term.blue,
        'key': term.cyan,
        'number': term.yellow,
        'tag': term.purple,
    }

    with _TERM_STYLES_LOCK, contextlib.suppress(TypeError):
        _TERM_STYLES_CACHE[term] = styles

    return styles


def _apply_style(style: Callable[[str], str], text: str) -> str:
    if '\n' not in text:
        return style(text)

    return '\n'.join(style(part) if part else '' for part in text.split('\n'))


def _highlight_diff(code_lines: list[str], term: Terminal) -> list[str]:
    rendered: list[str] = []

    for line in code_lines:
        if line.startswith(('+++', '---')):
            rendered.append(term.bold(line))
        elif line.startswith('@@'):
            rendered.append(term.cyan(line))
        elif line.startswith('+'):
            rendered.append(term.green(line))
        elif line.startswith('-'):
            rendered.append(term.red(line))
        else:
            rendered.append(line)

    return rendered


def highlight_code(code_lines: list[str], language: str, term: Terminal) -> list[str]:
    """Return syntax-highlighted lines for a fenced code block.

    Preserves the exact line count and every visible character (only ANSI SGR
    sequences are added), so selecting a code block in the terminal copies
    verbatim code. Unknown or unlabeled languages fall back to plain yellow
    styling.
    """
    if not code_lines:
        return []

    lang = language.strip().lower()

    if lang in {'diff', 'patch'}:
        return _highlight_diff(code_lines, term)

    pattern = LANGUAGE_PATTERNS.get(lang)

    if pattern is None:
        return [term.yellow(line) if line else '' for line in code_lines]

    styles = _styles_for_terminal(term)

    def _replace(match: re.Match[str]) -> str:
        group = match.lastgroup

        if group is None:
            return match.group(0)

        return _apply_style(styles[group], match.group(0))

    return pattern.sub(_replace, '\n'.join(code_lines)).split('\n')
