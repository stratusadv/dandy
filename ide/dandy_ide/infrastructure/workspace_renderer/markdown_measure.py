from dataclasses import dataclass
import re
from collections.abc import Sequence, Set as AbstractSet

import pygame

from dandy_ide.domain.diagram import LaidOutDiagram, ParsedDiagram, parse_mermaid
from dandy_ide.domain.discover.links import IdeLink
from dandy_ide.domain.highlight import Token, tokenize
from dandy_ide.domain.text.emoji import iter_grapheme_spans
from dandy_ide.domain.markdown import (
    CodeBlock,
    HeadingBlock,
    InlineSpan,
    ListBlock,
    MarkdownBlock,
    ParagraphBlock,
    QuoteBlock,
    RuleBlock,
    TableBlock,
    parse_markdown,
)
from dandy_ide.infrastructure.workspace_renderer.code_view import measure_code_block_height
from dandy_ide.infrastructure.workspace_renderer.diagram_renderer import (
    diagram_source_key,
    measure_diagram_block,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_WORD_SPLIT_PATTERN = re.compile(r'\S+|\s+')
_BULLET_GLYPHS = ('•', '◦', '▪')
WrapCache = dict[tuple[tuple[InlineSpan, ...], int, int, bool], tuple['MeasuredLine', ...]]


@dataclass(frozen=True)
class MeasuredRun:
    text: str
    width: int
    font_kind: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    strikethrough: bool = False
    link_url: str | None = None
    ide_link: IdeLink | None = None
    text_start: int = 0
    text_end: int = 0


@dataclass(frozen=True)
class MeasuredLine:
    runs: tuple[MeasuredRun, ...]
    width: int
    height: int
    continued_without_space: bool = False


@dataclass(frozen=True)
class MeasuredHeading:
    level: int
    lines: tuple[MeasuredLine, ...]
    height: int
    start_line: int = 0
    end_line: int = 0


@dataclass(frozen=True)
class MeasuredParagraph:
    lines: tuple[MeasuredLine, ...]
    height: int
    start_line: int = 0
    end_line: int = 0


@dataclass(frozen=True)
class MeasuredCode:
    language: str
    display_language: str
    lines: tuple[str, ...]
    tokens: tuple[list[Token], ...]
    height: int
    start_line: int = 0
    end_line: int = 0
    line_spans: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class MeasuredDiagram:
    diagram: ParsedDiagram
    laid_out: LaidOutDiagram | None
    fit_scale: float
    lines: tuple[str, ...]
    tokens: tuple[list[Token], ...]
    diagram_key: str
    show_source: bool
    height: int
    start_line: int = 0
    end_line: int = 0
    line_spans: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class MeasuredListItem:
    marker: str
    indent: int
    checked: bool | None
    marker_width: int
    lines: tuple[MeasuredLine, ...]
    height: int
    source_line: int = 0


@dataclass(frozen=True)
class MeasuredList:
    items: tuple[MeasuredListItem, ...]
    height: int
    start_line: int = 0
    end_line: int = 0


@dataclass(frozen=True)
class MeasuredQuote:
    inner: 'MeasuredMarkdown'
    height: int
    start_line: int = 0
    end_line: int = 0


@dataclass(frozen=True)
class MeasuredRule:
    height: int
    start_line: int = 0
    end_line: int = 0


@dataclass(frozen=True)
class MeasuredTableCell:
    lines: tuple[MeasuredLine, ...]
    alignment: str


@dataclass(frozen=True)
class MeasuredTableRow:
    cells: tuple[MeasuredTableCell, ...]
    height: int


@dataclass(frozen=True)
class MeasuredTable:
    column_widths: tuple[int, ...]
    header: MeasuredTableRow
    rows: tuple[MeasuredTableRow, ...]
    height: int
    start_line: int = 0
    end_line: int = 0


MeasuredBlock = (
    MeasuredHeading
    | MeasuredParagraph
    | MeasuredCode
    | MeasuredDiagram
    | MeasuredList
    | MeasuredQuote
    | MeasuredRule
    | MeasuredTable
)


@dataclass(frozen=True)
class MeasuredMarkdown:
    blocks: tuple[MeasuredBlock, ...]
    height: int
    plain_text: str = ''


def _blend_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * factor),
        round(first[1] + (second[1] - first[1]) * factor),
        round(first[2] + (second[2] - first[2]) * factor),
    )


def measured_markdown_lines(measured: MeasuredMarkdown) -> list[str]:
    """Flatten measured Markdown blocks into rendered visual line strings."""
    lines: list[str] = []
    for block in measured.blocks:
        if isinstance(block, (MeasuredHeading, MeasuredParagraph)):
            lines.extend(''.join(run.text for run in line.runs) for line in block.lines)
        elif isinstance(block, MeasuredList):
            for item in block.items:
                lines.extend(''.join(run.text for run in line.runs) for line in item.lines)
        elif isinstance(block, (MeasuredCode, MeasuredDiagram)):
            lines.extend(block.lines)
        elif isinstance(block, MeasuredQuote):
            lines.extend(measured_markdown_lines(block.inner))
        elif isinstance(block, MeasuredTable):
            lines.append(
                ' | '.join(
                    ''.join(run.text for line in cell.lines for run in line.runs)
                    for cell in block.header.cells
                )
            )
            lines.extend(
                ' | '.join(
                    ''.join(run.text for line in cell.lines for run in line.runs)
                    for cell in row.cells
                )
                for row in block.rows
            )
    return lines or ['']


