from functools import lru_cache
import re

from dandy_ide.domain.discover.links import (
    find_file_line_references,
    parse_file_line_reference,
    parse_ide_link,
)
from dandy_ide.domain.highlight.languages import language_for_fence
from dandy_ide.domain.markdown.nodes import (
    CodeBlock,
    HeadingBlock,
    InlineSpan,
    ListBlock,
    ListItem,
    MarkdownBlock,
    ParagraphBlock,
    QuoteBlock,
    RuleBlock,
    TableBlock,
)

MAX_INLINE_DEPTH = 8
MAX_BLOCK_DEPTH = 6
MAX_LIST_INDENT = 4

_ESCAPABLE_CHARACTERS = frozenset(r"""\!\"#$%&'()*+,-./:;<=>?@[\]^_`{|}~""")
_INLINE_SPECIALS = frozenset('\\`[*_~')
_INLINE_SPECIAL_PATTERN = re.compile(r'[\\`\[*_~]')

_FENCE_OPEN_PATTERN = re.compile(r'^[ ]{0,3}(`{3,}|~{3,})(.*)$')
_HEADING_PATTERN = re.compile(r'^[ ]{0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$')
_RULE_PATTERN = re.compile(r'^[ ]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$')
_QUOTE_PATTERN = re.compile(r'^[ ]{0,3}> ?(.*)$')
_UNORDERED_LIST_PATTERN = re.compile(r'^([ \t]*)([-*+])[ \t]+(.*)$')
_ORDERED_LIST_PATTERN = re.compile(r'^([ \t]*)(\d+[.)])[ \t]+(.*)$')
_TASK_CHECKBOX_PATTERN = re.compile(r'^\[([ xX])\][ \t]+(.*)$')
_TABLE_SEPARATOR_CELL_PATTERN = re.compile(r'^:?-{1,}:?$')


def _coalesce_spans(spans: list[InlineSpan]) -> tuple[InlineSpan, ...]:
    merged: list[InlineSpan] = []
    for span in spans:
        if not span.text:
            continue
        if (
            merged
            and not span.code
            and not merged[-1].code
            and merged[-1].bold == span.bold
            and merged[-1].italic == span.italic
            and merged[-1].strikethrough == span.strikethrough
            and merged[-1].link_url == span.link_url
            and merged[-1].ide_link == span.ide_link
        ):
            previous = merged[-1]
            merged[-1] = InlineSpan(
                text=previous.text + span.text,
                bold=previous.bold,
                italic=previous.italic,
                code=previous.code,
                strikethrough=previous.strikethrough,
                link_url=previous.link_url,
                ide_link=previous.ide_link,
            )
        else:
            merged.append(span)
    return tuple(merged)


def _find_closing_backticks(text: str, start_index: int, tick_count: int) -> int:
    search_index = start_index
    length = len(text)
    while search_index < length:
        if text[search_index] == '`':
            run_end = search_index
            while run_end < length and text[run_end] == '`':
                run_end += 1
            if run_end - search_index == tick_count:
                return search_index
            search_index = run_end
        else:
            search_index += 1
    return -1


def _match_markdown_link(text: str, open_bracket: int) -> tuple[str, str, int] | None:
    length = len(text)
    index = open_bracket + 1
    bracket_depth = 1
    while index < length and bracket_depth > 0:
        character = text[index]
        if character == '\\' and index + 1 < length:
            index += 2
            continue
        if character == '`':
            run_end = index
            while run_end < length and text[run_end] == '`':
                run_end += 1
            closing = _find_closing_backticks(text, run_end, run_end - index)
            if closing != -1:
                index = closing + (run_end - index)
                continue
            index = run_end
            continue
        if character == '[':
            bracket_depth += 1
        elif character == ']':
            bracket_depth -= 1
            if bracket_depth == 0:
                break
        index += 1

    if bracket_depth != 0 or index + 1 >= length or text[index + 1] != '(':
        return None

    label_text = text[open_bracket + 1 : index]
    url_start = index + 2
    cursor = url_start
    paren_depth = 1
    while cursor < length and paren_depth > 0:
        character = text[cursor]
        if character in ('\n', '\r'):
            return None
        if character == '\\' and cursor + 1 < length:
            cursor += 2
            continue
        if character == '(':
            paren_depth += 1
        elif character == ')':
            paren_depth -= 1
            if paren_depth == 0:
                break
        cursor += 1

    if paren_depth != 0:
        return None

    raw_url = text[url_start:cursor].strip()
    if not raw_url:
        return None
    if raw_url.startswith('<') and raw_url.endswith('>') and len(raw_url) > 2:
        raw_url = raw_url[1:-1].strip()
    return label_text, raw_url, cursor + 1


