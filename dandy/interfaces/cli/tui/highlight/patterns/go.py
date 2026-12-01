from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    C_COMMENT,
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('go', 'golang')

PATTERN = build_code_pattern(
    comment=C_COMMENT,
    string=rf'`[^`]*`|{DOUBLE_STRING}|{SINGLE_STRING}',
    keywords=(
        'break',
        'case',
        'chan',
        'const',
        'continue',
        'default',
        'defer',
        'else',
        'fallthrough',
        'for',
        'func',
        'go',
        'goto',
        'if',
        'import',
        'interface',
        'map',
        'package',
        'range',
        'return',
        'select',
        'struct',
        'switch',
        'type',
        'var',
    ),
    constants=('true', 'false', 'nil', 'iota'),
)