def measured_markdown_content_width(
    measured: MeasuredMarkdown, max_width: int, indent_step: int
) -> int:
    """Return tightest horizontal width needed by measured markdown blocks, capped at max_width."""
    widest = 0
    for block in measured.blocks:
        if isinstance(block, (MeasuredHeading, MeasuredParagraph)):
            for line in block.lines:
                widest = max(widest, line.width)
        elif isinstance(block, MeasuredList):
            for item in block.items:
                prefix = item.indent * indent_step + item.marker_width
                for line in item.lines:
                    candidate = prefix + line.width
                    widest = max(widest, candidate)
        else:
            return max_width
    return min(max_width, widest) if widest > 0 else max_width


def _font_kind_for_flags(*, bold: bool, italic: bool, code: bool, heading_level: int = 0) -> str:
    if code:
        return 'regular'
    if heading_level == 1:
        return 'heading'
    if heading_level == 2:
        return 'subheading'
    if heading_level >= 3:
        return 'bold'
    if bold and italic:
        return 'bold_italic'
    if bold:
        return 'bold'
    if italic:
        return 'italic'
    return 'regular'


def _font_kind_for_span(span: InlineSpan, *, heading_level: int = 0) -> str:
    return _font_kind_for_flags(
        bold=span.bold, italic=span.italic, code=span.code, heading_level=heading_level
    )


def _font_for_kind(painter: Painter, font_kind: str) -> pygame.font.Font:
    if font_kind == 'code':
        return painter.code_font
    if font_kind == 'heading':
        return painter.heading_font
    if font_kind == 'subheading':
        return painter.subheading_font
    if font_kind == 'bold':
        return painter.small_bold_font
    if font_kind == 'italic':
        return painter.small_italic_font
    if font_kind == 'bold_italic':
        return painter.small_bold_italic_font
    if font_kind == 'hint':
        return painter.hint_font
    return painter.small_font


def _line_height_for_kind(painter: Painter, heading_level: int = 0) -> int:
    if heading_level == 1:
        return painter.heading_font.get_height() + painter.scaled_pixels(5)
    if heading_level == 2:
        return painter.subheading_font.get_height() + painter.scaled_pixels(4)
    return painter.small_font.get_height() + painter.scaled_pixels(4)


def _measure_piece_width(painter: Painter, text: str, font_kind: str, *, is_code: bool) -> int:
    font = _font_for_kind(painter, font_kind)
    text_width = painter._measure_text(font, text)
    if is_code:
        return text_width + 2 * painter.scaled_pixels(4)
    return text_width


def _split_long_run(painter: Painter, run: MeasuredRun, max_width: int) -> list[MeasuredRun]:
    font = _font_for_kind(painter, run.font_kind)
    code_extra = 2 * painter.scaled_pixels(4) if run.code else 0
    available_text_width = max(1, max_width - code_extra)
    remaining = run.text
    pieces: list[MeasuredRun] = []
    while remaining:
        full_width = painter._measure_text(font, remaining)
        if full_width <= available_text_width or len(remaining) == 1:
            pieces.append(
                MeasuredRun(
                    text=remaining,
                    width=full_width + code_extra,
                    font_kind=run.font_kind,
                    bold=run.bold,
                    italic=run.italic,
                    code=run.code,
                    strikethrough=run.strikethrough,
                    link_url=run.link_url,
                    ide_link=run.ide_link,
                )
            )
            break
        if not remaining.isascii():
            graphemes = iter_grapheme_spans(remaining)
            if len(graphemes) <= 1:
                low_index = len(remaining)
            else:
                low_slot, high_slot = 1, len(graphemes)
                while low_slot < high_slot:
                    mid_slot = (low_slot + high_slot + 1) // 2
                    candidate_end = graphemes[mid_slot - 1][1]
                    if (
                        painter._measure_text(font, remaining[:candidate_end])
                        <= available_text_width
                    ):
                        low_slot = mid_slot
                    else:
                        high_slot = mid_slot - 1
                low_index = graphemes[low_slot - 1][1]
        else:
            low_index, high_index = 1, len(remaining)
            while low_index < high_index:
                mid_index = (low_index + high_index + 1) // 2
                if painter._measure_text(font, remaining[:mid_index]) <= available_text_width:
                    low_index = mid_index
                else:
                    high_index = mid_index - 1
        chunk = remaining[:low_index]
        chunk_width = painter._measure_text(font, chunk) + code_extra
        pieces.append(
            MeasuredRun(
                text=chunk,
                width=chunk_width,
                font_kind=run.font_kind,
                bold=run.bold,
                italic=run.italic,
                code=run.code,
                strikethrough=run.strikethrough,
                link_url=run.link_url,
                ide_link=run.ide_link,
            )
        )
        remaining = remaining[low_index:]
    return pieces


