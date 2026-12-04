#!/usr/bin/env python3
"""Dump every non-directive # comment with its source line(s) for triage."""
import io
import sys
import tokenize
from pathlib import Path

ROOT = Path('.').resolve()
DIRS = sys.argv[1:] or ['dandy', 'tests', 'evals/harness', 'evals/task', 'evals/conftest.py', 'scripts']


def files():
    for entry in DIRS:
        path = ROOT / entry
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from sorted(p for p in path.rglob('*.py') if '__pycache__' not in p.parts)


def is_directive(comment: str) -> bool:
    body = comment.lstrip('#').strip()
    return body.startswith(('noqa', 'type:', 'pragma:', 'isort:', 'ruff:', 'pylint:', 'pyright:'))


for path in files():
    source = path.read_text(encoding='utf-8')
    lines = source.splitlines()
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (SyntaxError, UnicodeDecodeError):
        continue
    comments = [t for t in tokens if t.type == tokenize.COMMENT and not is_directive(t.string)]
    if not comments:
        continue
    print(f'=== {path.relative_to(ROOT)} ===')
    for token in comments:
        row, col = token.start
        text = token.string
        n_lines = text.count('\n')
        block = '\n'.join(f'{i}:{lines[i - 1]}' for i in range(row, row + n_lines + 1))
        kind = 'full' if lines[row - 1][:col].strip() == '' else f'trail(col{col})'
        after = lines[row + n_lines].strip() if row + n_lines < len(lines) else ''
        print(f'--- L{row} {kind} ---')
        print(block)
        if kind != 'full':
            print(f'    (trail of: {lines[row - 1].split("#")[0].strip()})')
        elif after:
            print(f'    (next: {after})')
    print()
