from dataclasses import dataclass
import re

from dandy_ide.domain.highlight.languages import (
    DEFAULT_LANGUAGE,
    DOCKER_KEYWORDS,
    JUST_KEYWORDS,
    SHELL_KEYWORDS,
)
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


_DOCKER_COMMENT_RE = re.compile(r'^([ \t]*)(#.*)$')
_DOCKER_INSTRUCTION_RE = re.compile(
    r'^([ \t]*)(FROM|RUN|CMD|LABEL|MAINTAINER|EXPOSE|ENV|ADD|COPY|ENTRYPOINT|VOLUME|USER|WORKDIR|ARG|ONBUILD|STOPSIGNAL|HEALTHCHECK|SHELL)\b(.*)$',
    re.IGNORECASE,
)
_DOCKER_INLINE_RE = re.compile(
    r'(?P<string>"[^"\n]*"?|\'[^\'\n]*\'?)'
    r'|(?P<flag>--[A-Za-z][A-Za-z0-9_-]*)'
    r'|(?P<variable>\$\{[A-Za-z_][A-Za-z0-9_:-]*\}|\$[A-Za-z_][A-Za-z0-9_]*)'
    r'|(?P<stage>\b(?:AS|as)\s+[A-Za-z_][A-Za-z0-9_.-]*)'
    r'|(?P<keyword>\b(?:AS|NONE|CMD)\b)'
    r'|(?P<number>\b\d[\d_]*(?:\.\d[\d_]*)?\b)',
    re.IGNORECASE,
)

_JUST_COMMENT_RE = re.compile(r'^([ \t]*)(#.*)$')
_JUST_ATTRIBUTE_RE = re.compile(r'^([ \t]*)(\[)([^\]]+)(\])(.*)$')
_JUST_ASSIGN_RE = re.compile(r'^(export[ \t]+)?([A-Za-z_][A-Za-z0-9_-]*)([ \t]*:=)(.*)$')
_JUST_DIRECTIVE_RE = re.compile(r'^(set|alias|import|mod|export)\b(.*)$')
_JUST_RECIPE_RE = re.compile(r'^(@?)([A-Za-z_][A-Za-z0-9_-]*)([^:\n]*)(:)(?!=)(.*)$')
_JUST_BODY_PREFIX_RE = re.compile(r'^([ \t]+)([@-]+)(.*)$')
_JUST_INLINE_KEYWORDS = '|'.join(
    re.escape(word)
    for word in sorted(JUST_KEYWORDS | SHELL_KEYWORDS, key=lambda word: (-len(word), word))
)
_JUST_INLINE_RE = re.compile(
    r'(?P<comment>#.*)'
    r'|(?P<string>"""[\s\S]*|\'\'\'[\s\S]*|"[^"\n]*"?|\'[^\'\n]*\'?|`[^`\n]*`?)'
    r'|(?P<interpolation>\{\{[^{}\n]*\}\})'
    r'|(?P<variable>\$\{[A-Za-z_][A-Za-z0-9_:-]*\}|\$[A-Za-z_][A-Za-z0-9_]*)'
    rf'|(?P<keyword>\b(?:{_JUST_INLINE_KEYWORDS})\b)'
    r'|(?P<number>\b\d[\d_]*(?:\.\d[\d_]*)?\b)'
)


def _tokenize_docker_args(text: str, *, highlight_first_ident: bool = False) -> list[Token]:
    if not text:
        return []
    tokens: list[Token] = []
    pos = 0
    if highlight_first_ident:
        ident_match = re.match(r'^([ \t]+)([A-Za-z_][A-Za-z0-9_.-]*)', text)
        if ident_match is not None:
            tokens.append(Token(ident_match.group(1), PLAIN))
            tokens.append(Token(ident_match.group(2), DEFINITION))
            pos = ident_match.end()
    for match in _DOCKER_INLINE_RE.finditer(text, pos):
        if match.start() > pos:
            tokens.append(Token(text[pos : match.start()], PLAIN))
        kind = match.lastgroup
        raw = match.group()
        if kind == 'stage':
            parts = raw.split(None, 1)
            tokens.append(Token(parts[0], KEYWORD))
            if len(parts) > 1:
                sep_end = raw.index(parts[1], len(parts[0]))
                tokens.append(Token(raw[len(parts[0]) : sep_end], PLAIN))
                tokens.append(Token(parts[1], DEFINITION))
        elif kind in {'flag', 'variable'}:
            tokens.append(Token(raw, DEFINITION))
        elif kind == 'keyword':
            tokens.append(Token(raw, KEYWORD if raw.lower() in DOCKER_KEYWORDS else PLAIN))
        elif kind in {'string', 'number'}:
            tokens.append(Token(raw, kind))
        else:
            tokens.append(Token(raw, PLAIN))
        pos = match.end()
    if pos < len(text):
        tokens.append(Token(text[pos:], PLAIN))
    return tokens