def _wrap_uniform_monospace_spans(
    painter: Painter,
    spans: tuple[InlineSpan, ...],
    safe_width: int,
    line_height: int,
    *,
    heading_level: int,
    force_bold: bool,
) -> tuple[MeasuredLine, ...] | None:
    resolved_kinds: list[tuple[InlineSpan, str, bool]] = []
    uniform_advance: int | None = None
    reference_font: pygame.font.Font | None = None
    for span in spans:
        if span.code or not (span.text.isascii() and span.text.isprintable()):
            return None
        effective_bold = True if force_bold else span.bold
        font_kind = _font_kind_for_flags(
            bold=effective_bold, italic=span.italic, code=False, heading_level=heading_level
        )
        font = _font_for_kind(painter, font_kind)
        advance = painter._font_metrics(font).ascii_advance
        if advance is None:
            return None
        if uniform_advance is None:
            uniform_advance = advance
            reference_font = font
        elif advance != uniform_advance:
            return None
        resolved_kinds.append((span, font_kind, effective_bold))

    if uniform_advance is None or reference_font is None:
        return None

    full_text = ''.join(span.text for span in spans)
    wrapped_slices = painter._wrap_with_spans(full_text, safe_width, reference_font)
    span_offsets: list[tuple[int, int, InlineSpan, str, bool]] = []
    offset = 0
    for span, font_kind, effective_bold in resolved_kinds:
        end_offset = offset + len(span.text)
        span_offsets.append((offset, end_offset, span, font_kind, effective_bold))
        offset = end_offset

    measured_lines: list[MeasuredLine] = []
    span_cursor = 0
    span_count = len(span_offsets)
    previous_line_end = -1
    for line_index, (_line_text, line_start, line_end) in enumerate(wrapped_slices):
        while span_cursor < span_count and span_offsets[span_cursor][1] <= line_start:
            span_cursor += 1
        line_runs: list[MeasuredRun] = []
        line_width = 0
        scan_index = span_cursor
        while scan_index < span_count and span_offsets[scan_index][0] < line_end:
            span_start, span_end, span, font_kind, effective_bold = span_offsets[scan_index]
            piece_start = max(line_start, span_start)
            piece_end = min(line_end, span_end)
            if piece_end > piece_start:
                piece_text = span.text[piece_start - span_start : piece_end - span_start]
                piece_width = len(piece_text) * uniform_advance
                line_width += piece_width
                line_runs.append(
                    MeasuredRun(
                        text=piece_text,
                        width=piece_width,
                        font_kind=font_kind,
                        bold=effective_bold,
                        italic=span.italic,
                        code=False,
                        strikethrough=span.strikethrough,
                        link_url=span.link_url,
                        ide_link=span.ide_link,
                    )
                )
            if span_end <= line_end:
                scan_index += 1
            else:
                break
        measured_lines.append(
            MeasuredLine(
                runs=tuple(line_runs),
                width=line_width,
                height=line_height,
                continued_without_space=(line_index > 0 and line_start == previous_line_end),
            )
        )
        previous_line_end = line_end
    return tuple(measured_lines)


