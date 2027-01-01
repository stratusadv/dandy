from datetime import UTC, datetime
from pathlib import Path
import re
import subprocess

from dandy.shared.env import build_subprocess_env
from dandy_ide.domain.exceptions import GitOperationExternalError, PathOutsideRootUsageError
from dandy_ide.domain.explorer.git.models import GitAheadBehind, GitRepoState, parse_ahead_behind

_BLAME_LINE_PATTERN = re.compile(r'^[0-9a-f]{40}\s+\d+\s+(\d+)')


def _format_git_error(error: subprocess.CalledProcessError | OSError) -> str:
    if isinstance(error, subprocess.CalledProcessError):
        raw = (error.stderr or error.stdout or '').strip()
        if raw:
            lines = [line.strip() for line in raw.splitlines() if line.strip()]
            return lines[0] if lines else str(error)
    return str(error)


def _validate_ref_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or cleaned.startswith('-') or any(ch.isspace() for ch in cleaned):
        error_message = f'Invalid git ref name: {name!r}'
        raise GitOperationExternalError(error_message)
    return cleaned


def _format_relative_epoch(timestamp: int) -> str:
    now_epoch = int(datetime.now(UTC).timestamp())
    delta = max(0, now_epoch - timestamp)
    if delta < 60:
        return 'just now'
    if delta < 3600:
        return f'{delta // 60}m ago'
    if delta < 86400:
        return f'{delta // 3600}h ago'
    if delta < 86400 * 30:
        return f'{delta // 86400}d ago'
    if delta < 86400 * 365:
        return f'{delta // (86400 * 30)}mo ago'
    return f'{delta // (86400 * 365)}y ago'


def _patch_has_zero_context(patch: str) -> bool:
    in_hunk = False
    has_context = False
    for line in patch.splitlines():
        if line.startswith('@@ '):
            if in_hunk and not has_context:
                return True
            in_hunk = True
            has_context = False
        elif in_hunk and line.startswith(' '):
            has_context = True
    return in_hunk and not has_context


