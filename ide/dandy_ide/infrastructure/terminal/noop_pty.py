from collections.abc import Callable, Mapping

from dandy_ide.domain.terminal.session import ShellProfile


class NoopPtyProcess:
    """In-memory deterministic PTY handle for headless tests, smoke tests, and visual fixtures."""

    def __init__(self, *, initial_output: bytes = b'') -> None:
        self._buffer = bytearray(initial_output)
        self.written: list[bytes] = []
        self.resized: list[tuple[int, int]] = []
        self._alive: bool = True
        self._exit_code: int | None = None
        self.foreground_busy: bool = False

    @property
    def is_alive(self) -> bool:
        return self._alive

    @property
    def exit_code(self) -> int | None:
        return self._exit_code

    @property
    def has_foreground_child(self) -> bool:
        return self._alive and self.foreground_busy

    def push_output(self, data: bytes) -> None:
        self._buffer.extend(data)

    def mark_exited(self, code: int = 0) -> None:
        self._alive = False
        self._exit_code = code

    def write(self, data: bytes) -> None:
        self.written.append(data)

    def drain_output(self, max_bytes: int = 65536) -> bytes:
        if not self._buffer:
            return b''
        chunk = bytes(self._buffer[:max_bytes])
        del self._buffer[:max_bytes]
        return chunk

    def resize(self, columns: int, rows: int) -> None:
        self.resized.append((columns, rows))

    def close(self) -> None:
        self._alive = False
        if self._exit_code is None:
            self._exit_code = 0


class NoopPtySpawner:
    def __init__(
        self, *, profiles: tuple[ShellProfile, ...] | None = None, initial_output: bytes = b''
    ) -> None:
        self._profiles = profiles or (
            ShellProfile(identifier='bash', title='Bash', command='/bin/bash', args=('-l',)),
            ShellProfile(identifier='zsh', title='Zsh', command='/bin/zsh', args=('-l',)),
        )
        self._initial_output = initial_output
        self.spawned: list[NoopPtyProcess] = []
        self.spawn_requests: list[dict[str, object]] = []

    def available_profiles(self) -> tuple[ShellProfile, ...]:
        return self._profiles

    def resolve_profile(self, profile_id: str) -> ShellProfile:
        normalized = profile_id.strip().lower()
        for profile in self._profiles:
            if profile.identifier.lower() == normalized:
                return profile
        return self._profiles[0]

    def spawn(
        self,
        *,
        cwd: str,
        columns: int,
        rows: int,
        profile_id: str = 'auto',
        activate_venv: bool = False,
        project_root: str = '',
        extra_env: Mapping[str, str] | None = None,
        wake_callback: Callable[[], None] | None = None,
    ) -> NoopPtyProcess:
        process = NoopPtyProcess(initial_output=self._initial_output)
        self.spawned.append(process)
        self.spawn_requests.append(
            {
                'cwd': cwd,
                'columns': columns,
                'rows': rows,
                'profile_id': profile_id,
                'activate_venv': activate_venv,
                'project_root': project_root,
                'extra_env': dict(extra_env) if extra_env else {},
                'has_wake_callback': wake_callback is not None,
            }
        )
        return process
