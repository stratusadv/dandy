import re

from dandy.interfaces.cli.tui.highlight.patterns.builder import DOUBLE_STRING, SINGLE_STRING

ALIASES = ('html', 'xml', 'svg')

PATTERN = re.compile(
    '|'.join(
        [
            r'(?P<comment><!--[\s\S]*?-->)',
            rf'(?P<string>{DOUBLE_STRING}|{SINGLE_STRING})',
            r'(?P<tag></?[A-Za-z][\w:-]*|/?>)',
            r'(?P<key>[A-Za-z_:][\w:.-]*(?=\s*=))',
        ]
    )
)
