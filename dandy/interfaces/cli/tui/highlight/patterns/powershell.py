import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    NUMBER_PATTERN,
    SINGLE_STRING,
    word_group,
)

ALIASES = ('ps1', 'pwsh', 'powershell')

_KEYWORDS = (
    'begin',
    'break',
    'catch',
    'class',
    'continue',
    'data',
    'do',
    'else',
    'elseif',
    'end',
    'enum',
    'exit',
    'filter',
    'finally',
    'for',
    'foreach',
    'function',
    'if',
    'in',
    'param',
    'process',
    'return',
    'switch',
    'throw',
    'trap',
    'try',
    'until',
    'using',
    'while',
)

PATTERN = re.compile(
    '|'.join(
        [
            r'(?P<comment><#(?:[^#]++|#(?!>))*+#>|#[^\n]*+)',
            rf'(?P<string>{DOUBLE_STRING}|{SINGLE_STRING})',
            r'(?P<constant>\$(?:true|false|null)\b)',
            r'(?P<decorator>\$[A-Za-z_]\w*+(?::[A-Za-z_]\w*+)?)',
            r'(?P<key>(?<!\w)-[A-Za-z][\w-]*+)',
            f'(?P<keyword>{word_group(_KEYWORDS)})',
            f'(?P<number>{NUMBER_PATTERN})',
        ]
    ),
    re.IGNORECASE,
)
