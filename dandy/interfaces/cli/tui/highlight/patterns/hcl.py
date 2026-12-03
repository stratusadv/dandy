from dandy.interfaces.cli.tui.highlight.patterns.builder import (
    C_COMMENT,
    DOUBLE_STRING,
    build_code_pattern,
)

ALIASES = ('hcl', 'tf', 'terraform')

PATTERN = build_code_pattern(
    comment=rf'#[^\n]*+|{C_COMMENT}',
    string=DOUBLE_STRING,
    key=r'(?<![\w-])[A-Za-z_][\w-]*+(?=[ \t]*+=)',
    keywords=(
        'backend',
        'content',
        'data',
        'dynamic',
        'for',
        'if',
        'in',
        'lifecycle',
        'locals',
        'module',
        'output',
        'provider',
        'required_providers',
        'resource',
        'terraform',
        'variable',
    ),
    constants=('true', 'false', 'null'),
)
