from dandy.interfaces.cli.tui.highlight.patterns.builder import DOUBLE_STRING, build_code_pattern

ALIASES = ('graphql', 'gql')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=rf'"""[\s\S]*?"""|{DOUBLE_STRING}',
    decorator=r'@[A-Za-z_]\w*',
    key=r'\$[A-Za-z_]\w*',
    keywords=(
        'directive',
        'enum',
        'extend',
        'fragment',
        'implements',
        'input',
        'interface',
        'mutation',
        'on',
        'query',
        'repeatable',
        'scalar',
        'schema',
        'subscription',
        'type',
        'union',
    ),
    constants=('true', 'false', 'null', 'ID', 'String', 'Int', 'Float', 'Boolean'),
)
