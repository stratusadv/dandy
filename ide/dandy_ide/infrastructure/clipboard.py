import os
import shutil
import subprocess
import sys

import pygame


class SystemClipboard:
    """OS clipboard adapter backed by SDL2 (`pygame.scrap`) with CLI & in-memory fallback."""

    def __init__(self) -> None:
        self._memory: str = ''

    def _is_dummy_video(self) -> bool:
        return os.environ.get('SDL_VIDEODRIVER', '').lower() == 'dummy'

    def get_text(self) -> str:
        if not self._is_dummy_video():
            try:
                scrap = getattr(pygame, 'scrap', None)
                if scrap is not None and hasattr(scrap, 'get_text'):
                    value = scrap.get_text()
                    if isinstance(value, str) and value:
                        self._memory = value
                        return value
            except (pygame.error, RuntimeError, OSError):
                pass
            cli_text = self._read_via_cli()
            if cli_text is not None:
                self._memory = cli_text
                return cli_text
        return self._memory

    def set_text(self, text: str) -> bool:
        self._memory = text
        if self._is_dummy_video():
            return True
        wrote = False
        try:
            scrap = getattr(pygame, 'scrap', None)
            if scrap is not None and hasattr(scrap, 'put_text'):
                scrap.put_text(text)
                wrote = True
        except (pygame.error, RuntimeError, OSError):
            wrote = False
        if not wrote:
            wrote = self._write_via_cli(text)
        return wrote or True

    def get_image_bytes(self) -> tuple[bytes, str] | None:
        if self._is_dummy_video():
            return None
        if sys.platform == 'darwin':
            return None
        if os.name == 'nt':
            return None
        wl_paste = shutil.which('wl-paste')
        if wl_paste is not None:
            try:
                listed = subprocess.run(
                    [wl_paste, '--list-types'],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=1.5,
                )
            except (subprocess.SubprocessError, OSError):
                listed = None
            if listed is not None:
                mime_types = {line.strip().lower() for line in listed.stdout.splitlines()}
                for mime, ext in (
                    ('image/png', '.png'),
                    ('image/jpeg', '.jpg'),
                    ('image/webp', '.webp'),
                    ('image/gif', '.gif'),
                    ('image/bmp', '.bmp'),
                ):
                    if mime in mime_types:
                        try:
                            data = subprocess.run(
                                [wl_paste, '--type', mime],
                                check=True,
                                capture_output=True,
                                timeout=2.0,
                            ).stdout
                        except (subprocess.SubprocessError, OSError):
                            continue
                        if data:
                            return data, ext
        xclip = shutil.which('xclip')
        if xclip is not None:
            for mime, ext in (('image/png', '.png'), ('image/jpeg', '.jpg')):
                try:
                    data = subprocess.run(
                        [xclip, '-selection', 'clipboard', '-t', mime, '-o'],
                        check=True,
                        capture_output=True,
                        timeout=2.0,
                    ).stdout
                except (subprocess.SubprocessError, OSError):
                    continue
                if data:
                    return data, ext
        return None

    @staticmethod
    def _read_via_cli() -> str | None:
        commands: list[list[str]]
        if sys.platform == 'darwin':
            commands = [['pbpaste']]
        elif os.name == 'nt':
            commands = []
        else:
            commands = [
                ['wl-paste', '--no-newline'],
                ['xclip', '-o', '-selection', 'clipboard'],
                ['xsel', '--clipboard', '--output'],
            ]
        for command in commands:
            if shutil.which(command[0]) is None:
                continue
            try:
                completed = subprocess.run(
                    command, check=True, capture_output=True, text=True, timeout=1.5
                )
            except (subprocess.SubprocessError, OSError):
                continue
            else:
                return completed.stdout
        return None

    @staticmethod
    def _write_via_cli(text: str) -> bool:
        commands: list[list[str]]
        if sys.platform == 'darwin':
            commands = [['pbcopy']]
        elif os.name == 'nt':
            commands = []
        else:
            commands = [
                ['wl-copy'],
                ['xclip', '-i', '-selection', 'clipboard'],
                ['xsel', '--clipboard', '--input'],
            ]
        for command in commands:
            if shutil.which(command[0]) is None:
                continue
            try:
                subprocess.run(
                    command, input=text, check=True, capture_output=True, text=True, timeout=1.5
                )
            except (subprocess.SubprocessError, OSError):
                continue
            else:
                return True
        return False


class MemoryClipboard:
    """In-memory clipboard implementation for deterministic unit/GUI tests."""

    def __init__(self, initial: str = '', image_bytes: tuple[bytes, str] | None = None) -> None:
        self._text = initial
        self._image_bytes = image_bytes

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> bool:
        self._text = text
        return True

    def get_image_bytes(self) -> tuple[bytes, str] | None:
        return self._image_bytes
