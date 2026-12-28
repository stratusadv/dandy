import contextlib
import hashlib
import os
from pathlib import Path
import re
import time
from typing import IO

from dandy_ide.infrastructure.state_paths import user_cache_directory

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

INSTANCE_LOCK_FILENAME = 'dandy-ide.lock'
PROJECT_LOCKS_DIRECTORY_NAME = 'locks'
LOCK_WAIT_TIMEOUT_SECONDS = 3.0
_SLUG_INVALID_CHARS = re.compile(r'[^a-zA-Z0-9._-]+')


def _project_lock_slug(project_root: Path) -> str:
    raw_name = project_root.name or 'workspace'
    cleaned = _SLUG_INVALID_CHARS.sub('-', raw_name).strip('.-').lower()
    return (cleaned or 'workspace')[:32]


def instance_lock_path(project_root: Path | None = None) -> Path:
    cache_dir = user_cache_directory()
    if project_root is None:
        return cache_dir / INSTANCE_LOCK_FILENAME
    resolved = project_root.expanduser().resolve()
    digest = hashlib.sha256(str(resolved).encode('utf-8')).hexdigest()[:16]
    slug = _project_lock_slug(resolved)
    return cache_dir / PROJECT_LOCKS_DIRECTORY_NAME / f'{slug}-{digest}.lock'


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    else:
        return True


class InstanceLock:
    """Best-effort per-project workspace lock preventing overlapping instances on the same project."""

    def __init__(self, path: Path | None = None, *, project_root: Path | None = None) -> None:
        self.path = instance_lock_path(project_root) if path is None else path
        self._handle: IO[str] | None = None
        self.holder_pid: int | None = None

    def acquire(self, wait_timeout: float = LOCK_WAIT_TIMEOUT_SECONDS) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, wait_timeout)
        while True:
            if self._try_acquire_once():
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def switch_project(self, project_root: Path, *, wait_timeout: float = 0.0) -> bool:
        target_path = instance_lock_path(project_root)
        if target_path == self.path and self._handle is not None:
            return True
        replacement = InstanceLock(target_path)
        if not replacement.acquire(wait_timeout=wait_timeout):
            self.holder_pid = replacement.holder_pid
            return False
        previous_handle = self._handle
        previous_path = self.path
        self._handle = replacement._handle
        self.path = target_path
        self.holder_pid = replacement.holder_pid
        replacement._handle = None
        if previous_handle is not None:
            self._release_handle(previous_handle, previous_path)
        return True

    def _try_acquire_once(self) -> bool:
        if fcntl is not None:
            handle: IO[str] | None = None
            try:
                flags = os.O_CREAT | os.O_RDWR
                if hasattr(os, 'O_NOFOLLOW'):
                    flags |= os.O_NOFOLLOW
                fd = os.open(str(self.path), flags, 0o600)
                handle = os.fdopen(fd, 'r+', encoding='utf-8')
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                handle.seek(0)
                handle.truncate()
                handle.write(f'{os.getpid()}\n')
                handle.flush()
                self._handle = handle
                self.holder_pid = os.getpid()
            except BlockingIOError:
                if handle is not None:
                    self.holder_pid = self._read_pid_from_handle(handle)
                    handle.close()
                return False
            except OSError:
                if handle is not None:
                    handle.close()
                return True
            else:
                return True

        # provider-documented: Windows lacks fcntl, so fall back to exclusive lockfile creation with stale PID cleanup.
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            existing_pid = self._read_pid_from_path()
            self.holder_pid = existing_pid
            if existing_pid is not None and not _pid_is_alive(existing_pid):
                try:
                    self.path.unlink(missing_ok=True)
                except OSError:
                    return False
                return self._try_acquire_once()
            return False
        except OSError:
            return True
        handle = os.fdopen(fd, 'w', encoding='utf-8')
        handle.write(f'{os.getpid()}\n')
        handle.flush()
        self._handle = handle
        self.holder_pid = os.getpid()
        return True

    @staticmethod
    def _read_pid_from_handle(handle: IO[str]) -> int | None:
        try:
            handle.seek(0)
            raw = handle.read().strip()
            return int(raw) if raw.isdigit() else None
        except OSError:
            return None

    def _read_pid_from_path(self) -> int | None:
        try:
            raw = self.path.read_text(encoding='utf-8').strip()
            return int(raw) if raw.isdigit() else None
        except OSError:
            return None

    @staticmethod
    def _release_handle(handle: IO[str], lock_path: Path) -> None:
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        with contextlib.suppress(OSError):
            handle.close()
        if fcntl is None:
            with contextlib.suppress(OSError):
                lock_path.unlink(missing_ok=True)

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        self._release_handle(handle, self.path)