def _is_word_char(character: str) -> bool:
    return character.isalnum()


def _find_closing_delimiter(
    text: str, start_index: int, delimiter: str, *, require_word_boundary: bool = False
) -> int:
    length = len(text)
    delimiter_length = len(delimiter)
    delimiter_char = delimiter[0]
    cursor = start_index
    while cursor <= length - delimiter_length:
        character = text[cursor]
        if character == '\\' and cursor + 1 < length:
            cursor += 2
            continue
        if character == '`':
            run_end = cursor
            while run_end < length and text[run_end] == '`':
                run_end += 1
            closing = _find_closing_backticks(text, run_end, run_end - cursor)
            if closing != -1:
                cursor = closing + (run_end - cursor)
                continue
            cursor = run_end
            continue
        if text.startswith(delimiter, cursor):
            previous_is_same = cursor > start_index and text[cursor - 1] == delimiter_char
            next_is_same = (
                cursor + delimiter_length < length
                and text[cursor + delimiter_length] == delimiter_char
            )
            preceded_by_space = cursor > start_index and text[cursor - 1].isspace()
            after_index = cursor + delimiter_length
            word_boundary_ok = (
                not require_word_boundary
                or after_index >= length
                or not _is_word_char(text[after_index])
            )
            if (
                cursor > start_index
                and not previous_is_same
                and not next_is_same
                and not preceded_by_space
                and word_boundary_ok
            ):
                return cursor
        cursor += 1
    return -1


def _plain_spans_with_file_refs(
    chunk: str, *, bold: bool = False, italic: bool = False, strikethrough: bool = False
) -> list[InlineSpan]:
    if not chunk:
        return []
    if ':' not in chunk and '#L' not in chunk:
        return [InlineSpan(text=chunk, bold=bold, italic=italic, strikethrough=strikethrough)]
    refs = find_file_line_references(chunk)
    if not refs:
        return [InlineSpan(text=chunk, bold=bold, italic=italic, strikethrough=strikethrough)]
    out: list[InlineSpan] = []
    cursor = 0
    for ref_start, ref_end, ref_link in refs:
        if ref_start > cursor:
            out.append(
                InlineSpan(
                    text=chunk[cursor:ref_start],
                    bold=bold,
                    italic=italic,
                    strikethrough=strikethrough,
                )
            )
        out.append(
            InlineSpan(
                text=chunk[ref_start:ref_end],
                bold=bold,
                italic=italic,
                strikethrough=strikethrough,
                ide_link=ref_link,
            )
        )
        cursor = ref_end
    if cursor < len(chunk):
        out.append(
            InlineSpan(text=chunk[cursor:], bold=bold, italic=italic, strikethrough=strikethrough)
        )
    return out


