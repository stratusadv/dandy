import logging
import re
from pathlib import Path

from dandy.domain.prompt.prompt import Prompt
from dandy.shared.files import file_exists, read_from_file

AGENTS_MD_HEADING_DEMOTE_LEVELS = 2
MAX_AGENTS_MD_BYTES = 32 * 1024
AGENTS_MD_TRUNCATION_NOTICE = (
    '[AGENTS.md truncated at 32 KB; read AGENTS.md directly for the remaining instructions.]'
)

_HEADING_PATTERN = re.compile(r'^(#{1,6})(\s.*)?$')
_FENCE_PATTERN = re.compile(r'^\s{0,3}(`{3,}|~{3,})')
_MAX_HEADING_LEVEL = 6
_logger = logging.getLogger(__name__)


def _join_preserving_trailing_newline(lines: list[str], original: str) -> str:
    joined = '\n'.join(lines)

    if original.endswith('\n') and not joined.endswith('\n'):
        joined += '\n'

    return joined


def strip_leading_title(markdown: str) -> str:
    """The markdown with a single leading ATX H1 line (and following blanks) removed.

    Only an H1 that is the document's first content line and sits outside a
    code fence counts: AGENTS.md files commonly open with a ``# Title`` that
    only restates the file name, which the embedding section heading already
    carries.
    """
    lines = markdown.splitlines()

    if not lines:
        return markdown

    index = 0

    while index < len(lines) and not lines[index].strip():
        index += 1

    if index >= len(lines) or _FENCE_PATTERN.match(lines[index]):
        return markdown

    match = _HEADING_PATTERN.match(lines[index])

    if match is None or match.group(1) != '#':
        return markdown

    rest = lines[index + 1 :]

    while rest and not rest[0].strip():
        rest.pop(0)

    return _join_preserving_trailing_newline(rest, markdown)


def demote_markdown_headings(markdown: str, levels: int = AGENTS_MD_HEADING_DEMOTE_LEVELS) -> str:
    """Shift every ATX heading down by ``levels`` levels (clamped at six ``#``).

    Lines inside fenced code blocks (``` or ~~~) are left byte-identical, so
    commented shell or python examples never gain stray ``#`` characters.
    """
    demoted: list[str] = []
    in_fence = False

    for line in markdown.splitlines():
        fence_match = _FENCE_PATTERN.match(line)

        if fence_match:
            in_fence = not in_fence
            demoted.append(line)
            continue

        match = None if in_fence else _HEADING_PATTERN.match(line)

        if match is None:
            demoted.append(line)
            continue

        level = min(len(match.group(1)) + levels, _MAX_HEADING_LEVEL)
        demoted.append(f'{"#" * level}{match.group(2) or ""}')

    return _join_preserving_trailing_newline(demoted, markdown)


def _find_open_fence(markdown: str) -> str | None:
    open_fence: str | None = None

    for line in markdown.splitlines():
        fence_match = _FENCE_PATTERN.match(line)
        if fence_match is None:
            continue
        fence_marker = fence_match.group(1)
        if open_fence is None:
            open_fence = fence_marker
        elif fence_marker[0] == open_fence[0] and len(fence_marker) >= len(open_fence):
            open_fence = None

    return open_fence


def _truncate_to_line_boundary(raw_bytes: bytes) -> str:
    decoded_text = raw_bytes.decode('utf-8', errors='ignore')

    if '\n' in decoded_text:
        decoded_text = decoded_text.rsplit('\n', maxsplit=1)[0]

    return decoded_text.strip()


def read_agents_md(agents_md_path: Path) -> str | None:
    """The project's AGENTS.md content, or None when the file is missing or blank."""
    if not file_exists(agents_md_path):
        return None

    try:
        file_size_bytes = agents_md_path.stat().st_size
        if file_size_bytes > MAX_AGENTS_MD_BYTES:
            _logger.warning(
                'AGENTS.md at %s is %d bytes (limit %d bytes); truncating to line boundary.',
                agents_md_path,
                file_size_bytes,
                MAX_AGENTS_MD_BYTES,
            )
            with agents_md_path.open('rb') as file_handle:
                truncated_body = _truncate_to_line_boundary(file_handle.read(MAX_AGENTS_MD_BYTES))
            if not truncated_body:
                return None
            open_fence = _find_open_fence(truncated_body)
            if open_fence is not None:
                truncated_body = f'{truncated_body}\n{open_fence}'
            return f'{truncated_body}\n\n{AGENTS_MD_TRUNCATION_NOTICE}'
    except OSError:
        return None

    agents_md = read_from_file(agents_md_path).strip()

    return agents_md or None


def agents_md_section(agents_md: str) -> Prompt:
    """The AGENTS.md content as the Project Instructions body for the system prompt.

    The document's own leading title is dropped and its headings are demoted
    so the embedded tree always nests under the ``## Project Instructions``
    heading that wraps it, never competing with the agent's own sections.
    The framing sentence lives with that wrapper in the system prompt
    template.
    """
    content = demote_markdown_headings(
        strip_leading_title(agents_md), levels=AGENTS_MD_HEADING_DEMOTE_LEVELS
    )

    return Prompt().text(content)
