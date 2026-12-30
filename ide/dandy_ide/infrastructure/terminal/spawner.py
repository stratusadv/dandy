import sys

from dandy_ide.domain.repositories import PtySpawner
from dandy_ide.infrastructure.terminal.posix_pty import PosixPtySpawner
from dandy_ide.infrastructure.terminal.win_pty import WinPtySpawner


def default_pty_spawner() -> PtySpawner:
    if sys.platform == 'win32':
        return WinPtySpawner()
    return PosixPtySpawner()