def _scan_inline(
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    strikethrough: bool = False,
    depth: int = 0,
) -> list[InlineSpan]:
    if not text:
        return []
    first_special = _INLINE_SPECIAL_PATTERN.search(text)
    if first_special is None or depth >= MAX_INLINE_DEPTH:
        return _plain_spans_with_file_refs(
            text, bold=bold, italic=italic, strikethrough=strikethrough
        )

    spans: list[InlineSpan] = []
    plain_chunks: list[str] = []
    length = len(text)
    index = first_special.start()
    if index > 0:
        plain_chunks.append(text[:index])

    def _flush_plain() -> None:
        if plain_chunks:
            spans.extend(
                _plain_spans_with_file_refs(
                    ''.join(plain_chunks), bold=bold, italic=italic, strikethrough=strikethrough
                )
            )
            plain_chunks.clear()

    while index < length:
        character = text[index]

        if character == '\\' and index + 1 < length and text[index + 1] in _ESCAPABLE_CHARACTERS:
            plain_chunks.append(text[index + 1])
            index += 2
            continue

        if character == '`':
            run_end = index
            while run_end < length and text[run_end] == '`':
                run_end += 1
            tick_count = run_end - index
            closing = _find_closing_backticks(text, run_end, tick_count)
            if closing != -1:
                _flush_plain()
                code_content = text[run_end:closing]
                if (
                    len(code_content) >= 2
                    and code_content.startswith(' ')
                    and code_content.endswith(' ')
                    and code_content.strip()
                ):
                    code_content = code_content[1:-1]
                spans.append(
                    InlineSpan(
                        text=code_content,
                        bold=bold,
                        italic=italic,
                        code=True,
                        strikethrough=strikethrough,
                        ide_link=parse_file_line_reference(code_content),
                    )
                )
                index = closing + tick_count
                continue
            plain_chunks.append(text[index:run_end])
            index = run_end
            continue

        if character == '[':
            link_match = _match_markdown_link(text, index)
            if link_match is not None:
                label_text, raw_url, next_index = link_match
                ide_link = parse_ide_link(label_text, raw_url)
                _flush_plain()
                inner_spans = _scan_inline(
                    label_text.strip() or raw_url,
                    bold=bold,
                    italic=italic,
                    strikethrough=strikethrough,
                    depth=depth + 1,
                )
                spans.extend(
                    InlineSpan(
                        text=inner_span.text,
                        bold=inner_span.bold,
                        italic=inner_span.italic,
                        code=inner_span.code,
                        strikethrough=inner_span.strikethrough,
                        link_url=raw_url,
                        ide_link=ide_link,
                    )
                    for inner_span in inner_spans
                )
                index = next_index
                continue

        if character in ('*', '_', '~'):
            matched_delimiter: tuple[str, bool, bool, bool, bool] | None = None
            if character == '*' and text.startswith('***', index) and not (bold and italic):
                matched_delimiter = ('***', True, True, strikethrough, False)
            elif character == '*' and text.startswith('**', index) and not bold:
                matched_delimiter = ('**', True, italic, strikethrough, False)
            elif character == '_' and text.startswith('__', index) and not bold:
                matched_delimiter = ('__', True, italic, strikethrough, True)
            elif character == '~' and text.startswith('~~', index) and not strikethrough:
                matched_delimiter = ('~~', bold, italic, True, False)
            elif character == '*' and not italic:
                matched_delimiter = ('*', bold, True, strikethrough, False)
            elif character == '_' and not italic:
                matched_delimiter = ('_', bold, True, strikethrough, True)

            if matched_delimiter is not None:
                delimiter, next_bold, next_italic, next_strike, require_boundary = matched_delimiter
                delimiter_length = len(delimiter)
                boundary_before_ok = (
                    not require_boundary or index == 0 or not _is_word_char(text[index - 1])
                )
                content_start = index + delimiter_length
                if (
                    boundary_before_ok
                    and content_start < length
                    and not text[content_start].isspace()
                    and text[content_start] != delimiter[0]
                ):
                    closing = _find_closing_delimiter(
                        text, content_start, delimiter, require_word_boundary=require_boundary
                    )
                    if closing != -1:
                        _flush_plain()
                        spans.extend(
                            _scan_inline(
                                text[content_start:closing],
                                bold=next_bold,
                                italic=next_italic,
                                strikethrough=next_strike,
                                depth=depth + 1,
                            )
                        )
                        index = closing + delimiter_length
                        continue

        if character in _INLINE_SPECIALS:
            plain_chunks.append(character)
            index += 1
        else:
            next_special = _INLINE_SPECIAL_PATTERN.search(text, index + 1)
            run_end = next_special.start() if next_special is not None else length
            plain_chunks.append(text[index:run_end])
            index = run_end

    _flush_plain()
    return spans


