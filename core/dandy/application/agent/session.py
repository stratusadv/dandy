from pathlib import Path
from typing import Any

from dandy.shared.constants import AGENTS_MD_FILE_NAME, DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.context import active_project_context


class DandySession:
    """Project-path accessor that honours any active ``project_context_scope``.

    When running inside ``project_context_scope(root)``, ``project_base_path``
    resolves to that thread/task's isolated root so concurrent agents never
    clobber each other. Outside an explicit scope it falls back to the
    session's instance attribute (initially ``Path.cwd()``).
    """

    project_base_path: Path

    def __init__(self, project_base_path: Path | str | None = None) -> None:
        self.project_base_path = (
            Path.cwd() if project_base_path is None else Path(project_base_path)
        )

    def __getattribute__(self, name: str) -> Any:
        if name == 'project_base_path':
            scoped = active_project_context()
            if scoped is not None:
                return scoped.project_base_path

        return super().__getattribute__(name)

    @property
    def project_dandy_path(self) -> Path:
        return Path(self.project_base_path, DANDY_LOCAL_DIRECTORY_NAME)

    @property
    def agents_md_path(self) -> Path:
        return Path(self.project_base_path, AGENTS_MD_FILE_NAME)


session = DandySession(project_base_path=Path.cwd())
