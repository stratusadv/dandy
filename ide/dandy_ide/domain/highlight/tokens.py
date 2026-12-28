from dataclasses import dataclass
import re

from dandy_ide.domain.highlight.languages import DEFAULT_LANGUAGE
from dandy_ide.domain.highlight.pattern import pattern_for_language

PLAIN = 'plain'
KEYWORD = 'keyword'
DEFINITION = 'definition'
STRING = 'string'
COMMENT = 'comment'
NUMBER = 'number'
TOKEN_KINDS = (PLAIN, KEYWORD, DEFINITION, STRING, COMMENT, NUMBER)

_MD_HEADING_RE = re.compile(r'^([ \t]{0,3})(#{1,6})([ \t]+)(.*)$')
_MD_FENCE_RE = re.compile(r'^([ \t]{0,3})(`{3,}|~{3,})(.*)$')
_MD_RULE_RE = re.compile(r'^[ \t]{0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$')
_MD_QUOTE_RE = re.compile(r'^([ \t]{0,3}(?:>[ \t]?)+)(.*)$')
_MD_LIST_RE = re.compile(r'^([ \t]*)([-*+]|\d+[.)])([ \t]+)(?:\[([ xX])\]([ \t]+))?(.*)$')
_MD_INLINE_RE = re.compile(
    r'(?P<code>`[^`\n]+`)'
    r'|(?P<link>\[(?P<label>[^\]\n]+)\]\((?P<url>[^\)\n]+)\))'
    r'|(?P<bold>\*\*[^*\n]+\*\*|__[^_\n]+__)'
    r'|(?P<italic>(?<!\*)\*[^*\n]+\*(?!\*))'
    r'|(?P<strike>~~[^~\n]+~~)'
    r'|(?P<pipe>\|)'
    r'|(?P<number>\b\d[\d_]*(?:\.\d[\d_]*)?\b)'
)


@dataclass(frozen=True)
class Token:
    text: str
    kind: str = PLAIN


def _tokenize_markdown_inline(text: str, *, base_kind: str = PLAIN) -> list[Token]:
    if not text:
        return []
    tokens: list[Token] = []
    pos = 0
    for match in _MD_INLINE_RE.finditer(text):
        if match.start() > pos:
            tokens.append(Token(text[pos : match.start()], base_kind))
        kind = match.lastgroup
        raw = match.group()
        if kind == 'code':
            tokens.append(Token('`', COMMENT))
            if len(raw) > 2:
                tokens.append(Token(raw[1:-1], STRING))
            tokens.append(Token('`', COMMENT))
        elif kind == 'link':
            tokens.append(Token('[', COMMENT))
            tokens.append(Token(match.group('label'), DEFINITION))
            tokens.append(Token('](', COMMENT))
            tokens.append(Token(match.group('url'), STRING))
            tokens.append(Token(')', COMMENT))
        elif kind == 'bold':
            tokens.append(Token(raw[:2], COMMENT))
            tokens.append(Token(raw[2:-2], DEFINITION))
            tokens.append(Token(raw[-2:], COMMENT))
        elif kind == 'italic':
            tokens.append(Token('*', COMMENT))
            tokens.append(Token(raw[1:-1], KEYWORD))
            tokens.append(Token('*', COMMENT))
        elif kind in {'strike', 'pipe'}:
            tokens.append(Token(raw, COMMENT))
        elif kind == 'number':
            tokens.append(Token(raw, NUMBER))
        else:
            tokens.append(Token(raw, base_kind))
        pos = match.end()
    if pos < len(text):
        tokens.append(Token(text[pos:], base_kind))
    return tokens


def _tokenize_markdown_line(line: str) -> list[Token]:
    if not line.strip():
        return [Token(line)]

    fence = _MD_FENCE_RE.match(line)
    if fence is not None:
        out: list[Token] = []
        if fence.group(1):
            out.append(Token(fence.group(1), PLAIN))
        out.append(Token(fence.group(2), COMMENT))
        if fence.group(3):
            out.append(Token(fence.group(3), KEYWORD))
        return out

    if _MD_RULE_RE.match(line) is not None:
        return [Token(line, COMMENT)]

    heading = _MD_HEADING_RE.match(line)
    if heading is not None:
        out = []
        if heading.group(1):
            out.append(Token(heading.group(1), PLAIN))
        out.append(Token(heading.group(2) + heading.group(3), COMMENT))
        if heading.group(4):
            out.extend(_tokenize_markdown_inline(heading.group(4), base_kind=DEFINITION))
        return out

    quote = _MD_QUOTE_RE.match(line)
    if quote is not None:
        out = [Token(quote.group(1), COMMENT)]
        if quote.group(2):
            out.extend(_tokenize_markdown_inline(quote.group(2), base_kind=PLAIN))
        return out

    lst = _MD_LIST_RE.match(line)
    if lst is not None:
        out = []
        if lst.group(1):
            out.append(Token(lst.group(1), PLAIN))
        out.append(Token(lst.group(2), KEYWORD))
        out.append(Token(lst.group(3), PLAIN))
        checkbox_mark = lst.group(4)
        if checkbox_mark is not None:
            box_kind = DEFINITION if checkbox_mark.lower() == 'x' else NUMBER
            out.append(Token(f'[{checkbox_mark}]', box_kind))
            if lst.group(5):
                out.append(Token(lst.group(5), PLAIN))
        if lst.group(6):
            out.extend(_tokenize_markdown_inline(lst.group(6), base_kind=PLAIN))
        return out

    return _tokenize_markdown_inline(line, base_kind=PLAIN)


def tokenize(line: str, language: str = DEFAULT_LANGUAGE) -> list[Token]:
    if language == 'markdown':
        return _tokenize_markdown_line(line)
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