@lru_cache(maxsize=512)
def parse_inline(text: str) -> tuple[InlineSpan, ...]:
    if not text:
        return ()
    if _INLINE_SPECIAL_PATTERN.search(text) is None:
        if ':' not in text and '#L' not in text:
            return (InlineSpan(text=text),)
        return _coalesce_spans(_plain_spans_with_file_refs(text))
    return _coalesce_spans(_scan_inline(text))


def _match_fence_open(line: str) -> tuple[str, int, str] | None:
    match = _FENCE_OPEN_PATTERN.match(line)
    if match is None:
        return None
    fence_marker = match.group(1)
    info_string = match.group(2).strip()
    if fence_marker[0] == '`' and '`' in info_string:
        return None
    return fence_marker[0], len(fence_marker), info_string


def _is_fence_close(line: str, fence_char: str, fence_length: int) -> bool:
    stripped = line.lstrip(' ')
    leading_spaces = len(line) - len(stripped)
    if leading_spaces > 3:
        return False
    trimmed = stripped.rstrip(' \t')
    return len(trimmed) >= fence_length and all(character == fence_char for character in trimmed)


def _strip_heading_closing_hashes(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return ''
    without_hashes = stripped.rstrip('#')
    if without_hashes != stripped and (not without_hashes or without_hashes[-1] in (' ', '\t')):
        return without_hashes.strip()
    return stripped


def _split_table_cells(line: str) -> list[str]:
    stripped = line.strip()
    stripped = stripped.removeprefix('|')
    if stripped.endswith('|') and not stripped.endswith('\\|'):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    in_code = False
    index = 0
    length = len(stripped)
    while index < length:
        character = stripped[index]
        if character == '\\' and index + 1 < length and stripped[index + 1] == '|':
            current.append('|')
            index += 2
            continue
        if character == '`':
            in_code = not in_code
            current.append(character)
            index += 1
            continue
        if character == '|' and not in_code:
            cells.append(''.join(current).strip())
            current.clear()
            index += 1
            continue
        current.append(character)
        index += 1
    cells.append(''.join(current).strip())
    return cells


def _parse_table_alignments(separator_line: str) -> tuple[str, ...] | None:
    if '|' not in separator_line and '-' not in separator_line:
        return None
    cells = _split_table_cells(separator_line)
    if not cells:
        return None
    alignments: list[str] = []
    for cell in cells:
        token = cell.strip()
        if not _TABLE_SEPARATOR_CELL_PATTERN.match(token):
            return None
        starts_colon = token.startswith(':')
        ends_colon = token.endswith(':')
        if starts_colon and ends_colon:
            alignments.append('center')
        elif ends_colon:
            alignments.append('right')
        else:
            alignments.append('left')
    return tuple(alignments)


def _is_table_start(lines: list[str], index: int) -> bool:
    if index + 1 >= len(lines):
        return False
    header_line = lines[index]
    separator_line = lines[index + 1]
    if '|' not in header_line:
        return False
    alignments = _parse_table_alignments(separator_line)
    if alignments is None:
        return False
    header_cells = _split_table_cells(header_line)
    return len(header_cells) == len(alignments) and len(header_cells) >= 1


def _match_list_item(line: str) -> tuple[bool, int, str, str, bool | None] | None:
    unordered = _UNORDERED_LIST_PATTERN.match(line)
    if unordered is not None:
        indent_spaces = len(unordered.group(1).expandtabs(2))
        indent_level = min(MAX_LIST_INDENT, indent_spaces // 2)
        body = unordered.group(3)
        checked: bool | None = None
        checkbox = _TASK_CHECKBOX_PATTERN.match(body)
        if checkbox is not None:
            checked = checkbox.group(1).lower() == 'x'
            body = checkbox.group(2)
        return False, indent_level, unordered.group(2), body, checked

    ordered = _ORDERED_LIST_PATTERN.match(line)
    if ordered is not None:
        indent_spaces = len(ordered.group(1).expandtabs(2))
        indent_level = min(MAX_LIST_INDENT, indent_spaces // 2)
        return True, indent_level, ordered.group(2), ordered.group(3), None

    return None


def _starts_block(lines: list[str], index: int) -> bool:
    line = lines[index]
    if not line.strip():
        return True
    first_char = line[0]
    if first_char.isalpha():
        return '|' in line and _is_table_start(lines, index)
    if _match_fence_open(line) is not None:
        return True
    if _HEADING_PATTERN.match(line) is not None:
        return True
    if _RULE_PATTERN.match(line) is not None:
        return True
    if _QUOTE_PATTERN.match(line) is not None:
        return True
    if '|' in line and _is_table_start(lines, index):
        return True
    return _match_list_item(line) is not None


def _reflow_paragraph_lines(raw_lines: list[str]) -> list[str]:
    """Join CommonMark soft line breaks with spaces while preserving explicit hard breaks."""
    segments: list[str] = []
    current_parts: list[str] = []
    for raw_line in raw_lines:
        stripped_left = raw_line.lstrip(' \t')
        has_two_space_break = stripped_left.endswith('  ')
        has_backslash_break = stripped_left.endswith('\\') and not stripped_left.endswith('\\\\')
        if has_two_space_break:
            part = stripped_left.rstrip(' ')
            if part:
                current_parts.append(part)
            if current_parts:
                segments.append(' '.join(current_parts))
                current_parts = []
        elif has_backslash_break:
            part = stripped_left[:-1].rstrip(' ')
            if part:
                current_parts.append(part)
            if current_parts:
                segments.append(' '.join(current_parts))
                current_parts = []
        else:
            part = stripped_left.strip()
            if part:
                current_parts.append(part)
    if current_parts:
        segments.append(' '.join(current_parts))
    return segments


@lru_cache(maxsize=256)
def parse_markdown(
    text: str, *, _depth: int = 0, _line_offset: int = 0, reflow_paragraphs: bool = False
) -> tuple[MarkdownBlock, ...]:
    if not text:
        return ()
    lines = text.splitlines()
    blocks: list[MarkdownBlock] = []
    index = 0
    total_lines = len(lines)

    while index < total_lines:
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        block_start = index
        fence = _match_fence_open(line)
        if fence is not None:
            fence_char, fence_length, info_string = fence
            display_language = info_string.split()[0] if info_string else ''
            language = language_for_fence(info_string)
            index += 1
            code_lines: list[str] = []
            while index < total_lines:
                if _is_fence_close(lines[index], fence_char, fence_length):
                    index += 1
                    break
                code_lines.append(lines[index])
                index += 1
            blocks.append(
                CodeBlock(
                    language=language,
                    display_language=display_language,
                    lines=tuple(code_lines),
                    start_line=_line_offset + block_start,
                    end_line=_line_offset + max(block_start, index - 1),
                )
            )
            continue

        heading = _HEADING_PATTERN.match(line)
        if heading is not None:
            level = len(heading.group(1))
            content = _strip_heading_closing_hashes(heading.group(2) or '')
            blocks.append(
                HeadingBlock(
                    level=level,
                    spans=parse_inline(content),
                    start_line=_line_offset + block_start,
                    end_line=_line_offset + block_start,
                )
            )
            index += 1
            continue

        if _RULE_PATTERN.match(line) is not None:
            blocks.append(
                RuleBlock(
                    start_line=_line_offset + block_start, end_line=_line_offset + block_start
                )
            )
            index += 1
            continue

        quote = _QUOTE_PATTERN.match(line)
        if quote is not None:
            quote_lines: list[str] = []
            while index < total_lines:
                quote_match = _QUOTE_PATTERN.match(lines[index])
                if quote_match is None:
                    break
                quote_lines.append(quote_match.group(1))
                index += 1
            quote_end = max(block_start, index - 1)
            if _depth < MAX_BLOCK_DEPTH:
                inner_blocks = parse_markdown(
                    '\n'.join(quote_lines),
                    _depth=_depth + 1,
                    _line_offset=_line_offset + block_start,
                    reflow_paragraphs=reflow_paragraphs,
                )
            else:
                inner_blocks = (
                    ParagraphBlock(
                        lines=tuple(
                            parse_inline(quote_line)
                            for quote_line in quote_lines
                            if quote_line.strip()
                        ),
                        start_line=_line_offset + block_start,
                        end_line=_line_offset + quote_end,
                    ),
                )
            if inner_blocks:
                blocks.append(
                    QuoteBlock(
                        blocks=inner_blocks,
                        start_line=_line_offset + block_start,
                        end_line=_line_offset + quote_end,
                    )
                )
            continue

        if _is_table_start(lines, index):
            header_cells = _split_table_cells(lines[index])
            alignments = _parse_table_alignments(lines[index + 1])
            assert alignments is not None
            column_count = len(header_cells)
            index += 2
            body_rows: list[tuple[tuple[InlineSpan, ...], ...]] = []
            while index < total_lines:
                candidate = lines[index]
                if not candidate.strip() or '|' not in candidate:
                    break
                if (
                    _match_fence_open(candidate) is not None
                    or _HEADING_PATTERN.match(candidate) is not None
                    or _QUOTE_PATTERN.match(candidate) is not None
                ):
                    break
                raw_cells = _split_table_cells(candidate)
                if len(raw_cells) < column_count:
                    raw_cells.extend([''] * (column_count - len(raw_cells)))
                elif len(raw_cells) > column_count:
                    raw_cells = raw_cells[:column_count]
                body_rows.append(tuple(parse_inline(cell) for cell in raw_cells))
                index += 1
            blocks.append(
                TableBlock(
                    headers=tuple(parse_inline(cell) for cell in header_cells),
                    alignments=alignments,
                    rows=tuple(body_rows),
                    start_line=_line_offset + block_start,
                    end_line=_line_offset + max(block_start, index - 1),
                )
            )
            continue

        list_match = _match_list_item(line)
        if list_match is not None:
            list_ordered = list_match[0]
            items: list[ListItem] = []
            list_last_line = block_start
            while index < total_lines:
                item_match = _match_list_item(lines[index])
                if item_match is None:
                    break
                item_ordered, item_indent, marker, body_text, checked = item_match
                if items and item_indent == 0 and item_ordered != list_ordered:
                    break
                item_start = index
                index += 1
                continuation_parts = [body_text.strip()]
                while index < total_lines:
                    next_line = lines[index]
                    if not next_line.strip():
                        break
                    if _starts_block(lines, index):
                        break
                    continuation_parts.append(next_line.strip())
                    index += 1
                list_last_line = max(item_start, index - 1)
                items.append(
                    ListItem(
                        marker=marker,
                        indent=item_indent,
                        spans=parse_inline(' '.join(part for part in continuation_parts if part)),
                        checked=checked,
                        source_line=_line_offset + item_start,
                    )
                )
                if (
                    index < total_lines
                    and not lines[index].strip()
                    and index + 1 < total_lines
                    and _match_list_item(lines[index + 1]) is not None
                ):
                    next_item = _match_list_item(lines[index + 1])
                    if next_item is not None and (next_item[1] > 0 or next_item[0] == list_ordered):
                        index += 1
            blocks.append(
                ListBlock(
                    ordered=list_ordered,
                    items=tuple(items),
                    start_line=_line_offset + block_start,
                    end_line=_line_offset + list_last_line,
                )
            )
            continue

        raw_paragraph_lines: list[str] = []
        while index < total_lines:
            candidate = lines[index]
            if not candidate.strip():
                break
            if raw_paragraph_lines and _starts_block(lines, index):
                break
            raw_paragraph_lines.append(candidate)
            index += 1
        if raw_paragraph_lines:
            logical_lines = (
                _reflow_paragraph_lines(raw_paragraph_lines)
                if reflow_paragraphs
                else raw_paragraph_lines
            )
            paragraph_lines = [parse_inline(segment) for segment in logical_lines]
            blocks.append(
                ParagraphBlock(
                    lines=tuple(paragraph_lines),
                    start_line=_line_offset + block_start,
                    end_line=_line_offset + max(block_start, index - 1),
                )
            )

    return tuple(blocks)
