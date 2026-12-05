from typing import Callable

from blessed import Terminal

PasteDisplay = Callable[[str], str]


class InputBuffer:
    """One editable input line: its text, its blocks, and where the cursor sits.

    The text is a list of blocks: every typed character is its own block and a
    bracketed paste is a single whole block, so editing always treats a paste as
    one unit (it renders as one compact indicator, and insert, backspace,
    delete, the arrows, and the word jumps move across the whole chunk at
    once).

    The cursor is a boundary *between* blocks (0 is before the first block,
    ``len(blocks)`` after the last), never an offset inside one, so a paste can
    never be half-edited and a typed character can be inserted anywhere in the
    line. Column geometry is derived from the same ``term.length`` measurement
    the rest of the TUI uses for wrapping and suggestion suppression.
    """

    def __init__(self, term: Terminal, paste_display: PasteDisplay | None = None) -> None:
        self.term: Terminal = term
        self._paste_display: PasteDisplay = paste_display or (lambda text: text)
        self._blocks: list[str] = []
        self._paste_blocks: set[int] = set()
        self._cursor: int = 0

    @property
    def text(self) -> str:
        return ''.join(self._blocks)

    @property
    def blocks(self) -> list[str]:
        return list(self._blocks)

    @property
    def block_count(self) -> int:
        return len(self._blocks)

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def is_empty(self) -> bool:
        return not self._blocks

    def __len__(self) -> int:
        return sum(len(block) for block in self._blocks)

    def clear(self) -> None:
        self._blocks = []
        self._paste_blocks = set()
        self._cursor = 0

    def replace(self, text: str) -> None:
        """Drop everything and hold `text` as typed input with the cursor at the end.

        The text lands as one block per character (the same granularity typing
        produces), so a recalled or completed line can be edited anywhere in it.
        """
        self._blocks = list(text)
        self._paste_blocks = set()
        self._cursor = len(self._blocks)

    def insert(self, characters: str) -> None:
        """Insert typed characters at the cursor as one new block."""
        if not characters:
            return

        if self._cursor == len(self._blocks):
            self._blocks.append(characters)
        else:
            self._blocks.insert(self._cursor, characters)
            if self._paste_blocks:
                self._paste_blocks = {
                    position + (1 if position >= self._cursor else 0)
                    for position in self._paste_blocks
                }

        self._cursor += 1

    def insert_paste(self, characters: str) -> None:
        """Insert a pasted chunk at the cursor, extending a paste it touches.

        A paste landing directly before or after an existing paste block joins it
        rather than becoming a second block, so a chunked or multi-part paste
        stays one unit the arrow keys and backspace cross in a single move.
        """
        if not characters:
            return

        if self._cursor > 0 and self._cursor - 1 in self._paste_blocks:
            self._blocks[self._cursor - 1] += characters

            return

        if self._cursor < len(self._blocks) and self._cursor in self._paste_blocks:
            self._blocks[self._cursor] = characters + self._blocks[self._cursor]

            return

        if self._cursor == len(self._blocks):
            self._blocks.append(characters)
        else:
            self._blocks.insert(self._cursor, characters)
            if self._paste_blocks:
                self._paste_blocks = {
                    position + (1 if position >= self._cursor else 0)
                    for position in self._paste_blocks
                }

        self._paste_blocks.add(self._cursor)
        self._cursor += 1

    def backspace(self) -> bool:
        """Remove the block before the cursor; False when the cursor is at the start."""
        if self._cursor == 0:
            return False

        self._remove(self._cursor - 1)

        return True

    def delete(self) -> bool:
        """Remove the block at the cursor; False when the cursor is at the end."""
        if self._cursor >= len(self._blocks):
            return False

        self._remove(self._cursor)

        return True

    def move_left(self) -> bool:
        if self._cursor == 0:
            return False

        self._cursor -= 1

        return True

    def move_right(self) -> bool:
        if self._cursor >= len(self._blocks):
            return False

        self._cursor += 1

        return True

    def move_word_left(self) -> bool:
        """Jump to the start of the word before the cursor; a paste is one word."""
        if self._cursor == 0:
            return False

        self._cursor = self._word_start_left()

        return True

    def move_word_right(self) -> bool:
        """Jump to the end of the word after the cursor; a paste is one word."""
        if self._cursor >= len(self._blocks):
            return False

        position = self._cursor

        while position < len(self._blocks) and self._is_whitespace_block(position):
            position += 1

        while position < len(self._blocks) and not self._is_whitespace_block(position):
            position += 1

        self._cursor = position

        return True

    def delete_word_left(self) -> bool:
        """Remove the word before the cursor and the whitespace between them."""
        if self._cursor == 0:
            return False

        word_start = self._word_start_left()
        self._remove_range(word_start, self._cursor)

        return True

    def kill_to_start(self) -> bool:
        """Remove everything before the cursor."""
        if self._cursor == 0:
            return False

        self._remove_range(0, self._cursor)

        return True

    def kill_to_end(self) -> bool:
        """Remove everything from the cursor to the end of the line."""
        if self._cursor >= len(self._blocks):
            return False

        self._remove_range(self._cursor, len(self._blocks))

        return True

    def _word_start_left(self) -> int:
        position = self._cursor

        while position > 0 and self._is_whitespace_block(position - 1):
            position -= 1

        while position > 0 and not self._is_whitespace_block(position - 1):
            position -= 1

        return position

    def _is_whitespace_block(self, index: int) -> bool:
        return index not in self._paste_blocks and not self._blocks[index].strip()

    def home(self) -> None:
        self._cursor = 0

    def end(self) -> None:
        self._cursor = len(self._blocks)

    def _remove(self, index: int) -> None:
        self._remove_range(index, index + 1)

    def _remove_range(self, start: int, end: int) -> None:
        count = end - start
        if count <= 0:
            return

        del self._blocks[start:end]

        if self._paste_blocks:
            self._paste_blocks = {
                position - count if position >= end else position
                for position in self._paste_blocks
                if position < start or position >= end
            }

        if self._cursor >= end:
            self._cursor -= count
        elif self._cursor > start:
            self._cursor = start

    def display(self) -> str:
        """The line as it renders: paste blocks replaced by their compact indicator."""
        if not self._paste_blocks:
            return ''.join(self._blocks)

        return ''.join(
            self._paste_display(block) if index in self._paste_blocks else block
            for index, block in enumerate(self._blocks)
        )

    def _display_before(self, boundary: int) -> str:
        if not self._paste_blocks:
            return ''.join(self._blocks[:boundary])

        return ''.join(
            self._paste_display(block) if index in self._paste_blocks else block
            for index, block in enumerate(self._blocks[:boundary])
        )

    def cell_count(self, prefix_cells: int) -> int:
        """The cells the whole line occupies, including the prompt prefix."""
        return prefix_cells + self.term.length(self.display())

    def _column_at(self, prefix_cells: int, boundary: int) -> int:
        return prefix_cells + self.term.length(self._display_before(boundary))

    def cursor_column(self, prefix_cells: int) -> int:
        """The cell column the cursor sits in (0 is the first cell of the prefix)."""
        return self._column_at(prefix_cells, self._cursor)

    def _cursor_position_at(
        self, boundary: int, prefix_cells: int, width: int, full_segments: list[str] | None = None
    ) -> tuple[int, int]:
        if full_segments is None:
            displayed = self.display()
            if '\n' not in displayed:
                column = self._column_at(prefix_cells, boundary)

                if width <= 0:
                    return 0, column + 1

                if column > 0 and column % width == 0 and column == self.cell_count(prefix_cells):
                    return column // width - 1, width

                return column // width, column % width + 1

            full_segments = displayed.split('\n')

        before_segments = self._display_before(boundary).split('\n')
        segment_index = len(before_segments) - 1
        before_col = (prefix_cells if segment_index == 0 else 0) + self.term.length(
            before_segments[-1]
        )

        if width <= 0:
            return segment_index, before_col + 1

        prior_rows = sum(
            max(1, -(-((prefix_cells if index == 0 else 0) + self.term.length(seg)) // width))
            for index, seg in enumerate(before_segments[:-1])
        )
        full_seg_cells = (prefix_cells if segment_index == 0 else 0) + self.term.length(
            full_segments[segment_index]
        )

        if before_col > 0 and before_col % width == 0 and before_col == full_seg_cells:
            return prior_rows + before_col // width - 1, width

        return prior_rows + before_col // width, before_col % width + 1

    def cursor_position(self, prefix_cells: int, width: int) -> tuple[int, int]:
        """Where the cursor lands inside the rendered block: (visual row, 1-based column).

        The column is the 1-based cell the cursor sits *in* — the cell the next
        typed character prints into, which is also what `CSI G` addresses. A
        character past a full row wraps onto the next row, and the cursor
        follows the same math. The one exception is a cursor at the very end of
        text that fills the row exactly: the caret rests on that row's last cell
        (matching a real terminal's pending wrap) until the next character
        actually opens the next row.
        """
        return self._cursor_position_at(self._cursor, prefix_cells, width)

    def visual_line_count(self, prefix_cells: int, width: int) -> int:
        displayed = self.display()
        if '\n' not in displayed:
            if width <= 0:
                return 1

            return max(1, -(-self.cell_count(prefix_cells) // width))

        segments = displayed.split('\n')
        if width <= 0:
            return len(segments)

        return sum(
            max(1, -(-((prefix_cells if index == 0 else 0) + self.term.length(seg)) // width))
            for index, seg in enumerate(segments)
        )

    def move_to_row(self, row: int, prefix_cells: int, width: int) -> bool:  # noqa: PLR0912
        """Move the cursor to the block boundary closest to `row`'s right edge.

        Used by the up and down arrows to travel across the wrapped visual rows
        of a single input line (or physical lines of a recalled multi-line
        entry). The boundary chosen is the last one whose column is not past the
        target row's last cell, so an edit point never jumps onto the next row.
        False when the cursor is already on that row.
        """
        if width <= 0:
            return False

        displayed = self.display()
        if '\n' in displayed:
            full_segments = displayed.split('\n')
            current_row, _ = self._cursor_position_at(
                self._cursor, prefix_cells, width, full_segments=full_segments
            )

            if current_row == row:
                return False

            low_index = 0
            high_index = len(self._blocks)

            while low_index < high_index:
                mid_index = (low_index + high_index + 1) // 2
                mid_row, _ = self._cursor_position_at(
                    mid_index, prefix_cells, width, full_segments=full_segments
                )
                if mid_row <= row:
                    low_index = mid_index
                else:
                    high_index = mid_index - 1

            self._cursor = low_index

            return True

        target_column = row * width + width - 1
        current_column = self.cursor_column(prefix_cells)

        if current_column // width == row:
            return False

        if prefix_cells > target_column:
            chosen = 0
        elif not self._paste_blocks and all(
            len(block) == 1 and ' ' <= block <= '~' for block in self._blocks
        ):
            chosen = min(len(self._blocks), target_column - prefix_cells)
        else:
            # measured: binary search keeps exact grapheme-cluster widths via
            # `term.length` (ZWJ emoji, variation selectors) at O(log N)
            # measurements instead of O(N) per-block scans.
            low_index = 0
            high_index = len(self._blocks)

            while low_index < high_index:
                mid_index = (low_index + high_index + 1) // 2
                if self._column_at(prefix_cells, mid_index) <= target_column:
                    low_index = mid_index
                else:
                    high_index = mid_index - 1

            chosen = low_index

        self._cursor = chosen

        return True
