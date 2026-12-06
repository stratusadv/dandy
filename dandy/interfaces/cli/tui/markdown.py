from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from dandy.interfaces.cli.tui.highlight import highlight_code
from dandy.interfaces.cli.tui.text import linkify_file_paths

if TYPE_CHECKING:
    from blessed import Terminal


class MarkdownRenderer:
    """Render common markdown constructs into terminal-styled text.

    A tiny, dependency-free renderer for the CLI's final-answer output. It
    styles headings, inline emphasis, fenced code blocks, lists, blockquotes,
    horizontal rules, and pipe tables on top of the ``blessed`` Terminal the
    CLI already uses, so no extra library is required.
    """

    _FENCE_PATTERN = re.compile(r'^(?P<fence>`{3,}|~{3,})\s*(?P<lang>[\w+#.-]*)\s*$')
    _HEADING_PATTERN = re.compile(r'^(?P<hashes>#{1,6})\s+(?P<text>.*)$')
    _HR_PATTERN = re.compile(r'^\s*+(?P<marker>[-*_])\s*+(?:(?P=marker)\s*+){2,}$')
    _LIST_ITEM_PATTERN = re.compile(r'^\s*(?P<marker>[-*+]|\d+\.)\s+(?P<text>.*)$')
    _TABLE_DELIMITER_PATTERN = re.compile(
        r'^\s*+\|?\s*+:?-{3,}:?\s*+(?:\|\s*+:?-{3,}:?\s*+)*+\|?\s*+$'
    )
    _NUMERIC_PATTERN = re.compile(r'^\s*[-+]?\d[\d,.]*\s*$')
    _INLINE_ESCAPE_PATTERN = re.compile(r'\\([\\`*_{}\[\]()#+\-.!>|])')
    _INLINE_PATTERN = re.compile(
        r'(?P<code>`[^`\n]++`)'
        r'|(?P<bold>\*\*(?:[^*\n]++|\*(?!\*))++\*\*)'
        r'|(?P<strike>~~(?:[^~\n]++|~(?!~))++~~)'
        r'|(?P<image>!\[[^\]\n]*+\]\([^)\n]++\))'
        r'|(?P<link>\[[^\]\n]*+\]\([^)\n]++\))'
        r'|(?P<italic>(?<!\w)[*_](?![*_\s])[^*_\n]++[*_])(?!\w)'
        r'|(?P<html></?[a-zA-Z][^>]*+>)'
    )
    _HTML_TAGS: dict[str, str] = {
        '<br>': ' ',
        '<br/>': ' ',
        '<br />': ' ',
        '<p>': '',
        '</p>': '\n\n',
        '<hr>': '',
    }

    def __init__(self, term: Terminal, width: int | None = None) -> None:
        self.term: Terminal = term
        self._width: int | None = width
        self._active_width: int | None = None

    @property
    def width(self) -> int:
        if self._active_width is not None:
            return self._active_width

        return self._width if self._width is not None else self.term.width

    @classmethod
    def _looks_numeric(cls, text: str) -> bool:
        return cls._NUMERIC_PATTERN.match(text) is not None

    def render(self, markdown: str, expand_table_column: int | None = None) -> str:
        if not markdown:
            return ''

        self._active_width = self._width if self._width is not None else self.term.width
        try:
            rendered = self._render_blocks(
                markdown.split('\n'), expand_table_column=expand_table_column
            )
        finally:
            self._active_width = None

        return '\n\n'.join(part for part in rendered if part)

    def _render_blocks(self, lines: list[str], expand_table_column: int | None = None) -> list[str]:
        rendered: list[str] = []
        index = 0

        while index < len(lines):
            stripped = lines[index].strip()

            if not stripped:
                index += 1
                continue

            block = self._block_from_lines(lines, index)

            if block is not None:
                kind, data, index = block
                rendered.append(
                    self._render_block(kind, data, expand_table_column=expand_table_column)
                )
                continue

            paragraph_lines: list[str] = [stripped]
            index += 1

            while index < len(lines) and lines[index].strip():
                if self._starts_block(lines, index):
                    break

                paragraph_lines.append(lines[index].strip())
                index += 1

            rendered.append(self._render_paragraph(' '.join(paragraph_lines)))

        return rendered

    def _starts_block(self, lines: list[str], index: int) -> bool:
        stripped = lines[index].strip()

        return (
            self._FENCE_PATTERN.match(stripped) is not None
            or self._HEADING_PATTERN.match(stripped) is not None
            or self._HR_PATTERN.match(stripped) is not None
            or stripped.startswith('>')
            or self._LIST_ITEM_PATTERN.match(lines[index]) is not None
            or self._table_start(lines, index)
        )

    def _block_from_lines(self, lines: list[str], index: int) -> tuple[str, object, int] | None:
        parsers = (
            ('code', self._parse_code_block),
            ('heading', self._parse_heading),
            ('hr', self._parse_horizontal_rule),
            ('quote', self._parse_blockquote),
            ('list', self._parse_list),
            ('table', self._parse_table),
        )

        for kind, parser in parsers:
            parsed = parser(lines, index)

            if parsed is not None:
                data, next_index = parsed
                return (kind, data, next_index)

        return None

    def _parse_code_block(
        self, lines: list[str], index: int
    ) -> tuple[tuple[str, list[str]], int] | None:
        match = self._FENCE_PATTERN.match(lines[index].strip())

        if match is None:
            return None

        fence = match.group('fence')
        language = match.group('lang')
        closing_fence = re.compile(rf'^{re.escape(fence[0])}{{{len(fence)},}}$')
        code_lines: list[str] = []
        cursor = index + 1

        while cursor < len(lines) and closing_fence.match(lines[cursor].strip()) is None:
            code_lines.append(lines[cursor])
            cursor += 1

        return (language, code_lines), cursor + 1

    def _parse_heading(self, lines: list[str], index: int) -> tuple[tuple[int, str], int] | None:
        match = self._HEADING_PATTERN.match(lines[index].strip())

        if match is None:
            return None

        level = len(match.group('hashes'))
        return (level, match.group('text').strip()), index + 1

    def _parse_horizontal_rule(self, lines: list[str], index: int) -> tuple[None, int] | None:
        if self._HR_PATTERN.match(lines[index].strip()) is None:
            return None

        return None, index + 1

    def _parse_blockquote(self, lines: list[str], index: int) -> tuple[list[str], int] | None:
        if not lines[index].strip().startswith('>'):
            return None

        quote_lines: list[str] = []

        while index < len(lines) and lines[index].strip().startswith('>'):
            quote_lines.append(lines[index].lstrip()[1:].strip())
            index += 1

        return quote_lines, index

    def _parse_list(
        self, lines: list[str], index: int
    ) -> tuple[list[tuple[int, str, str]], int] | None:
        if self._LIST_ITEM_PATTERN.match(lines[index]) is None:
            return None

        items: list[tuple[int, str, str]] = []

        while index < len(lines):
            item_match = self._LIST_ITEM_PATTERN.match(lines[index])

            if item_match is None:
                break

            indent = len(lines[index]) - len(lines[index].lstrip())
            marker = item_match.group('marker')
            items.append((indent, marker, item_match.group('text').strip()))
            index += 1

        return items, index

    def _parse_table(
        self, lines: list[str], index: int
    ) -> tuple[tuple[list[str], list[list[str]]], int] | None:
        if not self._table_start(lines, index):
            return None

        header_cells = self._split_table_row(lines[index].strip())
        cursor = index + 2
        body_rows: list[list[str]] = []

        while cursor < len(lines) and lines[cursor].strip() and '|' in lines[cursor]:
            body_rows.append(self._split_table_row(lines[cursor]))
            cursor += 1

        return (header_cells, body_rows), cursor

    def _render_block(self, kind: str, data: object, expand_table_column: int | None = None) -> str:
        if kind == 'code':
            language, code_lines = cast('tuple[str, list[str]]', data)
            rendered = self._render_code_block(language, code_lines)
        elif kind == 'heading':
            level, text = cast('tuple[int, str]', data)
            rendered = self._render_heading(level, text)
        elif kind == 'hr':
            rendered = self._render_horizontal_rule()
        elif kind == 'quote':
            rendered = self._render_blockquote(cast('list[str]', data))
        elif kind == 'list':
            rendered = self._render_list(cast('list[tuple[int, str, str]]', data))
        elif kind == 'table':
            header_cells, body_rows = cast('tuple[list[str], list[list[str]]]', data)
            rendered = self._render_table(
                header_cells, body_rows, expand_column=expand_table_column
            )
        else:
            rendered = ''

        return rendered

    def _table_start(self, lines: list[str], index: int) -> bool:
        if index + 1 >= len(lines):
            return False

        header = lines[index].strip()
        delimiter = lines[index + 1].strip()

        return (
            '|' in header
            and '|' in delimiter
            and self._TABLE_DELIMITER_PATTERN.match(delimiter) is not None
        )

    @staticmethod
    def _split_table_row(row: str) -> list[str]:
        stripped = row.strip().removeprefix('|').removesuffix('|')
        return [cell.strip() for cell in stripped.split('|')]

    def _render_code_block(self, language: str, code_lines: list[str]) -> str:
        term = self.term
        width = self.width

        if language:
            label = f' {language} '
            trailing = max(0, width - 3 - len(label))
            top = f'{term.grey("───")}{term.cyan(label)}{term.grey("─" * trailing)}'
        else:
            top = term.grey('─' * width)

        rendered = [top]
        rendered.extend(highlight_code(code_lines, language, term))
        rendered.append(term.grey('─' * width))

        return '\n'.join(rendered)

    def _render_heading(self, level: int, text: str) -> str:
        term = self.term
        styled = self._apply_inline(text)

        if level == 1:
            return f'{term.bold_cyan(styled)}\n{term.cyan("─" * self.width)}'

        if level == 2:
            return f'{term.bold_blue(styled)}\n{term.blue("─" * self.width)}'

        if level == 3:
            return term.bold_purple(styled)

        return term.bold(styled)

    def _render_horizontal_rule(self) -> str:
        return self.term.bold_grey('─' * self.width)

    def _render_blockquote(self, quote_lines: list[str]) -> str:
        styled = self._apply_inline(' '.join(quote_lines))
        wrapped = self.term.wrap(styled, width=max(1, self.width - 2))

        if not wrapped:
            return ''

        bar = self.term.cyan('│ ')
        return '\n'.join(f'{bar}{line}' for line in wrapped)

    def _render_paragraph(self, text: str) -> str:
        styled = self._apply_inline(text)
        return '\n'.join(self.term.wrap(styled, width=max(1, self.width)))

    def _render_list(self, items: list[tuple[int, str, str]]) -> str:
        rendered: list[str] = []

        for indent, marker, text in items:
            ordered = marker.endswith('.')
            bullet = marker if ordered else self._bullet_for(marker)
            bullet_styled = self.term.cyan(f'{bullet} ')
            indent_width = min(indent, self.width // 2)
            prefix = ' ' * indent_width
            styled = self._apply_inline(text)
            bullet_len = self.term.length(bullet_styled)
            available = max(1, self.width - indent_width - bullet_len - 1)
            wrapped = self.term.wrap(styled, width=available)

            if not wrapped:
                wrapped = ['']

            rendered.append(f'{prefix}{bullet_styled}{wrapped[0]}')
            continuation = ' ' * (indent_width + bullet_len)
            rendered.extend(f'{continuation}{line}' for line in wrapped[1:])

        return '\n'.join(rendered)

    @staticmethod
    def _fit_column_widths(
        natural_widths: list[int], available: int, expand_column: int | None = None
    ) -> list[int]:
        widths = list(natural_widths)
        total = sum(widths)
        excess = total - available

        if excess > 0 and widths:
            order = sorted(
                range(len(widths)), key=lambda column_index: (-widths[column_index], column_index)
            )
            top_count = 0
            target_height = 1
            remainder = 0

            for rank_position, column_index in enumerate(order):
                current = widths[column_index]
                if current <= 1:
                    break

                count = rank_position + 1
                next_height = max(1, widths[order[count]]) if count < len(order) else 1
                step_reduction = count * (current - next_height)

                if excess >= step_reduction:
                    excess -= step_reduction
                    top_count = count
                    target_height = next_height
                    remainder = 0
                    if excess == 0:
                        break
                else:
                    full_drop, remainder = divmod(excess, count)
                    top_count = count
                    target_height = current - full_drop
                    excess = 0
                    break

            if top_count > 0:
                affected = sorted(order[:top_count])
                for affected_position, column_index in enumerate(affected):
                    widths[column_index] = target_height - (
                        1 if affected_position < remainder else 0
                    )

            total = sum(widths)

        if expand_column is not None and 0 <= expand_column < len(widths) and total < available:
            widths[expand_column] += available - total

        return widths

    def _render_table(
        self, header_cells: list[str], body_rows: list[list[str]], expand_column: int | None = None
    ) -> str:
        all_rows = [header_cells, *body_rows]
        column_count = max((len(row) for row in all_rows), default=1)
        padded_rows = [row + [''] * (column_count - len(row)) for row in all_rows]
        styled_rows = [[self._apply_inline(cell) for cell in row] for row in padded_rows]
        natural_widths = [
            max(1, *(self.term.length(row[column]) for row in styled_rows))
            for column in range(column_count)
        ]
        available = max(column_count, self.width - (column_count * 3 + 1))
        column_widths = [
            max(1, column_width)
            for column_width in self._fit_column_widths(natural_widths, available, expand_column)
        ]
        wrapped_rows = [
            [self.term.wrap(cell, width=column_widths[column]) for column, cell in enumerate(row)]
            for row in styled_rows
        ]
        numeric_rows = [[self._looks_numeric(cell) for cell in row] for row in padded_rows]

        rendered = [self._table_separator('┌', '┬', '┐', column_widths)]
        rendered.extend(
            self._table_row_lines(wrapped_rows[0], column_widths, numeric_rows[0], header=True)
        )
        rendered.append(self._table_separator('├', '┼', '┤', column_widths))

        for row_number in range(1, len(wrapped_rows)):
            rendered.extend(
                self._table_row_lines(
                    wrapped_rows[row_number], column_widths, numeric_rows[row_number], header=False
                )
            )

        rendered.append(self._table_separator('└', '┴', '┘', column_widths))

        return '\n'.join(rendered)

    def _table_separator(self, left: str, middle: str, right: str, column_widths: list[int]) -> str:
        pieces = [left]

        for column in range(len(column_widths)):
            pieces.append('─' * (column_widths[column] + 2))

            if column < len(column_widths) - 1:
                pieces.append(middle)

        pieces.append(right)
        return ''.join(pieces)

    def _table_row_lines(
        self,
        wrapped_cells: list[list[str]],
        column_widths: list[int],
        numeric: list[bool],
        header: bool,
    ) -> list[str]:
        term = self.term
        line_count = max(1, *(len(cell_lines) for cell_lines in wrapped_cells))
        rendered: list[str] = []

        for line_index in range(line_count):
            cell_texts: list[str] = []

            for column, cell_lines in enumerate(wrapped_cells):
                cell_text = cell_lines[line_index] if line_index < len(cell_lines) else ''
                visible = term.length(cell_text)
                padding = column_widths[column] - visible

                if header:
                    cell_text = term.bold(cell_text)

                if numeric[column]:
                    cell_text = f'{" " * padding}{cell_text}'
                else:
                    cell_text = f'{cell_text}{" " * padding}'

                cell_texts.append(cell_text)

            rendered.append(f'│ {" │ ".join(cell_texts)} │')

        return rendered

    def _apply_inline(self, text: str) -> str:
        unescaped = self._INLINE_ESCAPE_PATTERN.sub(r'\1', text)
        linkified = linkify_file_paths(unescaped)
        return self._INLINE_PATTERN.sub(self._style_inline, linkified)

    def _style_inline(self, match: re.Match[str]) -> str:
        name = match.lastgroup
        value = match.group(0)

        if name == 'code':
            styled = self.term.yellow(linkify_file_paths(value[1:-1]))
        elif name == 'bold':
            styled = self.term.bold(linkify_file_paths(value[2:-2]))
        elif name == 'strike':
            styled = self.term.strikethrough(linkify_file_paths(value[2:-2]))
        elif name == 'italic':
            styled = self.term.italic(linkify_file_paths(value[1:-1]))
        elif name == 'link':
            label, url = value[1:-1].split('](', 1)
            styled = self._styled_link(label, url.rstrip(')'))
        elif name == 'image':
            alt = value[2:-1].split('](', 1)[0]
            styled = self.term.reverse(alt or 'image')
        elif name == 'html':
            styled = self._HTML_TAGS.get(value, '')
        else:
            styled = value

        return styled

    def _styled_link(self, label: str, url: str) -> str:
        term = self.term
        styled_label = term.underline(linkify_file_paths(label))

        if not url or url.startswith('#') or url == label:
            return styled_label

        return f'{styled_label} {term.dim(url)}'

    @staticmethod
    def _bullet_for(marker: str) -> str:
        return {'-': '•', '*': '•', '+': '◦'}.get(marker, '•')
