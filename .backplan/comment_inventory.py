#!/usr/bin/env python3
"""List every ``#`` comment occurrence in project source, minus tooling directives.

Counts one occurrence per physical comment *segment* (a comment block interrupted
by a blank line counts as two), matching the original grep-based baseline of 668.
"""
import io
import sys
import tokenize
from pathlib import Path

ROOT = Path('.').resolve()
DIRS = ['dandy', 'tests', 'evals/harness', 'evals/task', 'evals/conftest.py', 'scripts']


def files():
    for entry in DIRS:
        path = ROOT / entry
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob('*.py') if '__pycache__' not in p.parts)


def segments(comment: str) -> int:
    lines = comment.lstrip('#').split('\n')
    count = 0
    previous_blank = True
    for line in lines:
        blank = not line.lstrip(' #').strip()
        if not blank and previous_blank:
            count += 1
        previous_blank = blank
    return max(count, 1)


def is_directive(comment: str) -> bool:
    body = comment.lstrip('#').strip()
    return body.startswith(('noqa', 'type:', 'pragma:', 'isort:', 'ruff:', 'pylint:', 'pyright:'))


total = 0
for path in files():
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(path.read_text(encoding='utf-8')).readline))
    except (SyntaxError, UnicodeDecodeError) as error:
        print(f'SKIPPED {path}: {error}', file=sys.stderr)
        continue
    for token in tokens:
        if token.type != tokenize.COMMENT or is_directive(token.string):
            continue
        n = segments(token.string)
        total += n
        print(f'{path.relative_to(ROOT)}:{token.start[0]}:{n}')
print(f'TOTAL {total}', file=sys.stderr)
