import re

NUMBER_PATTERN = r'\b(?:0[xXbBoO][\da-fA-F_]++|\d[\d_]*+(?:\.[\d_]++)?(?:[eE][+-]?\d++)?)\b'
DOUBLE_STRING = r'"(?:\\.|[^"\\\n]++)*+"'
SINGLE_STRING = r"'(?:\\.|[^'\\\n]++)*+'"
C_COMMENT = r'//[^\n]*+|/\*(?:[^*]++|\*(?!/))*+\*/'


def word_group(words: tuple[str, ...]) -> str:
    return rf'\b(?:{"|".join(words)})\b'


def build_code_pattern(
    *,
    comment: str,
    string: str,
    keywords: tuple[str, ...] = (),
    constants: tuple[str, ...] = (),
    decorator: str | None = None,
    key: str | None = None,
    tag: str | None = None,
    number: str = NUMBER_PATTERN,
    flags: int = 0,
) -> re.Pattern[str]:
    parts = [f'(?P<comment>{comment})', f'(?P<string>{string})']

    if tag is not None:
        parts.append(f'(?P<tag>{tag})')

    if decorator is not None:
        parts.append(f'(?P<decorator>{decorator})')

    if key is not None:
        parts.append(f'(?P<key>{key})')

    if keywords:
        parts.append(f'(?P<keyword>{word_group(keywords)})')

    if constants:
        parts.append(f'(?P<constant>{word_group(constants)})')

    if number:
        parts.append(f'(?P<number>{number})')

    return re.compile('|'.join(parts), flags)
