from pathlib import Path

from dandy.application.coding.agents_md import read_agents_md

IGNORED_DIRECTORY_NAMES: frozenset[str] = frozenset(
    {
        '.git',
        '.dandy',
        '.dandy-ide',
        '.venv',
        'venv',
        'node_modules',
        '__pycache__',
        '.pytest_cache',
        '.mypy_cache',
        '.ruff_cache',
        'build',
        'dist',
        'screenshots',
    }
)
CONTEXT_DOCUMENT_CANDIDATES: tuple[tuple[str, int], ...] = (
    ('DESIGN.md', 1200),
    ('README.md', 900),
    ('pyproject.toml', 900),
    ('package.json', 900),
    ('justfile', 600),
)
MAX_TOP_LEVEL_ENTRIES = 40
MAX_CHILD_ENTRIES = 16


def _read_bounded_excerpt(file_path: Path, max_characters: int) -> str | None:
    if not file_path.is_file():
        return None
    try:
        content = file_path.read_text(encoding='utf-8', errors='replace').strip()
    except OSError:
        return None
    if not content:
        return None
    if len(content) <= max_characters:
        return content
    return f'{content[:max_characters].rstrip()}\n... (truncated)'


def _format_directory_tree(project_root: Path) -> str:
    if not project_root.is_dir():
        return '(project directory unavailable)'
    try:
        top_entries = sorted(
            (
                entry
                for entry in project_root.iterdir()
                if entry.name not in IGNORED_DIRECTORY_NAMES
            ),
            key=lambda entry: (not entry.is_dir(), entry.name.lower()),
        )
    except OSError:
        return '(directory listing unavailable)'

    lines: list[str] = []
    for entry in top_entries[:MAX_TOP_LEVEL_ENTRIES]:
        if entry.is_dir():
            lines.append(f'- {entry.name}/')
            try:
                children = sorted(
                    (
                        child
                        for child in entry.iterdir()
                        if child.name not in IGNORED_DIRECTORY_NAMES
                    ),
                    key=lambda child: (not child.is_dir(), child.name.lower()),
                )
            except OSError:
                continue
            for child in children[:MAX_CHILD_ENTRIES]:
                suffix = '/' if child.is_dir() else ''
                lines.append(f'  - {child.name}{suffix}')
            if len(children) > MAX_CHILD_ENTRIES:
                lines.append(f'  - ... ({len(children) - MAX_CHILD_ENTRIES} more)')
        else:
            lines.append(f'- {entry.name}')
    if len(top_entries) > MAX_TOP_LEVEL_ENTRIES:
        lines.append(f'- ... ({len(top_entries) - MAX_TOP_LEVEL_ENTRIES} more)')
    return '\n'.join(lines) if lines else '(empty directory)'


def build_project_snapshot(project_root: str) -> str:
    root = Path(project_root)
    sections: list[str] = [
        f'Project directory: {project_root}',
        f'Project layout:\n{_format_directory_tree(root)}',
    ]
    agents_md = read_agents_md(root / 'AGENTS.md')
    if agents_md is not None:
        sections.append(f'### AGENTS.md\n{agents_md}')
    for filename, limit in CONTEXT_DOCUMENT_CANDIDATES:
        excerpt = _read_bounded_excerpt(root / filename, limit)
        if excerpt is not None:
            sections.append(f'### {filename}\n{excerpt}')
    return '\n\n'.join(sections)
