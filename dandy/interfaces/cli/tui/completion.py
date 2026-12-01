from blessed import Terminal

from dandy.interfaces.cli.commands import commands_matching_prefix
from dandy.interfaces.cli.tui.input_buffer import InputBuffer


def command_matches(text: str) -> list[str]:
    """Every command name matching the typed text, or none when it is not a command."""
    if not text.startswith('/') or ' ' in text or '\t' in text:
        return []

    prefix = text[1:].lower()

    return [command.name for command in commands_matching_prefix(prefix)]


def completion_for(buffer: InputBuffer) -> str | None:
    """The text tab completes a command word to, or None when there is nothing to complete.

    A unique match completes fully; several matches complete to their longest
    common prefix (so a one-letter short reaches its full name and an ambiguous
    prefix stops at what every match shares).
    """
    matches = command_matches(buffer.text)

    if not matches:
        return None

    prefix = buffer.text[1:].lower()

    if len(matches) == 1:
        return f'/{matches[0]}'

    common = matches[0]

    for match in matches[1:]:
        while not match.startswith(common):
            common = common[:-1]

    if common == prefix:
        return None

    return f'/{common}'


def suggestion_text(
    term: Terminal, text: str, prefix_cells: int, available_cells: int
) -> tuple[str, str]:
    """The grey command suggestion for a typed input: (plain text, styled text).

    Both are empty when the input is not a command word, when nothing matches, or
    when the whole line (prefix + input + suggestion) would not fit the terminal
    width — the same suppression rule the inline suggestion always used.
    """
    matches = command_matches(text)

    if not matches:
        return '', ''

    plain = '  ' + '   '.join(f'/{match}' for match in matches)

    if prefix_cells + term.length(text + plain) > available_cells:
        return '', ''

    return plain, term.grey(plain)
