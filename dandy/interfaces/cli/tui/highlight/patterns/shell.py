from dandy.interfaces.cli.tui.highlight.patterns.builder import DOUBLE_STRING, build_code_pattern

ALIASES = ('sh', 'bash', 'zsh', 'shell')

PATTERN = build_code_pattern(
    comment=r'#[^\n]*',
    string=rf"'[^']*'|{DOUBLE_STRING}",
    decorator=r'\$\{[^}\n]+\}|\$[A-Za-z_]\w*|\$[0-9?*@#]',
    key=r'(?<!\w)--?[A-Za-z][\w-]*',
    keywords=(
        'case',
        'do',
        'done',
        'elif',
        'else',
        'esac',
        'export',
        'fi',
        'for',
        'function',
        'if',
        'in',
        'local',
        'readonly',
        'return',
        'set',
        'then',
        'unset',
        'until',
        'while',
    ),
    constants=('true', 'false'),
)
