from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
import re

from dandy_ide.domain.animation import SmoothScroll
from dandy_ide.domain.markdown.nodes import HeadingBlock, InlineSpan, MarkdownBlock

MARKDOWN_VIEW_READ = 'read'
MARKDOWN_VIEW_SOURCE = 'source'
MARKDOWN_VIEW_MODES = (MARKDOWN_VIEW_READ, MARKDOWN_VIEW_SOURCE)
MARKDOWN_EXTENSIONS = frozenset({'.md', '.markdown', '.mdx', '.pmd'})

_CHECKBOX_LINE_RE = re.compile(r'^([ \t]*[-*+][ \t]+\[)([ xX])(\][ \t]+.*)$')


def is_markdown_path(path: str | None) -> bool:
    if not path:
        return False
    return Path(path).suffix.lower() in MARKDOWN_EXTENSIONS


def spans_plain_text(spans: Sequence[InlineSpan]) -> str:
    return ''.join(span.text for span in spans).strip()


@dataclass(frozen=True)
class MarkdownOutlineItem:
    block_index: int
    level: int
    title: str
    start_line: int


def extract_markdown_outline(blocks: Sequence[MarkdownBlock]) -> tuple[MarkdownOutlineItem, ...]:
    items: list[MarkdownOutlineItem] = []
    for index, block in enumerate(blocks):
        if isinstance(block, HeadingBlock):
            title = spans_plain_text(block.spans) or f'Heading {block.level}'
            items.append(
                MarkdownOutlineItem(
                    block_index=index, level=block.level, title=title, start_line=block.start_line
                )
            )
    return tuple(items)


def find_block_index_for_line(blocks: Sequence[MarkdownBlock], line_index: int) -> int:
    if not blocks:
        return 0
    clamped = max(0, line_index)
    last_before = 0
    for index, block in enumerate(blocks):
        if block.start_line <= clamped <= block.end_line:
            return index
        if block.start_line <= clamped:
            last_before = index
    return last_before


def toggle_checkbox_at_line(lines: Sequence[str], line_index: int) -> tuple[str, ...] | None:
    if line_index < 0 or line_index >= len(lines):
        return None
    line = lines[line_index]
    match = _CHECKBOX_LINE_RE.match(line)
    if match is None:
        return None
    next_mark = ' ' if match.group(2).lower() == 'x' else 'x'
    updated = list(lines)
    updated[line_index] = f'{match.group(1)}{next_mark}{match.group(3)}'
    return tuple(updated)


class MarkdownReaderState:
    def __init__(self) -> None:
        self.view_mode: str = MARKDOWN_VIEW_READ
        self._scroll = SmoothScroll()
        self.max_scroll: float = 0.0
        self.outline_open: bool = True
        self.top_visible_line: int = 0
        self.pending_scroll_to_line: int | None = None
        self.return_to_read_on_exit: bool = False
        self.diagram_source_keys: set[str] = set()

    @property
    def scroll_offset(self) -> float:
        return self._scroll.current

    @property
    def target_scroll_offset(self) -> float:
        return self._scroll.target

    @property
    def is_animating(self) -> bool:
        return self._scroll.is_animating

    def set_view_mode(self, mode: str) -> str:
        normalized = mode.strip().lower()
        if normalized in MARKDOWN_VIEW_MODES:
            self.view_mode = normalized
        return self.view_mode

    def toggle_view_mode(self) -> str:
        next_mode = (
            MARKDOWN_VIEW_SOURCE if self.view_mode == MARKDOWN_VIEW_READ else MARKDOWN_VIEW_READ
        )
        return self.set_view_mode(next_mode)

    def toggle_outline(self) -> bool:
        self.outline_open = not self.outline_open
        return self.outline_open

    def toggle_diagram_source(self, diagram_key: str) -> bool:
        if diagram_key in self.diagram_source_keys:
            self.diagram_source_keys.remove(diagram_key)
            return False
        self.diagram_source_keys.add(diagram_key)
        return True

    def clamp_scroll(self, max_scroll: float) -> None:
        self.max_scroll = max(0.0, float(max_scroll))
        self._scroll.clamp_max(self.max_scroll)

    def scroll_by(self, delta: float, *, animated: bool = True) -> None:
        self._scroll.scroll_by(delta, max_scroll=self.max_scroll, animated=animated)

    def jump_to(self, offset: float, *, animated: bool = True) -> None:
        clamped = max(0.0, min(self.max_scroll, float(offset)))
        if animated:
            self._scroll.scroll_to(clamped, max_scroll=self.max_scroll, animated=True)
        else:
            self._scroll.snap(clamped)

    def tick(self, dt: float, *, animated: bool = True) -> None:
        self._scroll.tick(dt, animated=animated)

    def reset_for_file(self, *, preserve_mode: bool = True) -> None:
        if not preserve_mode:
            self.view_mode = MARKDOWN_VIEW_READ
        self._scroll.snap(0.0)
        self.max_scroll = 0.0
        self.top_visible_line = 0
        self.pending_scroll_to_line = None
        self.return_to_read_on_exit = False
        self.diagram_source_keys.clear()