def _wrap_spans(
    painter: Painter,
    spans: tuple[InlineSpan, ...],
    max_width: int,
    *,
    heading_level: int = 0,
    force_bold: bool = False,
    wrap_cache: WrapCache | None = None,
) -> tuple[MeasuredLine, ...]:
    safe_width = max(20, max_width)
    cache_key: tuple[tuple[InlineSpan, ...], int, int, bool] | None = None
    if wrap_cache is not None:
        cache_key = (spans, safe_width, heading_level, force_bold)
        cached = wrap_cache.get(cache_key)
        if cached is not None:
            return cached
    line_height = _line_height_for_kind(painter, heading_level=heading_level)
    if not spans:
        empty = (MeasuredLine(runs=(), width=0, height=line_height),)
        if wrap_cache is not None and cache_key is not None:
            wrap_cache[cache_key] = empty
        return empty

    # measured: uniform monospace fast path uses Painter._wrap_with_spans and linear span slicing,
    # cutting cold 35-turn multi-span Discover layout measurement from ~48ms to ~3ms.
    fast_result = _wrap_uniform_monospace_spans(
        painter, spans, safe_width, line_height, heading_level=heading_level, force_bold=force_bold
    )
    if fast_result is not None:
        if wrap_cache is not None and cache_key is not None:
            wrap_cache[cache_key] = fast_result
        return fast_result

    code_extra_width = 2 * painter.scaled_pixels(4)
    font_cache: dict[str, tuple[pygame.font.Font, int | None]] = {}
    measure_text_fn = painter._measure_text
    word_finditer = _WORD_SPLIT_PATTERN.finditer

    clusters: list[
        tuple[
            bool,
            list[tuple[str, int, str, bool, bool, bool, bool, str | None, IdeLink | None]],
            int,
        ]
    ] = []
    for span in spans:
        effective_bold = True if (force_bold and not span.code) else span.bold
        font_kind = _font_kind_for_flags(
            bold=effective_bold, italic=span.italic, code=span.code, heading_level=heading_level
        )
        font_entry = font_cache.get(font_kind)
        if font_entry is None:
            font = _font_for_kind(painter, font_kind)
            font_entry = (font, painter._font_metrics(font).ascii_advance)
            font_cache[font_kind] = font_entry
        font, ascii_advance = font_entry
        span_text = span.text
        fast_ascii = ascii_advance is not None and span_text.isascii() and span_text.isprintable()

        if span.code:
            run_width = (
                len(span_text) * ascii_advance
                if fast_ascii and ascii_advance is not None
                else measure_text_fn(font, span_text)
            ) + code_extra_width
            piece_tuple = (
                span_text,
                run_width,
                font_kind,
                effective_bold,
                span.italic,
                True,
                span.strikethrough,
                span.link_url,
                span.ide_link,
            )
            if clusters and not clusters[-1][0]:
                prev_runs = clusters[-1][1]
                prev_runs.append(piece_tuple)
                clusters[-1] = (False, prev_runs, clusters[-1][2] + run_width)
            else:
                clusters.append((False, [piece_tuple], run_width))
            continue

        span_italic = span.italic
        span_strike = span.strikethrough
        span_link_url = span.link_url
        span_ide_link = span.ide_link
        if fast_ascii and ascii_advance is not None:
            for token_match in word_finditer(span_text):
                piece = token_match.group()
                is_space = piece.isspace()
                piece_width = len(piece) * ascii_advance
                piece_tuple = (
                    piece,
                    piece_width,
                    font_kind,
                    effective_bold,
                    span_italic,
                    False,
                    span_strike,
                    span_link_url,
                    span_ide_link,
                )
                if is_space:
                    clusters.append((True, [piece_tuple], piece_width))
                elif clusters and not clusters[-1][0]:
                    prev_runs = clusters[-1][1]
                    prev_runs.append(piece_tuple)
                    clusters[-1] = (False, prev_runs, clusters[-1][2] + piece_width)
                else:
                    clusters.append((False, [piece_tuple], piece_width))
        else:
            for token_match in word_finditer(span_text):
                piece = token_match.group()
                is_space = piece.isspace()
                piece_width = (
                    len(piece) * ascii_advance
                    if ascii_advance is not None and piece.isascii() and piece.isprintable()
                    else measure_text_fn(font, piece)
                )
                piece_tuple = (
                    piece,
                    piece_width,
                    font_kind,
                    effective_bold,
                    span_italic,
                    False,
                    span_strike,
                    span_link_url,
                    span_ide_link,
                )
                if is_space:
                    clusters.append((True, [piece_tuple], piece_width))
                elif clusters and not clusters[-1][0]:
                    prev_runs = clusters[-1][1]
                    prev_runs.append(piece_tuple)
                    clusters[-1] = (False, prev_runs, clusters[-1][2] + piece_width)
                else:
                    clusters.append((False, [piece_tuple], piece_width))

    wrapped_lines: list[MeasuredLine] = []
    current_pieces: list[
        tuple[str, int, str, bool, bool, bool, bool, str | None, IdeLink | None]
    ] = []
    current_width = 0
    line_continued_without_space = False

    def _flush_line() -> None:
        nonlocal current_pieces, current_width, line_continued_without_space
        while current_pieces and not current_pieces[-1][5] and current_pieces[-1][0].isspace():
            removed = current_pieces.pop()
            current_width -= removed[1]
        merged_runs: list[MeasuredRun] = []
        for (
            text_value,
            piece_width,
            font_kind,
            bold_flag,
            italic_flag,
            code_flag,
            strike_flag,
            link_url,
            ide_link,
        ) in current_pieces:
            if not text_value:
                continue
            if (
                merged_runs
                and not code_flag
                and not merged_runs[-1].code
                and merged_runs[-1].font_kind == font_kind
                and merged_runs[-1].bold == bold_flag
                and merged_runs[-1].italic == italic_flag
                and merged_runs[-1].strikethrough == strike_flag
                and merged_runs[-1].link_url == link_url
                and merged_runs[-1].ide_link == ide_link
            ):
                previous = merged_runs[-1]
                merged_runs[-1] = MeasuredRun(
                    text=previous.text + text_value,
                    width=previous.width + piece_width,
                    font_kind=previous.font_kind,
                    bold=previous.bold,
                    italic=previous.italic,
                    code=False,
                    strikethrough=previous.strikethrough,
                    link_url=previous.link_url,
                    ide_link=previous.ide_link,
                )
            else:
                merged_runs.append(
                    MeasuredRun(
                        text=text_value,
                        width=piece_width,
                        font_kind=font_kind,
                        bold=bold_flag,
                        italic=italic_flag,
                        code=code_flag,
                        strikethrough=strike_flag,
                        link_url=link_url,
                        ide_link=ide_link,
                    )
                )
        runs_tuple = tuple(merged_runs)
        wrapped_lines.append(
            MeasuredLine(
                runs=runs_tuple,
                width=sum(item.width for item in runs_tuple),
                height=line_height,
                continued_without_space=line_continued_without_space,
            )
        )
        current_pieces = []
        current_width = 0
        line_continued_without_space = False

    line_continued_without_space = False
    for is_space, cluster_pieces, cluster_width in clusters:
        if is_space:
            if not current_pieces:
                continue
            if current_width + cluster_width <= safe_width:
                current_pieces.extend(cluster_pieces)
                current_width += cluster_width
            else:
                _flush_line()
            continue

        if current_pieces and current_width + cluster_width > safe_width:
            _flush_line()

        if current_width + cluster_width <= safe_width:
            current_pieces.extend(cluster_pieces)
            current_width += cluster_width
            continue

        for piece_tuple in cluster_pieces:
            piece_width = piece_tuple[1]
            if current_pieces and current_width + piece_width > safe_width:
                _flush_line()
            if piece_width <= safe_width:
                current_pieces.append(piece_tuple)
                current_width += piece_width
            else:
                split_runs = _split_long_run(
                    painter,
                    MeasuredRun(
                        text=piece_tuple[0],
                        width=piece_tuple[1],
                        font_kind=piece_tuple[2],
                        bold=piece_tuple[3],
                        italic=piece_tuple[4],
                        code=piece_tuple[5],
                        strikethrough=piece_tuple[6],
                        link_url=piece_tuple[7],
                        ide_link=piece_tuple[8],
                    ),
                    safe_width,
                )
                for split_index, split_run in enumerate(split_runs):
                    if split_index > 0 or (
                        current_pieces and current_width + split_run.width > safe_width
                    ):
                        _flush_line()
                        if split_index > 0:
                            line_continued_without_space = True
                    current_pieces.append(
                        (
                            split_run.text,
                            split_run.width,
                            split_run.font_kind,
                            split_run.bold,
                            split_run.italic,
                            split_run.code,
                            split_run.strikethrough,
                            split_run.link_url,
                            split_run.ide_link,
                        )
                    )
                    current_width += split_run.width

    if current_pieces or not wrapped_lines:
        _flush_line()

    result = tuple(wrapped_lines)
    if wrap_cache is not None and cache_key is not None:
        wrap_cache[cache_key] = result
    return result


