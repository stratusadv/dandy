from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('toml',)

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=rf'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'\[\[?[^\]\n]+\]\]?',
    key=r'[A-Za-z_][\w.-]*(?=[ \t]*=)',
    constants=('true', 'false'),
)
