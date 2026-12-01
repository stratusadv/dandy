from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    DOUBLE_STRING,
    SINGLE_STRING,
    build_code_pattern,
)

ALIASES = ('py', 'python', 'python3')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=(
        r'[rRbBuUfF]{0,2}(?:"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\''
        rf'|{DOUBLE_STRING}|{SINGLE_STRING})'
    ),
    decorator=r'@[A-Za-z_][\w.]*',
    keywords=(
        'and',
        'as',
        'assert',
        'async',
        'await',
        'break',
        'case',
        'class',
        'continue',
        'def',
        'del',
        'elif',
        'else',
        'except',
        'finally',
        'for',
        'from',
        'global',
        'if',
        'import',
        'in',
        'is',
        'lambda',
        'match',
        'nonlocal',
        'not',
        'or',
        'pass',
        'raise',
        'return',
        'try',
        'while',
        'with',
        'yield',
    ),
    constants=('True', 'False', 'None', 'self', 'cls'),
)