def _measure_table(painter: Painter, block: TableBlock, max_width: int) -> MeasuredTable:
    column_count = max(1, len(block.headers))
    cell_pad_x = painter.scaled_pixels(8)
    cell_pad_y = painter.scaled_pixels(5)
    usable_width = max(40, max_width - (column_count + 1))

    natural_widths: list[int] = [painter.scaled_pixels(36)] * column_count
    minimum_widths: list[int] = [painter.scaled_pixels(36)] * column_count

    def _cell_widths(spans: tuple[InlineSpan, ...], *, is_header: bool) -> tuple[int, int]:
        total_width = 0
        widest_token = 0
        for span in spans:
            font_kind = _font_kind_for_span(
                InlineSpan(
                    text=span.text,
                    bold=True if (is_header and not span.code) else span.bold,
                    italic=span.italic,
                    code=span.code,
                )
            )
            if span.code:
                token_width = _measure_piece_width(painter, span.text, font_kind, is_code=True)
                total_width += token_width
                widest_token = max(widest_token, token_width)
            else:
                span_width = _measure_piece_width(painter, span.text, font_kind, is_code=False)
                total_width += span_width
                for word in span.text.split():
                    widest_token = max(
                        widest_token, _measure_piece_width(painter, word, font_kind, is_code=False)
                    )
        return total_width + 2 * cell_pad_x, widest_token + 2 * cell_pad_x

    for col_index, header_spans in enumerate(block.headers):
        cell_natural, cell_minimum = _cell_widths(header_spans, is_header=True)
        natural_widths[col_index] = max(natural_widths[col_index], cell_natural)
        minimum_widths[col_index] = max(minimum_widths[col_index], cell_minimum)
    for row in block.rows:
        for col_index, cell_spans in enumerate(row[:column_count]):
            cell_natural, cell_minimum = _cell_widths(cell_spans, is_header=False)
            natural_widths[col_index] = max(natural_widths[col_index], cell_natural)
            minimum_widths[col_index] = max(minimum_widths[col_index], cell_minimum)

    total_natural = sum(natural_widths)
    total_minimum = sum(minimum_widths)
    if total_natural <= usable_width:
        column_widths = list(natural_widths)
        extra = usable_width - total_natural
        if extra > 0:
            per_column = extra // column_count
            remainder = extra % column_count
            for col_index in range(column_count):
                column_widths[col_index] += per_column + (1 if col_index < remainder else 0)
    elif total_minimum <= usable_width:
        column_widths = list(minimum_widths)
        remaining = usable_width - total_minimum
        extras = [
            max(0, natural_widths[col_index] - minimum_widths[col_index])
            for col_index in range(column_count)
        ]
        total_extra = sum(extras)
        if remaining > 0 and total_extra > 0:
            for col_index in range(column_count):
                column_widths[col_index] += int(remaining * extras[col_index] / total_extra)
        diff = usable_width - sum(column_widths)
        if column_widths:
            column_widths[-1] += diff
    else:
        floor_width = max(painter.scaled_pixels(28), usable_width // max(column_count * 2, 1))
        column_widths = [
            max(floor_width, int(usable_width * width / max(1, total_minimum)))
            for width in minimum_widths
        ]
        diff = usable_width - sum(column_widths)
        if column_widths:
            column_widths[-1] = max(floor_width, column_widths[-1] + diff)

    def _measure_row(
        row_cells: tuple[tuple[InlineSpan, ...], ...], *, is_header: bool
    ) -> MeasuredTableRow:
        measured_cells: list[MeasuredTableCell] = []
        row_text_height = 0
        for col_index in range(column_count):
            spans = row_cells[col_index] if col_index < len(row_cells) else ()
            alignment = block.alignments[col_index] if col_index < len(block.alignments) else 'left'
            inner_col_width = max(12, column_widths[col_index] - 2 * cell_pad_x)
            wrapped = _wrap_spans(painter, spans, inner_col_width, force_bold=is_header)
            cell_height = sum(line.height for line in wrapped)
            row_text_height = max(row_text_height, cell_height)
            measured_cells.append(MeasuredTableCell(lines=wrapped, alignment=alignment))
        return MeasuredTableRow(
            cells=tuple(measured_cells), height=row_text_height + 2 * cell_pad_y
        )

    measured_header = _measure_row(block.headers, is_header=True)
    measured_rows = tuple(_measure_row(row, is_header=False) for row in block.rows)
    total_height = 1 + measured_header.height + sum(row.height + 1 for row in measured_rows) + 1
    return MeasuredTable(
        column_widths=tuple(column_widths),
        header=measured_header,
        rows=measured_rows,
        height=total_height,
        start_line=block.start_line,
        end_line=block.end_line,
    )


def measure_markdown(
    painter: Painter,
    blocks: Sequence[MarkdownBlock],
    max_width: int,
    *,
    wrap_cache: WrapCache | None = None,
    diagram_source_keys: AbstractSet[str] | None = None,
) -> MeasuredMarkdown:
    safe_width = max(40, max_width)
    active_cache = wrap_cache if wrap_cache is not None else {}
    block_gap = painter.scaled_pixels(8)
    list_item_gap = painter.scaled_pixels(3)
    indent_step = painter.scaled_pixels(16)
    quote_bar_width = painter.scaled_pixels(3)
    quote_pad_left = painter.scaled_pixels(10)
    quote_pad_right = painter.scaled_pixels(8)
    quote_pad_y = painter.scaled_pixels(6)

    measured_blocks: list[MeasuredBlock] = []
    total_height = 0

    for block_index, block in enumerate(blocks):
        if block_index > 0:
            total_height += block_gap

        if isinstance(block, HeadingBlock):
            lines = _wrap_spans(
                painter, block.spans, safe_width, heading_level=block.level, wrap_cache=active_cache
            )
            height = sum(line.height for line in lines)
            if block.level == 1:
                height += painter.scaled_pixels(5)
            measured_blocks.append(
                MeasuredHeading(
                    level=block.level,
                    lines=lines,
                    height=height,
                    start_line=block.start_line,
                    end_line=block.end_line,
                )
            )
            total_height += height

        elif isinstance(block, ParagraphBlock):
            all_lines: list[MeasuredLine] = []
            for source_line in block.lines:
                all_lines.extend(
                    _wrap_spans(painter, source_line, safe_width, wrap_cache=active_cache)
                )
            lines_tuple = tuple(all_lines)
            height = sum(line.height for line in lines_tuple)
            measured_blocks.append(
                MeasuredParagraph(
                    lines=lines_tuple,
                    height=height,
                    start_line=block.start_line,
                    end_line=block.end_line,
                )
            )
            total_height += height

        elif isinstance(block, CodeBlock):
            code_lines = block.lines
            if block.display_language.strip().lower() == 'mermaid' and code_lines:
                raw_source = '\n'.join(code_lines)
                parsed_diagram = parse_mermaid(raw_source)
                if parsed_diagram is not None:
                    d_key = diagram_source_key(raw_source)
                    show_source = diagram_source_keys is not None and d_key in diagram_source_keys
                    laid_out, height, fit_scale = measure_diagram_block(
                        painter, parsed_diagram, code_lines, safe_width, show_source=show_source
                    )
                    source_tokens = (
                        tuple(tokenize(code_line, block.language) for code_line in code_lines)
                        if show_source
                        else ()
                    )
                    measured_blocks.append(
                        MeasuredDiagram(
                            diagram=parsed_diagram,
                            laid_out=laid_out,
                            fit_scale=fit_scale,
                            lines=code_lines,
                            tokens=source_tokens,
                            diagram_key=d_key,
                            show_source=show_source,
                            height=height,
                            start_line=block.start_line,
                            end_line=block.end_line,
                        )
                    )
                    total_height += height
                    continue
            precomputed_tokens = tuple(
                tokenize(code_line, block.language) for code_line in code_lines
            )
            height = measure_code_block_height(painter, len(code_lines))
            measured_blocks.append(
                MeasuredCode(
                    language=block.language,
                    display_language=block.display_language,
                    lines=code_lines,
                    tokens=precomputed_tokens,
                    height=height,
                    start_line=block.start_line,
                    end_line=block.end_line,
                )
            )
            total_height += height

        elif isinstance(block, ListBlock):
            measured_items: list[MeasuredListItem] = []
            list_height = 0
            for item_index, item in enumerate(block.items):
                if item_index > 0:
                    list_height += list_item_gap
                indent_px = item.indent * indent_step
                if item.checked is not None:
                    marker_text = ''
                    marker_width = painter.scaled_pixels(18)
                elif item.marker in ('-', '*', '+'):
                    marker_text = _BULLET_GLYPHS[item.indent % len(_BULLET_GLYPHS)]
                    marker_width = painter.scaled_pixels(14)
                else:
                    marker_text = item.marker
                    marker_width = max(
                        painter.scaled_pixels(20),
                        painter.text_width(marker_text, small=True) + painter.scaled_pixels(6),
                    )
                available_text_width = max(24, safe_width - indent_px - marker_width)
                wrapped = _wrap_spans(painter, item.spans, available_text_width)
                item_height = sum(line.height for line in wrapped)
                measured_items.append(
                    MeasuredListItem(
                        marker=marker_text,
                        indent=item.indent,
                        checked=item.checked,
                        marker_width=marker_width,
                        lines=wrapped,
                        height=item_height,
                        source_line=item.source_line,
                    )
                )
                list_height += item_height
            measured_blocks.append(
                MeasuredList(
                    items=tuple(measured_items),
                    height=list_height,
                    start_line=block.start_line,
                    end_line=block.end_line,
                )
            )
            total_height += list_height

        elif isinstance(block, QuoteBlock):
            inner_width = max(24, safe_width - quote_bar_width - quote_pad_left - quote_pad_right)
            inner_measured = measure_markdown(
                painter,
                block.blocks,
                inner_width,
                wrap_cache=active_cache,
                diagram_source_keys=diagram_source_keys,
            )
            height = inner_measured.height + 2 * quote_pad_y
            measured_blocks.append(
                MeasuredQuote(
                    inner=inner_measured,
                    height=height,
                    start_line=block.start_line,
                    end_line=block.end_line,
                )
            )
            total_height += height

        elif isinstance(block, RuleBlock):
            height = painter.scaled_pixels(10)
            measured_blocks.append(
                MeasuredRule(height=height, start_line=block.start_line, end_line=block.end_line)
            )
            total_height += height

        elif isinstance(block, TableBlock):
            measured_table = _measure_table(painter, block, safe_width)
            measured_blocks.append(measured_table)
            total_height += measured_table.height

    return _assign_markdown_offsets(
        MeasuredMarkdown(blocks=tuple(measured_blocks), height=total_height)
    )


def _assign_markdown_offsets(measured: MeasuredMarkdown) -> MeasuredMarkdown:
    parts: list[str] = []
    cursor = 0

    def _append(segment: str) -> tuple[int, int]:
        nonlocal cursor
        start = cursor
        if segment:
            parts.append(segment)
            cursor += len(segment)
        return (start, cursor)

    def _stamp_lines(
        lines: tuple[MeasuredLine, ...], *, newline_between_lines: bool = False
    ) -> tuple[MeasuredLine, ...]:
        stamped_lines: list[MeasuredLine] = []
        last_char = ''
        for line_index, line in enumerate(lines):
            if line_index > 0 and line.runs:
                first_text = line.runs[0].text
                if newline_between_lines:
                    _append('\n')
                    last_char = '\n'
                elif (
                    not line.continued_without_space
                    and last_char
                    and not last_char.isspace()
                    and first_text
                    and not first_text[0].isspace()
                ):
                    _append(' ')
                    last_char = ' '
            stamped_runs: list[MeasuredRun] = []
            for run in line.runs:
                start, end = _append(run.text)
                if run.text:
                    last_char = run.text[-1]
                stamped_runs.append(
                    MeasuredRun(
                        text=run.text,
                        width=run.width,
                        font_kind=run.font_kind,
                        bold=run.bold,
                        italic=run.italic,
                        code=run.code,
                        strikethrough=run.strikethrough,
                        link_url=run.link_url,
                        ide_link=run.ide_link,
                        text_start=start,
                        text_end=end,
                    )
                )
            stamped_lines.append(
                MeasuredLine(
                    runs=tuple(stamped_runs),
                    width=line.width,
                    height=line.height,
                    continued_without_space=line.continued_without_space,
                )
            )
        return tuple(stamped_lines)

    def _stamp_blocks(blocks: tuple[MeasuredBlock, ...]) -> tuple[MeasuredBlock, ...]:
        stamped_blocks: list[MeasuredBlock] = []
        for block in blocks:
            if isinstance(block, MeasuredHeading):
                if cursor > 0:
                    _append('\n')
                stamped_blocks.append(
                    MeasuredHeading(
                        level=block.level,
                        lines=_stamp_lines(block.lines),
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                    )
                )
            elif isinstance(block, MeasuredParagraph):
                if cursor > 0:
                    _append('\n')
                stamped_blocks.append(
                    MeasuredParagraph(
                        lines=_stamp_lines(block.lines),
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                    )
                )
            elif isinstance(block, MeasuredCode):
                if cursor > 0:
                    _append('\n')
                code_spans: list[tuple[int, int]] = []
                for line_index, code_line in enumerate(block.lines):
                    if line_index > 0:
                        _append('\n')
                    code_spans.append(_append(code_line))
                stamped_blocks.append(
                    MeasuredCode(
                        language=block.language,
                        display_language=block.display_language,
                        lines=block.lines,
                        tokens=block.tokens,
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                        line_spans=tuple(code_spans),
                    )
                )
            elif isinstance(block, MeasuredDiagram):
                diagram_spans: list[tuple[int, int]] = []
                if block.show_source and block.lines:
                    if cursor > 0:
                        _append('\n')
                    for line_index, code_line in enumerate(block.lines):
                        if line_index > 0:
                            _append('\n')
                        diagram_spans.append(_append(code_line))
                stamped_blocks.append(
                    MeasuredDiagram(
                        diagram=block.diagram,
                        laid_out=block.laid_out,
                        fit_scale=block.fit_scale,
                        lines=block.lines,
                        tokens=block.tokens,
                        diagram_key=block.diagram_key,
                        show_source=block.show_source,
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                        line_spans=tuple(diagram_spans),
                    )
                )
            elif isinstance(block, MeasuredList):
                stamped_items: list[MeasuredListItem] = []
                for item in block.items:
                    if cursor > 0:
                        _append('\n')
                    stamped_items.append(
                        MeasuredListItem(
                            marker=item.marker,
                            indent=item.indent,
                            checked=item.checked,
                            marker_width=item.marker_width,
                            lines=_stamp_lines(item.lines),
                            height=item.height,
                            source_line=item.source_line,
                        )
                    )
                stamped_blocks.append(
                    MeasuredList(
                        items=tuple(stamped_items),
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                    )
                )
            elif isinstance(block, MeasuredQuote):
                quote_start = cursor
                inner_stamped_blocks = _stamp_blocks(block.inner.blocks)
                inner_plain = ''.join(parts)[quote_start:cursor]
                stamped_blocks.append(
                    MeasuredQuote(
                        inner=MeasuredMarkdown(
                            blocks=inner_stamped_blocks,
                            height=block.inner.height,
                            plain_text=inner_plain,
                        ),
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                    )
                )
            elif isinstance(block, MeasuredRule):
                stamped_blocks.append(block)
            elif isinstance(block, MeasuredTable):

                def _stamp_row(row: MeasuredTableRow) -> MeasuredTableRow:
                    stamped_cells: list[MeasuredTableCell] = []
                    for cell_index, cell in enumerate(row.cells):
                        if cell_index > 0:
                            _append('\t')
                        stamped_cells.append(
                            MeasuredTableCell(
                                lines=_stamp_lines(cell.lines), alignment=cell.alignment
                            )
                        )
                    return MeasuredTableRow(cells=tuple(stamped_cells), height=row.height)

                if cursor > 0:
                    _append('\n')
                stamped_header = _stamp_row(block.header)
                stamped_rows: list[MeasuredTableRow] = []
                for body_row in block.rows:
                    _append('\n')
                    stamped_rows.append(_stamp_row(body_row))
                stamped_blocks.append(
                    MeasuredTable(
                        column_widths=block.column_widths,
                        header=stamped_header,
                        rows=tuple(stamped_rows),
                        height=block.height,
                        start_line=block.start_line,
                        end_line=block.end_line,
                    )
                )
        return tuple(stamped_blocks)

    updated_blocks = _stamp_blocks(measured.blocks)
    return MeasuredMarkdown(
        blocks=updated_blocks, height=measured.height, plain_text=''.join(parts)
    )


_MARKDOWN_PARSE_CACHE_LIMIT = 128
_MARKDOWN_MEASURE_CACHE_LIMIT = 192


def parse_markdown_cached(
    painter: Painter, text: str, *, reflow_paragraphs: bool = False
) -> tuple[MarkdownBlock, ...]:
    """Parse Markdown blocks with LRU caching on ``painter``."""
    parse_key: object = (text, reflow_paragraphs) if reflow_paragraphs else text
    cached_blocks = painter._markdown_parse_cache.get(parse_key)
    if cached_blocks is not None:
        painter._markdown_parse_cache.move_to_end(parse_key)
        return cached_blocks  # type: ignore[return-value]
    blocks = parse_markdown(text, reflow_paragraphs=reflow_paragraphs)
    if len(painter._markdown_parse_cache) >= _MARKDOWN_PARSE_CACHE_LIMIT:
        painter._markdown_parse_cache.popitem(last=False)
    painter._markdown_parse_cache[parse_key] = blocks
    return blocks


def measure_markdown_text(
    painter: Painter,
    text: str,
    width: int,
    *,
    wrap_cache: WrapCache | None = None,
    diagram_source_keys: AbstractSet[str] | None = None,
    reflow_paragraphs: bool = False,
) -> MeasuredMarkdown:
    """Parse and measure raw Markdown with LRU caching on ``painter``."""
    safe_width = max(40, int(width))
    diagram_key = (
        frozenset(diagram_source_keys) if diagram_source_keys and 'mermaid' in text.lower() else ()
    )
    measure_key = (text, safe_width, painter.scale, diagram_key, reflow_paragraphs)
    cached_measure = painter._markdown_measure_cache.get(measure_key)
    if isinstance(cached_measure, MeasuredMarkdown):
        painter._markdown_measure_cache.move_to_end(measure_key)
        return cached_measure

    blocks = parse_markdown_cached(painter, text, reflow_paragraphs=reflow_paragraphs)
    measured = measure_markdown(
        painter, blocks, safe_width, wrap_cache=wrap_cache, diagram_source_keys=diagram_source_keys
    )
    if len(painter._markdown_measure_cache) >= _MARKDOWN_MEASURE_CACHE_LIMIT:
        painter._markdown_measure_cache.popitem(last=False)
    painter._markdown_measure_cache[measure_key] = measured
    return measured
