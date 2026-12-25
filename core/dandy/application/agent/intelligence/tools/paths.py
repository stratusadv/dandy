from pathlib import Path

from dandy.application.agent.session import session


def resolve_path(path: str) -> Path:
    """Resolve a tool path against the project root, allowing paths outside it.

    Relative paths resolve against the session's project root; absolute paths and
    ``~``-prefixed paths are honoured as given.
    """
    root = session.project_base_path

    candidate = Path(path).expanduser() if path else root

    resolved = candidate if candidate.is_absolute() else root / candidate

    return resolved.resolve()


def to_display_path(path: Path, root: Path | None = None) -> str:
    """Render a resolved path relative to the project root, or absolute if outside it."""
    resolved_root = root if root is not None else session.project_base_path.resolve()

    if path == resolved_root:
        return '.'

    if path.is_relative_to(resolved_root):
        return str(path.relative_to(resolved_root))

    return str(path)
