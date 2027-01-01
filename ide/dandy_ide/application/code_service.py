from dandy_ide.domain.explorer.git.models import (
    GitAheadBehind,
    GitBranch,
    GitCommit,
    GitRepoState,
    GitStash,
    parse_branch_list,
    parse_commit_log,
    parse_stash_list,
)
from dandy_ide.domain.repositories import CodeRepository


class CodeService:
    def __init__(self, repository: CodeRepository) -> None:
        self.repository = repository

    def init_repo(self) -> None:
        self.repository.init_repo()

    def current_branch(self) -> str | None:
        return self.repository.current_branch()

    def head_sha(self) -> str | None:
        return self.repository.head_sha()

    def ahead_behind(self) -> GitAheadBehind:
        return self.repository.ahead_behind()

    def repo_state(self) -> GitRepoState:
        fn = getattr(self.repository, 'repo_state', None)
        return fn() if callable(fn) else GitRepoState()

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

    def last_commit_message(self) -> str:
        fn = getattr(self.repository, 'last_commit_message', None)
        return fn() if callable(fn) else ''

    def undo_last_commit(self) -> None:
        self.repository.undo_last_commit()

    def list_branches(self) -> tuple[GitBranch, ...]:
        return parse_branch_list(self.repository.list_branches())

    def checkout_branch(self, name: str) -> None:
        self.repository.checkout_branch(name)

    def create_branch(self, name: str) -> None:
        self.repository.create_branch(name)

    def create_branch_at(self, name: str, ref: str) -> None:
        self.repository.create_branch_at(name, ref)

    def delete_branch(self, name: str, *, force: bool = False) -> None:
        self.repository.delete_branch(name, force=force)

    def merge_branch(self, name: str) -> str:
        return self.repository.merge_branch(name)

    def rebase_branch(self, name: str) -> str:
        return self.repository.rebase_branch(name)

    def abort_operation(self, operation: str) -> str:
        return self.repository.abort_operation(operation)

    def continue_operation(self, operation: str) -> str:
        return self.repository.continue_operation(operation)

    def fetch(self) -> str:
        return self.repository.fetch()

    def pull(self, *, rebase: bool = False) -> str:
        return self.repository.pull(rebase=rebase)

    def push(self, *, force_with_lease: bool = False) -> str:
        return self.repository.push(force_with_lease=force_with_lease)

    def stash(self, message: str = '') -> str:
        return self.repository.stash(message)

    def stash_pop(self, ref: str = '') -> str:
        return self.repository.stash_pop(ref)

    def stash_apply(self, ref: str = '') -> str:
        return self.repository.stash_apply(ref)

    def stash_drop(self, ref: str) -> str:
        return self.repository.stash_drop(ref)

    def stash_show(self, ref: str) -> str:
        return self.repository.stash_show(ref)

    def list_stashes(self) -> tuple[GitStash, ...]:
        fn = getattr(self.repository, 'list_stashes', None)
        return parse_stash_list(fn()) if callable(fn) else ()

    def log(self, limit: int = 50) -> tuple[GitCommit, ...]:
        unpushed = self.repository.unpushed_commits()
        return parse_commit_log(self.repository.log(limit=limit), unpushed_shas=unpushed)

    def show_commit(self, sha: str) -> tuple[str, str]:
        return self.repository.show_commit(sha)

    def show_commit_detail(self, sha: str) -> tuple[str, str, str, str, str]:
        fn = getattr(self.repository, 'show_commit_detail', None)
        if callable(fn):
            return fn(sha)
        header, diff_text = self.repository.show_commit(sha)
        return header, '', '', '', diff_text

    def revert_commit(self, sha: str) -> str:
        return self.repository.revert_commit(sha)

    def cherry_pick(self, sha: str) -> str:
        return self.repository.cherry_pick(sha)

    def blame(self, path: str) -> dict[int, str]:
        fn = getattr(self.repository, 'blame', None)
        return fn(path) if callable(fn) else {}

    def resolve_conflict(self, path: str, strategy: str) -> None:
        self.repository.resolve_conflict(path, strategy)
