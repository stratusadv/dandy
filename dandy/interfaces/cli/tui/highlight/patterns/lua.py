from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('lua',)

PATTERN = build_code_pattern(
    comment=r'--\[\[(?:[^\]]++|\](?!\]))*+\]\]|--[^\n]*+',
    string=rf'\[\[(?:[^\]]++|\](?!\]))*+\]\]|{DOUBLE_STRING}|{SINGLE_STRING}',
    keywords=(
        'and',
        'break',
        'do',
        'else',
        'elseif',
        'end',
        'for',
        'function',
        'goto',
        'if',
        'in',
        'local',
        'not',
        'or',
        'repeat',
        'return',
        'then',
        'until',
        'while',
    ),
    constants=('true', 'false', 'nil', 'self'),
)
