import io, sys, tokenize
from pathlib import Path
ROOT = Path('.')
DIRS = ['dandy', 'tests', 'evals/harness', 'evals/task', 'evals/conftest.py', 'scripts']

def files():
    for entry in DIRS:
        p = ROOT / entry
        if p.is_file():
            yield p
        elif p.is_dir():
            yield from sorted(x for x in p.rglob('*.py') if '__pycache__' not in x.parts)

def is_directive(c):
    b = c.lstrip('#').strip()
    return b.startswith(('noqa', 'type:', 'pragma:', 'isort:', 'ruff:', 'pylint:', 'pyright:', 'ty:'))

for path in files():
    src = path.read_text(encoding='utf-8')
    lines = src.splitlines()
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except Exception:
        continue
    cs = [t for t in toks if t.type == tokenize.COMMENT and not is_directive(t.string)]
    if not cs:
        continue
    print(f'===FILE=== {path.relative_to(ROOT)}')
    for t in cs:
        row, col = t.start
        n = t.string.count('\n')
        joined = ' | '.join(l.strip().lstrip('#').strip() for l in lines[row - 1:row + n])
        kind = 'F' if lines[row - 1][:col].strip() == '' else 'T'
        print(f'L{row}K{kind}: {joined}')
