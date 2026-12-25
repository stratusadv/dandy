from dandy_ide.domain.explorer.git_models import (
    GitAheadBehind,
    GitBranch,
    GitCommit,
    parse_branch_list,
    parse_commit_log,
)
from dandy_ide.domain.repositories import CodeRepository


class CodeService:
    def __init__(self, repository: CodeRepository) -> None:
        self.repository = repository

    def current_branch(self) -> str | None:
        return self.repository.current_branch()

    def head_sha(self) -> str | None:
        return self.repository.head_sha()

    def ahead_behind(self) -> GitAheadBehind:
        return self.repository.ahead_behind()

    def status(self) -> str:
        return self.repository.status()

    def porcelain_status(self) -> str | None:
        return self.repository.porcelain_status()

    def diff(self, path: str | None = None, staged: bool = False) -> str:
        return self.repository.diff(path, staged)

    def diff_head(self, path: str) -> str:
        return self.repository.diff_head(path)

    def diff_since(self, sha: str) -> str:
        return self.repository.diff_since(sha)

    def rollback_to(self, sha: str) -> None:
        self.repository.rollback_to(sha)

    def read(self, path: str) -> str:
        return self.repository.read(path)

    def stage(self, path: str) -> None:
        self.repository.stage(path)

    def unstage(self, path: str) -> None:
        self.repository.unstage(path)

    def stage_all(self) -> None:
        self.repository.stage_all()

    def unstage_all(self) -> None:
        self.repository.unstage_all()

    def discard(self, path: str, *, untracked: bool = False) -> None:
        self.repository.discard(path, untracked=untracked)

    def apply_patch(self, patch: str, *, cached: bool = False, reverse: bool = False) -> None:
        self.repository.apply_patch(patch, cached=cached, reverse=reverse)

    def commit(self, message: str, *, amend: bool = False) -> str:
        return self.repository.commit(message, amend=amend)

    def undo_last_commit(self) -> None:
        self.repository.undo_last_commit()

    def list_branches(self) -> tuple[GitBranch, ...]:
        return parse_branch_list(self.repository.list_branches())

    def checkout_branch(self, name: str) -> None:
        self.repository.checkout_branch(name)

    def create_branch(self, name: str) -> None:
        self.repository.create_branch(name)

    def fetch(self) -> str:
        return self.repository.fetch()

    def pull(self) -> str:
        return self.repository.pull()

    def push(self) -> str:
        return self.repository.push()

    def stash(self, message: str = '') -> str:
        return self.repository.stash(message)

    def stash_pop(self) -> str:
        return self.repository.stash_pop()

    def log(self, limit: int = 50) -> tuple[GitCommit, ...]:
        unpushed = self.repository.unpushed_commits()
        return parse_commit_log(self.repository.log(limit=limit), unpushed_shas=unpushed)

    def show_commit(self, sha: str) -> tuple[str, str]:
        return self.repository.show_commit(sha)

    def resolve_conflict(self, path: str, strategy: str) -> None:
        self.repository.resolve_conflict(path, strategy)
