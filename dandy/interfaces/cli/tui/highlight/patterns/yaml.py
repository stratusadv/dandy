from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('yaml', 'yml')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*+',
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    key=r'(?<![\w.-])[A-Za-z_][\w.-]*+(?=[ \t]*+:(?:\s|$))',
    constants=('true', 'false', 'null', 'yes', 'no'),
)
