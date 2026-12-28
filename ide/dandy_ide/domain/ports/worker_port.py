from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

from dandy_ide.domain.explorer import GitStatusResult


@dataclass(frozen=True)
class GitActionResult:
    action: str
    success: bool
    message: str = ''
    error: str = ''
    needs_stash_branch: str | None = None
    restored_commit_message: str | None = None
    has_conflicts: bool = False
    payload: object = None


@runtime_checkable
class StatusWorker(Protocol):
    @property
    def pending(self) -> bool: ...

    def trigger(self, root: str | Path) -> None: ...

    def collect(self) -> list[GitStatusResult]: ...

    def close(self, join_timeout: float = 2.0) -> None: ...


@dataclass(frozen=True)
class GitReadResult:
    key: str
    sequence: int
    payload: object
    error: str = ''


@runtime_checkable
class ReadWorker(Protocol):
    @property
    def pending(self) -> bool: ...

    def submit(self, key: str, work: Callable[[], object]) -> int: ...

    def collect(self) -> list[GitReadResult]: ...

    def close(self, join_timeout: float = 2.0) -> None: ...


@runtime_checkable
class ActionWorker(Protocol):
    @property
    def busy(self) -> bool: ...

    @property
    def active_label(self) -> str: ...

    def submit(self, action: str, label: str, work: Callable[[], GitActionResult]) -> bool: ...

    def collect(self) -> list[GitActionResult]: ...

    def close(self, join_timeout: float = 2.0) -> None: ...
