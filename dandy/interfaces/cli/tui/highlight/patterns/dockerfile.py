import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('dockerfile', 'docker')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=rf'{DOUBLE_STRING}|{SINGLE_STRING}',
    decorator=r'\$\{[^}\n]+\}|\$[A-Za-z_]\w*',
    key=r'(?<!\w)--[A-Za-z][\w-]*',
    keywords=(
        'add',
        'arg',
        'as',
        'cmd',
        'copy',
        'entrypoint',
        'env',
        'expose',
        'from',
        'healthcheck',
        'label',
        'maintainer',
        'none',
        'onbuild',
        'run',
        'shell',
        'stopsignal',
        'user',
        'volume',
        'workdir',
    ),
    flags=re.IGNORECASE,
)
