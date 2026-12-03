import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import build_code_pattern

ALIASES = ('md', 'markdown')

PATTERN = build_code_pattern(
    comment=r'^[ \t]*+>[^\n]*+',
    string=r'`[^`\n]++`',
    tag=r'^#{1,6}[ \t]++[^\n]*+',
    decorator=r'!?\[[^\]\n]*+\]\([^)\n]++\)',
    key=r'\*\*[^*\n]++\*\*',
    number=r'^[ \t]*+(?:[-*+]|\d++\.)(?=[ \t])',
    flags=re.MULTILINE,
)
