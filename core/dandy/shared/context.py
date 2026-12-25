"""Scoped per-run project context so concurrent agents never share mutable path state.

Bind a project root for an agent, bot, or tool run with
``project_context_scope(project_root)``. Backed by a ``ContextVar``, it isolates
concurrent threads (and propagates automatically into ``DaemonThreadPool``
workers) without mutating any process-wide singleton.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from dandy.shared.constants import AGENTS_MD_FILE_NAME, DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.paths import DandyPaths

if TYPE_CHECKING:
    from collections.abc import Iterator


@dataclass(frozen=True)
class ProjectContext:
    """Immutable project-root context for an agent or tool run."""

    project_base_path: Path

    @property
    def project_dandy_path(self) -> Path:
        return self.project_base_path / DANDY_LOCAL_DIRECTORY_NAME

    @property
    def agents_md_path(self) -> Path:
        return self.project_base_path / AGENTS_MD_FILE_NAME

    @property
    def paths(self) -> DandyPaths:
        return DandyPaths(self.project_base_path)


_active_project_context: ContextVar[ProjectContext | None] = ContextVar(
    'dandy_project_context', default=None
)


def active_project_context() -> ProjectContext | None:
    """Return the active scoped ``ProjectContext``, or ``None`` if unbound."""
    return _active_project_context.get()


def current_project_context(fallback: Path | None = None) -> ProjectContext:
    """Return the active scoped ``ProjectContext``, or one rooted at ``fallback``/cwd."""
    scoped = _active_project_context.get()
    if scoped is not None:
        return scoped

    return ProjectContext(project_base_path=fallback if fallback is not None else Path.cwd())


def current_project_base_path(fallback: Path | None = None) -> Path:
    """Return the active scoped project root, falling back to ``fallback`` or cwd."""
    return current_project_context(fallback=fallback).project_base_path


@contextmanager
def project_context_scope(
    project_base_path: Path | str | ProjectContext,
) -> Iterator[ProjectContext]:
    """Bind a scoped ``ProjectContext`` for the duration of the ``with`` block."""
    context = (
        project_base_path
        if isinstance(project_base_path, ProjectContext)
        else ProjectContext(project_base_path=Path(project_base_path))
    )
    reset_token = _active_project_context.set(context)
    try:
        yield context
    finally:
        _active_project_context.reset(reset_token)
