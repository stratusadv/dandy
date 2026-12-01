from typing import Callable

from blessed import Terminal

PasteDisplay = Callable[[str], str]
BufferSnapshot = tuple[list[str], set[int], int]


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
        self.term = term
        self._paste_display = paste_display or (lambda text: text)
        self._blocks: list[str] = []
        self._paste_blocks: set[int] = set()
        self._cursor = 0

    @property
    def text(self) -> str:
        return ''.join(self._blocks)

    @property
    def blocks(self) -> list[str]:
        return list(self._blocks)

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def is_empty(self) -> bool:
        return not self._blocks

    def __len__(self) -> int:
        return len(self.text)

    def clear(self) -> None:
        self._blocks = []
        self._paste_blocks = set()
        self._cursor = 0

    def snapshot(self) -> BufferSnapshot:
        """Capture the current blocks, paste markers, and cursor position."""
        return (list(self._blocks), set(self._paste_blocks), self._cursor)

    def restore(self, snapshot: BufferSnapshot) -> None:
        """Restore a previously captured buffer snapshot."""
        blocks, paste_blocks, cursor = snapshot
        self._blocks = list(blocks)
        self._paste_blocks = set(paste_blocks)
        self._cursor = cursor

    def replace(self, text: str) -> None:
        """Drop everything and hold `text` as typed input with the cursor at the end.

        The text lands as one block per character (the same granularity typing
        produces), so a recalled or completed line can be edited anywhere in it.
        """
        self.clear()

        for character in text:
            self.insert(character)

    def insert(self, characters: str) -> None:
        """Insert typed characters at the cursor as one new block."""
        if not characters:
            return

        self._blocks.insert(self._cursor, characters)
        self._paste_blocks = {
            position + (1 if position >= self._cursor else 0) for position in self._paste_blocks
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

        self._blocks.insert(self._cursor, characters)
        self._paste_blocks = {
            position + (1 if position >= self._cursor else 0) for position in self._paste_blocks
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

        for _ in range(self._cursor - word_start):
            self._remove(word_start)

        return True

    def kill_to_start(self) -> bool:
        """Remove everything before the cursor."""
        if self._cursor == 0:
            return False

        for _ in range(self._cursor):
            self._remove(0)

        return True

    def kill_to_end(self) -> bool:
        """Remove everything from the cursor to the end of the line."""
        if self._cursor >= len(self._blocks):
            return False

        while self._cursor < len(self._blocks):
            self._remove(self._cursor)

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
        del self._blocks[index]
        self._paste_blocks = {
            position - (1 if position > index else 0)
            for position in self._paste_blocks
            if position != index
        }

        if self._cursor > index:
            self._cursor -= 1

    def display(self) -> str:
        """The line as it renders: paste blocks replaced by their compact indicator."""
        return ''.join(
            self._paste_display(block) if index in self._paste_blocks else block
            for index, block in enumerate(self._blocks)
        )

    def cells_after_cursor(self) -> int:
        """How many cells of the rendered display sit to the right of the cursor."""
        return self.term.length(self.display()) - (self.cursor_column(0))

    def cell_count(self, prefix_cells: int) -> int:
        """The cells the whole line occupies, including the prompt prefix."""
        return prefix_cells + self.term.length(self.display())

    def cursor_column(self, prefix_cells: int) -> int:
        """The cell column the cursor sits in (0 is the first cell of the prefix)."""
        before = ''.join(
            self._paste_display(block) if index in self._paste_blocks else block
            for index, block in enumerate(self._blocks[: self._cursor])
        )

        return prefix_cells + self.term.length(before)

    def cursor_position(self, prefix_cells: int, width: int) -> tuple[int, int]:
        """Where the cursor lands inside the rendered block: (visual row, 1-based column).

        The column is the 1-based cell the cursor sits *in* — the cell the next
        typed character prints into, which is also what `CSI G` addresses. The
        zone paints each visual row as its own write, so a character past a
        full row starts the next row (eager wrap) and the cursor follows the
        same math. The one exception is a cursor at the very end of a text that
        fills the row exactly: the caret rests on that row's last cell (like a
        real terminal's pending wrap) until the next character actually opens
        the next row.
        """
        column = self.cursor_column(prefix_cells)

        if width <= 0:
            return 0, column + 1

        if column > 0 and column % width == 0 and column == self.cell_count(prefix_cells):
            return column // width - 1, width

        return column // width, column % width + 1

    def visual_line_count(self, prefix_cells: int, width: int) -> int:
        if width <= 0:
            return 1

        return max(1, -(-self.cell_count(prefix_cells) // width))

    def move_to_row(self, row: int, prefix_cells: int, width: int) -> bool:
        """Move the cursor to the block boundary closest to `row`'s right edge.

        Used by the up and down arrows to travel across the wrapped visual rows
        of a single input line. The boundary chosen is the last one whose column
        is not past the target row's last cell, so an edit point never jumps
        onto the next row. False when the cursor is already on that row.
        """
        if width <= 0:
            return False

        target_column = row * width + width - 1
        current_column = self.cursor_column(prefix_cells)

        if current_column // width == row:
            return False

        candidates = [
            boundary
            for boundary in range(len(self._blocks) + 1)
            if self._column_at(prefix_cells, boundary) <= target_column
        ]

        if not candidates:
            self._cursor = 0

            return True

        self._cursor = candidates[-1]

        return True

    def _column_at(self, prefix_cells: int, boundary: int) -> int:
        before = ''.join(
            self._paste_display(block) if index in self._paste_blocks else block
            for index, block in enumerate(self._blocks[:boundary])
        )

        return prefix_cells + self.term.length(before)