class GitCodeRepository:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self._git_dir_cache: Path | None = None

    def init_repo(self) -> None:
        try:
            self._git('init', '-b', 'main')
        except subprocess.CalledProcessError:
            try:
                self._git('init')
            except (subprocess.CalledProcessError, OSError) as fallback_error:
                raise GitOperationExternalError(
                    _format_git_error(fallback_error)
                ) from fallback_error
        except OSError as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def current_branch(self) -> str | None:
        try:
            branch = self._git('rev-parse', '--abbrev-ref', 'HEAD').strip()
        except (subprocess.CalledProcessError, OSError):
            try:
                symbolic = self._git('symbolic-ref', '--short', 'HEAD').strip()
            except (subprocess.CalledProcessError, OSError):
                return None
            return symbolic or None
        if branch == 'HEAD':
            short_sha = self._short_head_sha()
            return f'@{short_sha}' if short_sha else 'HEAD'
        return branch or None

    def _short_head_sha(self) -> str | None:
        try:
            short = self._git('rev-parse', '--short', 'HEAD').strip()
        except (subprocess.CalledProcessError, OSError):
            return None
        return short or None

    def head_sha(self) -> str | None:
        try:
            sha = self._git('rev-parse', 'HEAD').strip()
        except (subprocess.CalledProcessError, OSError):
            return None
        return sha or None

    def ahead_behind(self) -> GitAheadBehind:
        try:
            output = self._git('rev-list', '--left-right', '--count', '@{upstream}...HEAD')
        except (subprocess.CalledProcessError, OSError):
            return GitAheadBehind()
        return parse_ahead_behind(output)

    def _resolve_git_dir(self) -> Path | None:
        if self._git_dir_cache is not None and self._git_dir_cache.exists():
            return self._git_dir_cache
        try:
            git_dir_raw = self._git('rev-parse', '--git-dir').strip()
        except (subprocess.CalledProcessError, OSError):
            self._git_dir_cache = None
            return None
        git_dir = Path(git_dir_raw)
        if not git_dir.is_absolute():
            git_dir = (self.root / git_dir).resolve()
        self._git_dir_cache = git_dir
        return git_dir

    def repo_state(self, *, stash_count: int | None = None) -> GitRepoState:
        git_dir = self._resolve_git_dir()
        if git_dir is None:
            return GitRepoState(head_exists=False)

        operation = ''
        if (git_dir / 'rebase-merge').exists() or (git_dir / 'rebase-apply').exists():
            operation = 'rebase'
        elif (git_dir / 'MERGE_HEAD').exists():
            operation = 'merge'
        elif (git_dir / 'CHERRY_PICK_HEAD').exists():
            operation = 'cherry-pick'
        elif (git_dir / 'REVERT_HEAD').exists():
            operation = 'revert'

        # measured: a single `rev-parse --abbrev-ref HEAD` determines both head_exists and
        # detached state without spawning separate head_sha + symbolic-ref subprocesses.
        head_exists = True
        detached_sha: str | None = None
        try:
            branch_ref = self._git('rev-parse', '--abbrev-ref', 'HEAD').strip()
        except (subprocess.CalledProcessError, OSError):
            head_exists = False
        else:
            if branch_ref == 'HEAD':
                detached_sha = self._short_head_sha()

        resolved_stashes = (
            stash_count
            if stash_count is not None
            else len([line for line in self.list_stashes().splitlines() if line.strip()])
        )
        return GitRepoState(
            operation=operation,
            detached_sha=detached_sha,
            head_exists=head_exists,
            stash_count=resolved_stashes,
        )

    def status(self) -> str:
        return self._git('status', '--short', '--branch')

    def porcelain_status(self) -> str | None:
        try:
            return self._git('status', '--porcelain=v1', '-uall')
        except (subprocess.CalledProcessError, OSError):
            return None

    def ignored_paths(self) -> frozenset[str]:
        try:
            output = self._git(
                'ls-files', '-z', '--others', '--ignored', '--exclude-standard', '--directory'
            )
        except (subprocess.CalledProcessError, OSError):
            return frozenset()
        return frozenset(entry for entry in output.split('\0') if entry)

    def list_files(self) -> tuple[str, ...] | None:
        try:
            output = self._git('ls-files', '-z', '--cached', '--others', '--exclude-standard')
        except (subprocess.CalledProcessError, OSError):
            return None
        return tuple(entry for entry in output.split('\0') if entry)

    def diff(self, path: str | None = None, staged: bool = False) -> str:
        arguments = ['diff', '--no-color']
        if staged:
            arguments.append('--staged')
        if path is not None:
            self._inside_root(path)
            arguments.extend(['--', path])
        try:
            return self._git(*arguments)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def diff_head(self, path: str) -> str:
        self._inside_root(path)
        try:
            return self._git('diff', '--no-color', '-U0', 'HEAD', '--', path)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def diff_since(self, sha: str) -> str:
        ref = _validate_ref_name(sha)
        try:
            return self._git('diff', '--no-color', ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def rollback_to(self, sha: str) -> None:
        ref = _validate_ref_name(sha)
        try:
            self._git('rev-parse', '--verify', ref)
            self._git('reset', '--hard', ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def read(self, path: str) -> str:
        return self._inside_root(path).read_text(encoding='utf-8')

    def stage(self, path: str) -> None:
        self._inside_root(path)
        try:
            self._git('add', '--', path)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def unstage(self, path: str) -> None:
        self._inside_root(path)
        try:
            self._git('reset', 'HEAD', '--', path)
        except subprocess.CalledProcessError as first_error:
            try:
                self._git('rm', '--cached', '--', path)
            except (subprocess.CalledProcessError, OSError) as fallback_error:
                raise GitOperationExternalError(_format_git_error(first_error)) from fallback_error
        except OSError as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def stage_all(self) -> None:
        try:
            self._git('add', '-A')
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def unstage_all(self) -> None:
        try:
            self._git('reset', 'HEAD')
        except subprocess.CalledProcessError:
            try:
                self._git('rm', '-r', '--cached', '.')
            except (subprocess.CalledProcessError, OSError) as fallback_error:
                raise GitOperationExternalError(
                    _format_git_error(fallback_error)
                ) from fallback_error
        except OSError as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def discard(self, path: str, *, untracked: bool = False) -> None:
        if untracked:
            candidate = self.root / path
            if candidate.is_symlink():
                parent_resolved = candidate.parent.resolve()
                if not parent_resolved.is_relative_to(self.root):
                    error_message = f'Path escapes project root: {path}'
                    raise PathOutsideRootUsageError(error_message)
                try:
                    candidate.unlink()
                except OSError as error:
                    raise GitOperationExternalError(str(error)) from error
                return
            target = self._inside_root(path)
            try:
                if target.is_file():
                    target.unlink()
                else:
                    error_message = f'Cannot discard non-file path: {path}'
                    raise GitOperationExternalError(error_message)
            except OSError as error:
                raise GitOperationExternalError(str(error)) from error
            return
        self._inside_root(path)
        try:
            self._git('checkout', '--', path)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def apply_patch(self, patch: str, *, cached: bool = False, reverse: bool = False) -> None:
        arguments = ['apply', '--recount']
        if _patch_has_zero_context(patch):
            arguments.append('--unidiff-zero')
        if cached:
            arguments.append('--cached')
        if reverse:
            arguments.append('--reverse')
        try:
            self._git_with_input(patch, *arguments)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def commit(self, message: str, *, amend: bool = False) -> str:
        cleaned = message.strip()
        if not cleaned:
            error_message = 'Commit message cannot be empty'
            raise GitOperationExternalError(error_message)
        arguments = ['commit', '-m', cleaned]
        if amend:
            arguments.append('--amend')
        try:
            output = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        return output.splitlines()[0].strip() if output else 'Committed'

    def last_commit_message(self) -> str:
        try:
            return self._git('log', '-1', '--format=%B').strip()
        except (subprocess.CalledProcessError, OSError):
            return ''

    def undo_last_commit(self) -> None:
        try:
            self._git('rev-parse', '--verify', 'HEAD~1')
            self._git('reset', '--soft', 'HEAD~1')
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def list_branches(self) -> str:
        try:
            return self._git(
                'branch',
                '-a',
                '--format=%(HEAD)%09%(refname:short)%09%(upstream:short)%09%(upstream:track)%09%(refname)',
            )
        except (subprocess.CalledProcessError, OSError):
            return ''

    def _remote_names(self) -> tuple[str, ...]:
        try:
            output = self._git('remote').strip()
        except (subprocess.CalledProcessError, OSError):
            return ()
        return tuple(line.strip() for line in output.splitlines() if line.strip())

    def _local_branch_exists(self, name: str) -> bool:
        try:
            self._git('show-ref', '--verify', '--quiet', f'refs/heads/{name}')
        except (subprocess.CalledProcessError, OSError):
            return False
        return True

    def checkout_branch(self, name: str) -> None:
        branch = _validate_ref_name(name)
        remotes = self._remote_names()
        try:
            if '/' in branch:
                prefix, local_name = branch.split('/', 1)
                if prefix in remotes and local_name:
                    safe_local = _validate_ref_name(local_name)
                    if self._local_branch_exists(safe_local):
                        self._git('checkout', safe_local)
                    else:
                        self._git('checkout', '--track', branch)
                    return
            self._git('checkout', branch)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def create_branch(self, name: str) -> None:
        branch = _validate_ref_name(name)
        try:
            self._git('checkout', '-b', branch)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def create_branch_at(self, name: str, ref: str) -> None:
        branch = _validate_ref_name(name)
        target_ref = _validate_ref_name(ref)
        try:
            self._git('checkout', '-b', branch, target_ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def delete_branch(self, name: str, *, force: bool = False) -> None:
        branch = _validate_ref_name(name)
        flag = '-D' if force else '-d'
        try:
            self._git('branch', flag, branch)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def merge_branch(self, name: str) -> str:
        branch = _validate_ref_name(name)
        try:
            output = self._git('merge', branch).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[0] if output else f'Merged {branch}'

    def rebase_branch(self, name: str) -> str:
        branch = _validate_ref_name(name)
        try:
            output = self._git('rebase', branch).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[-1] if output else f'Rebased onto {branch}'

    def abort_operation(self, operation: str) -> str:
        normalized = operation.strip().lower()
        if normalized not in ('merge', 'rebase', 'cherry-pick', 'revert'):
            error_message = f'No active git operation to abort: {operation}'
            raise GitOperationExternalError(error_message)
        try:
            self._git(normalized, '--abort')
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return f'Aborted {normalized}'

    def continue_operation(self, operation: str) -> str:
        normalized = operation.strip().lower()
        if normalized not in ('merge', 'rebase', 'cherry-pick', 'revert'):
            error_message = f'No active git operation to continue: {operation}'
            raise GitOperationExternalError(error_message)
        try:
            self._git(
                '-c',
                'core.editor=true',
                normalized,
                '--continue',
                env_overrides={'GIT_EDITOR': 'true'},
            )
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return f'Continued {normalized}'

    def fetch(self) -> str:
        try:
            output = self._git('fetch', '--prune').strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output or 'Fetched from remote'

    def pull(self, *, rebase: bool = False) -> str:
        arguments = ['pull', '--rebase'] if rebase else ['pull']
        try:
            output = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[-1] if output else 'Pulled latest changes'

    def push(self, *, force_with_lease: bool = False) -> str:
        arguments = ['push', '--force-with-lease'] if force_with_lease else ['push']
        try:
            output = self._git(*arguments).strip()
        except subprocess.CalledProcessError as error:
            stderr = (error.stderr or '').lower()
            if 'no upstream branch' in stderr or 'set-upstream' in stderr:
                branch = self.current_branch()
                remotes = self._remote_names()
                if not remotes:
                    error_message = 'No git remote configured for push'
                    raise GitOperationExternalError(error_message) from error
                remote_name = 'origin' if 'origin' in remotes else remotes[0]
                if branch and not branch.startswith('@'):
                    safe_remote = _validate_ref_name(remote_name)
                    safe_branch = _validate_ref_name(branch)
                    retry_args = ['push', '-u']
                    if force_with_lease:
                        retry_args.append('--force-with-lease')
                    retry_args.extend([safe_remote, safe_branch])
                    try:
                        self._git(*retry_args)
                    except (subprocess.CalledProcessError, OSError) as retry_error:
                        raise GitOperationExternalError(
                            _format_git_error(retry_error)
                        ) from retry_error
                    else:
                        return f'Pushed {branch} to {remote_name} (upstream set)'
            raise GitOperationExternalError(_format_git_error(error)) from error
        except OSError as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output or 'Pushed to remote'

    def stash(self, message: str = '') -> str:
        arguments = ['stash', 'push', '-u']
        if message.strip():
            arguments.extend(['-m', message.strip()])
        try:
            output = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[0] if output else 'Stashed working tree'

    def stash_pop(self, ref: str = '') -> str:
        arguments = ['stash', 'pop']
        if ref.strip():
            arguments.append(_validate_ref_name(ref))
        try:
            output = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[-1] if output else 'Popped stash'

    def stash_apply(self, ref: str = '') -> str:
        arguments = ['stash', 'apply']
        if ref.strip():
            arguments.append(_validate_ref_name(ref))
        try:
            output = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[-1] if output else 'Applied stash'

    def stash_drop(self, ref: str) -> str:
        target_ref = _validate_ref_name(ref)
        try:
            output = self._git('stash', 'drop', target_ref).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[0] if output else f'Dropped {target_ref}'

    def stash_show(self, ref: str) -> str:
        target_ref = _validate_ref_name(ref)
        try:
            return self._git('stash', 'show', '-p', '--no-color', target_ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def list_stashes(self) -> str:
        try:
            return self._git('stash', 'list', '--format=%gd%x1f%gs%x1f%cr')
        except (subprocess.CalledProcessError, OSError):
            return ''

    def log(self, limit: int = 50) -> str:
        try:
            return self._git(
                'log',
                f'-n{max(1, int(limit))}',
                '--format=%H%x1f%h%x1f%s%x1f%an%x1f%cr%x1f%D%x1f%P',
            )
        except (subprocess.CalledProcessError, OSError):
            return ''

    def unpushed_commits(self) -> frozenset[str]:
        try:
            output = self._git('rev-list', '@{upstream}..HEAD')
        except (subprocess.CalledProcessError, OSError):
            return frozenset()
        return frozenset(line.strip() for line in output.splitlines() if line.strip())

    def show_commit(self, sha: str) -> tuple[str, str]:
        ref = _validate_ref_name(sha)
        try:
            header = self._git('show', '--no-patch', '--format=%h · %an · %cr — %s', ref).strip()
            diff_text = self._git('show', '--no-color', '--format=', '--patch', ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return header, diff_text

    def show_commit_detail(self, sha: str) -> tuple[str, str, str, str, str]:
        ref = _validate_ref_name(sha)
        try:
            header = self._git('show', '--no-patch', '--format=%h · %an · %cr — %s', ref).strip()
            body = self._git('show', '--no-patch', '--format=%b', ref).strip()
            name_status = self._git('show', '--no-color', '--format=', '--name-status', ref)
            numstat = self._git('show', '--no-color', '--format=', '--numstat', ref)
            diff_text = self._git('show', '--no-color', '--format=', '--patch', ref)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return header, body, name_status, numstat, diff_text

    def revert_commit(self, sha: str) -> str:
        ref = _validate_ref_name(sha)
        try:
            output = self._git('revert', '--no-edit', ref).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[0] if output else f'Reverted {ref[:7]}'

    def cherry_pick(self, sha: str) -> str:
        ref = _validate_ref_name(sha)
        try:
            output = self._git('cherry-pick', ref).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return output.splitlines()[0] if output else f'Cherry-picked {ref[:7]}'

    def blame(self, path: str) -> dict[int, str]:
        self._inside_root(path)
        try:
            output = self._git('blame', '--line-porcelain', '--', path)
        except (subprocess.CalledProcessError, OSError):
            return {}
        blame_by_line: dict[int, str] = {}
        current_line: int | None = None
        current_author = ''
        current_time: int | None = None
        is_uncommitted = False

        for raw_line in output.splitlines():
            header_match = _BLAME_LINE_PATTERN.match(raw_line)
            if header_match is not None:
                current_line = int(header_match.group(1))
                current_author = ''
                current_time = None
                is_uncommitted = raw_line.startswith('0000000000000000000000000000000000000000')
            elif raw_line.startswith('author '):
                current_author = raw_line[len('author ') :].strip()
            elif raw_line.startswith('author-time '):
                raw_time = raw_line[len('author-time ') :].strip()
                if raw_time.isdigit():
                    current_time = int(raw_time)
            elif raw_line.startswith('\t') and current_line is not None:
                if is_uncommitted:
                    blame_by_line[current_line] = 'You · Uncommitted'
                else:
                    age = _format_relative_epoch(current_time) if current_time is not None else ''
                    label = f'{current_author} · {age}' if age else current_author
                    blame_by_line[current_line] = label
                current_line = None
        return blame_by_line

    def resolve_conflict(self, path: str, strategy: str) -> None:
        self._inside_root(path)
        normalized = strategy.strip().lower()
        try:
            if normalized == 'ours':
                self._git('checkout', '--ours', '--', path)
                self._git('add', '--', path)
            elif normalized == 'theirs':
                self._git('checkout', '--theirs', '--', path)
                self._git('add', '--', path)
            elif normalized in ('resolved', 'mark_resolved'):
                self._git('add', '--', path)
            else:
                error_message = f'Unknown conflict strategy: {strategy}'
                raise GitOperationExternalError(error_message)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def _git(self, *args: str, env_overrides: dict[str, str] | None = None) -> str:
        env = build_subprocess_env()
        if env_overrides:
            env.update(env_overrides)
        result = subprocess.run(
            ['git', '-c', 'core.fsmonitor=false', '-c', 'core.pager=cat', *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
            env=env,
            timeout=60,
        )
        return result.stdout

    def _git_with_input(self, stdin_text: str, *args: str) -> str:
        result = subprocess.run(
            ['git', '-c', 'core.fsmonitor=false', '-c', 'core.pager=cat', *args],
            cwd=self.root,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=True,
            env=build_subprocess_env(),
            timeout=60,
        )
        return result.stdout

    def _inside_root(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root):
            error_message = f'path outside project root: {path}'
            raise PathOutsideRootUsageError(error_message)
        return target
