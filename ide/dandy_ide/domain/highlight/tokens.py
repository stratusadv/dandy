from dataclasses import dataclass

from dandy_ide.domain.highlight.languages import DEFAULT_LANGUAGE
from dandy_ide.domain.highlight.pattern import pattern_for_language

PLAIN = 'plain'
KEYWORD = 'keyword'
DEFINITION = 'definition'
STRING = 'string'
COMMENT = 'comment'
NUMBER = 'number'
TOKEN_KINDS = (PLAIN, KEYWORD, DEFINITION, STRING, COMMENT, NUMBER)


@dataclass(frozen=True)
class Token:
    text: str
    kind: str = PLAIN


def tokenize(line: str, language: str = DEFAULT_LANGUAGE) -> list[Token]:
    pattern = pattern_for_language(language)
    if pattern is None or not line.strip():
        return [Token(line)]
    tokens: list[Token] = []
    position = 0
    for match in pattern.finditer(line):
        if match.start() > position:
            tokens.append(Token(line[position : match.start()]))
        tokens.append(Token(match.group(), match.lastgroup or PLAIN))
        position = match.end()
    if position < len(line):
        tokens.append(Token(line[position:]))
    return tokens
