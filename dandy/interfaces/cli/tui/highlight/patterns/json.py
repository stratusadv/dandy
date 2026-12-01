import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import C_COMMENT, DOUBLE_STRING, word_group

ALIASES = ('json', 'jsonc')

PATTERN = re.compile(
    '|'.join(
        [
            f'(?P<comment>{C_COMMENT})',
            rf'(?P<key>{DOUBLE_STRING})(?=\s*:)',
            f'(?P<string>{DOUBLE_STRING})',
            f'(?P<constant>{word_group(("true", "false", "null"))})',
            r'(?P<number>-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)',
        ]
    )
)
