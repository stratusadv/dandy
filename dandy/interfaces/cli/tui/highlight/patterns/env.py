from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('env', 'dotenv', '.env')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*+',
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'\$\{[^}\n]++\}|\$[A-Za-z_]\w*+',
    key=r'(?<![\w.-])[A-Za-z_][\w.-]*+(?=[ \t]*+=)',
    keywords=('export',),
    constants=('true', 'false', 'TRUE', 'FALSE'),
)