def _tokenize_docker_line(line: str) -> list[Token]:
    if not line.strip():
        return [Token(line)]
    comment_match = _DOCKER_COMMENT_RE.match(line)
    if comment_match is not None:
        out: list[Token] = []
        if comment_match.group(1):
            out.append(Token(comment_match.group(1), PLAIN))
        out.append(Token(comment_match.group(2), COMMENT))
        return out
    instr_match = _DOCKER_INSTRUCTION_RE.match(line)
    if instr_match is not None:
        out = []
        if instr_match.group(1):
            out.append(Token(instr_match.group(1), PLAIN))
        instruction = instr_match.group(2)
        out.append(Token(instruction, KEYWORD))
        rest = instr_match.group(3)
        if rest:
            out.extend(
                _tokenize_docker_args(
                    rest, highlight_first_ident=instruction.upper() in {'ENV', 'ARG'}
                )
            )
        return out
    return _tokenize_docker_args(line)


def _tokenize_just_inline(text: str) -> list[Token]:
    if not text:
        return []
    tokens: list[Token] = []
    pos = 0
    for match in _JUST_INLINE_RE.finditer(text):
        if match.start() > pos:
            tokens.append(Token(text[pos : match.start()], PLAIN))
        kind = match.lastgroup
        raw = match.group()
        if kind in {'interpolation', 'variable'}:
            tokens.append(Token(raw, DEFINITION))
        elif kind in {'comment', 'string', 'keyword', 'number'}:
            tokens.append(Token(raw, kind))
        else:
            tokens.append(Token(raw, PLAIN))
        pos = match.end()
    if pos < len(text):
        tokens.append(Token(text[pos:], PLAIN))
    return tokens


def _tokenize_just_line(line: str) -> list[Token]:
    if not line.strip():
        return [Token(line)]
    comment_match = _JUST_COMMENT_RE.match(line)
    if comment_match is not None:
        out: list[Token] = []
        if comment_match.group(1):
            out.append(Token(comment_match.group(1), PLAIN))
        out.append(Token(comment_match.group(2), COMMENT))
        return out
    attr_match = _JUST_ATTRIBUTE_RE.match(line)
    if attr_match is not None:
        out = []
        if attr_match.group(1):
            out.append(Token(attr_match.group(1), PLAIN))
        out.append(Token(attr_match.group(2), COMMENT))
        out.append(Token(attr_match.group(3), DEFINITION))
        out.append(Token(attr_match.group(4), COMMENT))
        if attr_match.group(5):
            out.extend(_tokenize_just_inline(attr_match.group(5)))
        return out
    assign_match = _JUST_ASSIGN_RE.match(line)
    if assign_match is not None:
        out = []
        if assign_match.group(1):
            export_part = assign_match.group(1)
            out.append(Token('export', KEYWORD))
            if len(export_part) > len('export'):
                out.append(Token(export_part[len('export') :], PLAIN))
        out.append(Token(assign_match.group(2), DEFINITION))
        out.append(Token(assign_match.group(3), KEYWORD))
        if assign_match.group(4):
            out.extend(_tokenize_just_inline(assign_match.group(4)))
        return out
    directive_match = _JUST_DIRECTIVE_RE.match(line)
    if directive_match is not None:
        out = [Token(directive_match.group(1), KEYWORD)]
        if directive_match.group(2):
            out.extend(_tokenize_just_inline(directive_match.group(2)))
        return out
    recipe_match = _JUST_RECIPE_RE.match(line)
    if recipe_match is not None:
        out = []
        if recipe_match.group(1):
            out.append(Token(recipe_match.group(1), KEYWORD))
        out.append(Token(recipe_match.group(2), DEFINITION))
        if recipe_match.group(3):
            out.extend(_tokenize_just_inline(recipe_match.group(3)))
        out.append(Token(recipe_match.group(4), KEYWORD))
        if recipe_match.group(5):
            out.extend(_tokenize_just_inline(recipe_match.group(5)))
        return out
    body_prefix = _JUST_BODY_PREFIX_RE.match(line)
    if body_prefix is not None:
        out = [Token(body_prefix.group(1), PLAIN), Token(body_prefix.group(2), KEYWORD)]
        if body_prefix.group(3):
            out.extend(_tokenize_just_inline(body_prefix.group(3)))
        return out
    return _tokenize_just_inline(line)


def tokenize(line: str, language: str = DEFAULT_LANGUAGE) -> list[Token]:
    if language == 'markdown':
        return _tokenize_markdown_line(line)
    if language == 'docker':
        return _tokenize_docker_line(line)
    if language == 'just':
        return _tokenize_just_line(line)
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
