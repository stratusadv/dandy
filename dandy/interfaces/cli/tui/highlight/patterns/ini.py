import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('ini', 'cfg', 'conf', 'editorconfig')

PATTERN = build_code_pattern(
    comment=r'[#;][^\n]*',
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'\[[^\]\n]+\]',
    key=r'^[ \t]*[A-Za-z_*][\w.-]*(?=[ \t]*[=:])',
    constants=('true', 'false', 'yes', 'no', 'on', 'off'),
    flags=re.MULTILINE,
)
