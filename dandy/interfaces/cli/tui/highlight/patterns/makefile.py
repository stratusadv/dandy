import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('make', 'makefile', 'just', 'justfile')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'\$\([^)\n]+\)|\$\{[^}\n]+\}|\{\{[^}\n]+\}\}|\$[@<^*?]',
    key=r'^[A-Za-z_][\w.-]*(?=[ \t]*[:?+]?=|[ \t]*:)',
    keywords=(
        'alias',
        'define',
        'else',
        'endef',
        'endif',
        'export',
        'if',
        'ifdef',
        'ifeq',
        'ifndef',
        'ifneq',
        'import',
        'include',
        'override',
        'set',
    ),
    flags=re.MULTILINE,
)
