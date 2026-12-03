from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    C_COMMENT,
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('css', 'scss', 'less')

PATTERN = build_code_pattern(
    comment=C_COMMENT,
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'@[A-Za-z-]++',
    key=r'(?<![A-Za-z-])[A-Za-z-]++(?=\s*+:)',
    number=r'#[0-9a-fA-F]{3,8}\b|\b\d++(?:\.\d++)?(?:px|em|rem|%|vh|vw|s|ms|deg)?\b',
)
