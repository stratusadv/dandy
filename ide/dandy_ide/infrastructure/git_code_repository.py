import subprocess
from pathlib import Path

from dandy_ide.domain.exceptions import GitOperationExternalError, PathOutsideRootUsageError
from dandy_ide.domain.explorer.git_models import GitAheadBehind, parse_ahead_behind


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


class GitCodeRepository:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def current_branch(self) -> str | None:
        try:
            branch = self._git('rev-parse', '--abbrev-ref', 'HEAD').strip()
        except (subprocess.CalledProcessError, OSError):
            return None
        return branch or None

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
        target = self._inside_root(path)
        if untracked:
            try:
                if target.is_file() or target.is_symlink():
                    target.unlink()
                else:
                    error_message = f'Cannot discard non-file path: {path}'
                    raise GitOperationExternalError(error_message)
            except OSError as error:
                raise GitOperationExternalError(str(error)) from error
            return
        try:
            self._git('checkout', '--', path)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def apply_patch(self, patch: str, *, cached: bool = False, reverse: bool = False) -> None:
        arguments = ['apply', '--unidiff-zero']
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
                '--format=%(HEAD)%09%(refname:short)%09%(upstream:short)%09%(upstream:track)',
            )
        except (subprocess.CalledProcessError, OSError):
            return ''

    def checkout_branch(self, name: str) -> None:
        branch = _validate_ref_name(name)
        try:
            self._git('checkout', branch)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def create_branch(self, name: str) -> None:
        branch = _validate_ref_name(name)
        try:
            self._git('checkout', '-b', branch)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def fetch(self) -> str:
        try:
            out = self._git('fetch', '--prune').strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return out or 'Fetched from remote'

    def pull(self) -> str:
        try:
            out = self._git('pull').strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return out.splitlines()[-1] if out else 'Pulled latest changes'

    def push(self) -> str:
        try:
            out = self._git('push').strip()
        except subprocess.CalledProcessError as error:
            stderr = (error.stderr or '').lower()
            if 'no upstream branch' in stderr or 'set-upstream' in stderr:
                branch = self.current_branch()
                if branch:
                    try:
                        self._git('push', '-u', 'origin', branch)
                    except (subprocess.CalledProcessError, OSError) as retry_err:
                        raise GitOperationExternalError(_format_git_error(retry_err)) from retry_err
                    else:
                        return f'Pushed {branch} (upstream set)'
            raise GitOperationExternalError(_format_git_error(error)) from error
        except OSError as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return out or 'Pushed to remote'

    def stash(self, message: str = '') -> str:
        arguments = ['stash', 'push', '-u']
        if message.strip():
            arguments.extend(['-m', message.strip()])
        try:
            out = self._git(*arguments).strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return out.splitlines()[0] if out else 'Stashed working tree'

    def stash_pop(self) -> str:
        try:
            out = self._git('stash', 'pop').strip()
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error
        else:
            return out.splitlines()[-1] if out else 'Popped latest stash'

    def log(self, limit: int = 50) -> str:
        try:
            return self._git(
                'log', f'-n{max(1, int(limit))}', '--format=%H%x1f%h%x1f%s%x1f%an%x1f%cr'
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
            elif normalized == 'resolved':
                self._git('add', '--', path)
            else:
                error_message = f'Unknown conflict strategy: {strategy}'
                raise GitOperationExternalError(error_message)
        except (subprocess.CalledProcessError, OSError) as error:
            raise GitOperationExternalError(_format_git_error(error)) from error

    def _git(self, *args: str) -> str:
        result = subprocess.run(
            ['git', *args], cwd=self.root, capture_output=True, text=True, check=True
        )
        return result.stdout

    def _git_with_input(self, stdin_text: str, *args: str) -> str:
        result = subprocess.run(
            ['git', *args],
            cwd=self.root,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def _inside_root(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root):
            error_message = f'path outside project root: {path}'
            raise PathOutsideRootUsageError(error_message)
        return target
