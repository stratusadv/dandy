from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.domain.repositories import StateRepository


def _read_last_project_file(path: Path) -> Path | None:
    try:
        raw = path.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not raw:
        return None
    candidate = Path(raw).expanduser().resolve()
    return candidate if candidate.is_dir() else None


def resolve_project_target(
    cli_arg: str | None,
    state_repository: StateRepository | None = None,
    cwd: Path | None = None,
    last_project_file: Path | None = None,
) -> Path:
    base_cwd = (cwd if cwd is not None else Path.cwd()).resolve()
    if cli_arg is not None and cli_arg.strip():
        candidate = Path(cli_arg.strip()).expanduser()
        if not candidate.is_absolute():
            candidate = base_cwd / candidate
        resolved = candidate.resolve()
        if resolved.is_file():
            resolved = resolved.parent
        return resolved

    if state_repository is not None:
        state = state_repository.load()
        last = state.get('last_project')
        if isinstance(last, str) and last.strip():
            last_path = Path(last).expanduser().resolve()
            if last_path.is_dir():
                return last_path

    if last_project_file is not None:
        recorded = _read_last_project_file(last_project_file)
        if recorded is not None:
            return recorded

    return base_cwd


def record_last_project(
    project_root: Path,
    state_repository: StateRepository | None = None,
    last_project_file: Path | None = None,
) -> None:
    resolved = str(project_root.resolve())
    if state_repository is not None:
        state = state_repository.load()
        if not isinstance(state, dict):
            state = {}
        if state.get('last_project') != resolved:
            state['last_project'] = resolved
            state_repository.save(state)
    if last_project_file is not None:
        try:
            last_project_file.parent.mkdir(parents=True, exist_ok=True)
            last_project_file.write_text(f'{resolved}\n', encoding='utf-8')
        except OSError:
            pass
