from dandy_ide.domain.discover import IdeLink
from dandy_ide.domain.markdown import (
    CodeBlock,
    HeadingBlock,
    InlineSpan,
    ListBlock,
    ParagraphBlock,
    QuoteBlock,
    RuleBlock,
    TableBlock,
    parse_inline,
    parse_markdown,
)


def test_parse_inline_handles_emphasis_code_strikethrough_and_escapes():
    spans = parse_inline(
        r"Plain **bold** *italic* ***both*** ~~gone~~ `inline_code` \*literal\*"
    )
    assert spans == (
        InlineSpan(text="Plain "),
        InlineSpan(text="bold", bold=True),
        InlineSpan(text=" "),
        InlineSpan(text="italic", italic=True),
        InlineSpan(text=" "),
        InlineSpan(text="both", bold=True, italic=True),
        InlineSpan(text=" "),
        InlineSpan(text="gone", strikethrough=True),
        InlineSpan(text=" "),
        InlineSpan(text="inline_code", code=True),
        InlineSpan(text=" *literal*"),
    )


def test_parse_inline_preserves_snake_case_underscores():
    spans = parse_inline("Call my_helper_func and keep __dunder__ intact_now")
    assert all(not span.italic for span in spans)
    assert "".join(span.text for span in spans) == (
        "Call my_helper_func and keep dunder intact_now"
    )
    assert any(span.text == "dunder" and span.bold for span in spans)

    isolated = parse_inline("Use _italic_ and snake_case_name together.")
    assert isolated == (
        InlineSpan(text="Use "),
        InlineSpan(text="italic", italic=True),
        InlineSpan(text=" and snake_case_name together."),
    )


def test_parse_inline_supports_multi_backtick_code_and_links():
    spans = parse_inline(
        "Inspect [`code_view.py`](ide://file/dandy_ide/code_view.py#L42), "
        "[Docs](https://example.com/a_(b)), and `` code with `tick` ``."
    )
    expected_link = IdeLink(
        label="code_view.py",
        kind="file",
        target="dandy_ide/code_view.py",
        line=42,
    )
    assert spans[1] == InlineSpan(
        text="code_view.py",
        code=True,
        link_url="ide://file/dandy_ide/code_view.py#L42",
        ide_link=expected_link,
    )
    assert spans[3] == InlineSpan(
        text="Docs",
        link_url="https://example.com/a_(b)",
        ide_link=None,
    )
    assert spans[5] == InlineSpan(text="code with `tick`", code=True)


def test_parse_markdown_headings_rules_paragraphs_and_line_breaks():
    doc = (
        "# Top Heading ##\n\n"
        "### Third Level\n\n"
        "First line\n"
        "Second line\n\n"
        "---\n"
    )
    blocks = parse_markdown(doc)
    assert len(blocks) == 4
    assert blocks[0] == HeadingBlock(level=1, spans=(InlineSpan(text="Top Heading"),))
    assert blocks[1] == HeadingBlock(level=3, spans=(InlineSpan(text="Third Level"),))
    assert blocks[2] == ParagraphBlock(
        lines=(
            (InlineSpan(text="First line"),),
            (InlineSpan(text="Second line"),),
        )
    )
    assert blocks[3] == RuleBlock()


def test_parse_markdown_fenced_code_blocks_resolve_language_and_handle_unclosed():
    doc = (
        "```py title=sample.py\n"
        "def add(a, b):\n"
        "    return a + b\n"
        "```\n\n"
        "~~~typescript\n"
        "const x: number = 1;\n"
    )
    blocks = parse_markdown(doc)
    assert len(blocks) == 2
    assert blocks[0] == CodeBlock(
        language="python",
        display_language="py",
        lines=("def add(a, b):", "    return a + b"),
    )
    assert blocks[1] == CodeBlock(
        language="javascript",
        display_language="typescript",
        lines=("const x: number = 1;",),
    )


def test_parse_markdown_backtick_info_string_stays_inline_code():
    blocks = parse_markdown("```inline```")
    assert blocks == (
        ParagraphBlock(lines=((InlineSpan(text="inline", code=True),),)),
    )


def test_parse_markdown_lists_task_checkboxes_and_blockquotes():
    doc = (
        "- [x] Done item\n"
        "- [ ] Pending item\n"
        "  - Nested **detail**\n\n"
        "1. First step\n"
        "2. Second step\n\n"
        "> Quoted *insight*\n"
        "> > Nested quote\n"
    )
    blocks = parse_markdown(doc)
    assert len(blocks) == 3

    unordered = blocks[0]
    assert isinstance(unordered, ListBlock)
    assert unordered.ordered is False
    assert [item.checked for item in unordered.items] == [True, False, None]
    assert [item.indent for item in unordered.items] == [0, 0, 1]
    assert unordered.items[2].spans == (
        InlineSpan(text="Nested "),
        InlineSpan(text="detail", bold=True),
    )

    ordered = blocks[1]
    assert isinstance(ordered, ListBlock)
    assert ordered.ordered is True
    assert [item.marker for item in ordered.items] == ["1.", "2."]

    quote = blocks[2]
    assert isinstance(quote, QuoteBlock)
    assert len(quote.blocks) == 2
    assert isinstance(quote.blocks[0], ParagraphBlock)
    assert isinstance(quote.blocks[1], QuoteBlock)


def test_parse_markdown_pipe_table_with_alignments_and_escaped_pipes():
    doc = (
        "| Name | Role | Count |\n"
        "| :--- | :---: | ---: |\n"
        "| `alpha` | A \\| B | 3 |\n"
        "| **beta** | C |\n"
    )
    blocks = parse_markdown(doc)
    assert len(blocks) == 1
    table = blocks[0]
    assert isinstance(table, TableBlock)
    assert table.alignments == ("left", "center", "right")
    assert len(table.headers) == 3
    assert len(table.rows) == 2
    assert table.rows[0][0] == (InlineSpan(text="alpha", code=True),)
    assert table.rows[0][1] == (InlineSpan(text="A | B"),)
    assert table.rows[1][2] == ()


def test_parse_markdown_handles_empty_and_unclosed_delimiters_safely():
    assert parse_markdown("") == ()
    assert parse_markdown("   \n\n  ") == ()
    pathological = "* " * 40 + "**unclosed " + "`still open"
    blocks = parse_markdown(pathological)
    assert len(blocks) >= 1
