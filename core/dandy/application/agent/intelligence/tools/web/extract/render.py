"""Render extracted blocks as markdown or as markup-free text."""

import re

from dandy.application.agent.intelligence.tools.web.extract.blocks import Block

_STRIP_MARKUP_PATTERNS: tuple[tuple[str, str], ...] = (
    (r'!\[([^]]*)]\(([^)]*)\)', r'\1 (\2)'),
    (r'\[([^]]*)]\(([^)]*)\)', r'\1 (\2)'),
    (r'`([^`]*)`', r'\1'),
    (r'\*\*([^*]*)\*\*', r'\1'),
    (r'\*([^*]*)\*', r'\1'),
)


def _squeeze(text: str) -> str:
    """Trim leading and trailing blank lines; no run of blanks ever exceeds two.

    Blank lines inside a fenced code block are content, so the collapse only
    applies outside fences.
    """
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    kept: list[str] = []
    blanks = 0
    in_fence = False

    for line in lines:
        if line.lstrip().startswith('```'):
            in_fence = not in_fence

        if not line:
            blanks += 1

            if blanks > 1 and not in_fence:
                continue

        else:
            blanks = 0

        kept.append(line)

    while kept and not kept[0]:
        kept.pop(0)

    while kept and not kept[-1]:
        kept.pop()

    return '\n'.join(kept)


def _strip_inline_markup(text: str) -> str:
    for pattern, replacement in _STRIP_MARKUP_PATTERNS:
        text = re.sub(pattern, replacement, text)

    return text


def _list_marker_index(block: Block, previous: Block | None, running: int) -> int:
    """The list marker number: continuing a run counts on, a new run restarts."""
    continues_run = (
        previous is not None and previous.kind == block.kind and previous.depth == block.depth
    )

    return running + 1 if continues_run else 1


def render_markdown(blocks: list[Block]) -> str:
    """Render extracted blocks as markdown."""
    lines: list[str] = []
    counters: list[int] = []

    for index, block in enumerate(blocks):
        is_list_item = block.kind in ('bullet', 'ordered')
        is_table = block.kind == 'row'
        previous = blocks[index - 1] if index else None
        previous_is_list = previous is not None and previous.kind in ('bullet', 'ordered')
        continues_group = (is_list_item and previous_is_list) or (
            is_table and previous is not None and previous.kind == 'row'
        )

        if lines and not continues_group:
            lines.append('')

        if is_table:
            counters = []
            lines.extend(_render_table_row(block, previous))
            continue

        if is_list_item:
            while len(counters) <= block.depth:
                counters.append(0)

            del counters[block.depth + 1 :]

            counters[block.depth] = _list_marker_index(block, previous, counters[block.depth])
            marker = f'{counters[block.depth]}. ' if block.kind == 'ordered' else '- '
            lines.append(f'{"  " * block.depth}{marker}{block.text}')
            continue

        counters = []

        if block.kind == 'rule':
            lines.append('---')
        elif block.kind == 'code':
            lines.extend(['```', block.text, '```'])
        elif block.kind == 'heading':
            lines.append(f'{"#" * block.level} {block.text}')
        elif block.kind == 'quote':
            lines.append(f'> {block.text}')
        else:
            lines.append(block.text)

    return _squeeze('\n'.join(lines))


def _render_table_row(block: Block, previous: Block | None) -> list[str]:
    """Render one table row, emitting the header separator after the first one."""
    cells = [cell or ' ' for cell in block.cells]
    row = '| ' + ' | '.join(cells) + ' |'

    if previous is None or previous.kind != 'row':
        return [row, '|' + '---|' * len(cells)]

    return [row]


def render_plain_text(blocks: list[Block]) -> str:
    """Render extracted blocks as markup-free text with its structure kept."""
    lines: list[str] = []
    counters: list[int] = []

    for index, block in enumerate(blocks):
        is_list_item = block.kind in ('bullet', 'ordered')
        previous = blocks[index - 1] if index else None
        previous_is_list = previous is not None and previous.kind in ('bullet', 'ordered')

        if lines and not (is_list_item and previous_is_list):
            lines.append('')

        if block.kind == 'row':
            counters = []
            lines.append(' | '.join(cell for cell in block.cells if cell))
            continue

        text = _strip_inline_markup(block.text)

        if block.kind == 'rule':
            counters = []

            if lines:
                lines.pop()

        elif block.kind == 'code':
            counters = []
            lines.extend(block.text.split('\n'))

        elif block.kind == 'heading':
            counters = []
            lines.append(text)

        elif block.kind == 'quote':
            counters = []
            lines.append(f'"{text}"')

        elif is_list_item:
            while len(counters) <= block.depth:
                counters.append(0)

            del counters[block.depth + 1 :]

            counters[block.depth] = _list_marker_index(block, previous, counters[block.depth])
            marker = f'{counters[block.depth]}. ' if block.kind == 'ordered' else '- '
            lines.append(f'{"  " * block.depth}{marker}{text}')

        else:
            counters = []
            lines.append(text)

    return _squeeze('\n'.join(lines))
