from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

IMAGE_FILE_PATTERNS = '*.png *.jpg *.jpeg *.webp *.gif *.bmp'


class OsFilePicker:
    """Native OS file dialog adapter for picking image and file attachments."""

    def _is_dummy_video(self) -> bool:
        return os.environ.get('SDL_VIDEODRIVER', '').lower() == 'dummy'

    def pick_images(self, *, initial_dir: str = '') -> tuple[str, ...]:
        return self._pick(initial_dir=initial_dir, images_only=True)

    def pick_files(self, *, initial_dir: str = '') -> tuple[str, ...]:
        return self._pick(initial_dir=initial_dir, images_only=False)

    def _pick(self, *, initial_dir: str = '', images_only: bool) -> tuple[str, ...]:
        if self._is_dummy_video():
            return ()
        start_dir = str(Path(initial_dir).expanduser()) if initial_dir else str(Path.home())
        if sys.platform == 'darwin':
            picked = self._pick_macos(start_dir, images_only=images_only)
            if picked is not None:
                return picked
        elif os.name != 'nt':
            picked = self._pick_linux(start_dir, images_only=images_only)
            if picked is not None:
                return picked
        return self._pick_tkinter(start_dir, images_only=images_only)

    @staticmethod
    def _pick_linux(start_dir: str, *, images_only: bool = True) -> tuple[str, ...] | None:
        kdialog = shutil.which('kdialog')
        if kdialog is not None:
            file_filter = (
                f'Image Files ({IMAGE_FILE_PATTERNS})'
                if images_only
                else f'All Files (*)\nImage Files ({IMAGE_FILE_PATTERNS})'
            )
            command = [
                kdialog,
                '--getopenfilename',
                '--multiple',
                '--separate-output',
                '--',
                start_dir,
                file_filter,
            ]
            try:
                completed = subprocess.run(command, check=False, capture_output=True, text=True)
            except OSError:
                return None
            if completed.returncode != 0:
                return ()
            return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())

        zenity = shutil.which('zenity')
        if zenity is not None:
            title = 'Attach Image' if images_only else 'Attach File'
            command = [
                zenity,
                '--file-selection',
                '--multiple',
                '--separator=\n',
                f'--title={title}',
                f'--filename={start_dir.rstrip("/")}/',
            ]
            if images_only:
                command.append(f'--file-filter=Image Files | {IMAGE_FILE_PATTERNS}')
            else:
                command.append('--file-filter=All Files | *')
                command.append(f'--file-filter=Image Files | {IMAGE_FILE_PATTERNS}')
            try:
                completed = subprocess.run(command, check=False, capture_output=True, text=True)
            except OSError:
                return None
            if completed.returncode != 0:
                return ()
            return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())

        return None

    @staticmethod
    def _pick_macos(start_dir: str, *, images_only: bool = True) -> tuple[str, ...] | None:
        osascript = shutil.which('osascript')
        if osascript is None:
            return None
        prompt = 'Attach Image' if images_only else 'Attach File'
        type_clause = (
            'of type {"public.png", "public.jpeg", "org.webmproject.webp", '
            '"com.compuserve.gif", "com.microsoft.bmp"} '
            if images_only
            else ''
        )
        script = (
            'on run argv\n'
            '  set startDir to item 1 of argv\n'
            f'  set chosen to choose file with prompt "{prompt}" '
            f'{type_clause}'
            'default location POSIX file startDir with multiple selections allowed\n'
            '  set outLines to {}\n'
            '  repeat with itemRef in chosen\n'
            '    set end of outLines to POSIX path of itemRef\n'
            '  end repeat\n'
            "  set AppleScript's text item delimiters to linefeed\n"
            '  return outLines as text\n'
            'end run'
        )
        try:
            completed = subprocess.run(
                [osascript, '-e', script, '--', start_dir],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError:
            return None
        if completed.returncode != 0:
            return ()
        return tuple(line.strip() for line in completed.stdout.splitlines() if line.strip())

    @staticmethod
    def _pick_tkinter(start_dir: str, *, images_only: bool = True) -> tuple[str, ...]:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except ImportError:
            return ()
        try:
            root = tk.Tk()
            root.withdraw()
            filetypes = (
                [('Image Files', IMAGE_FILE_PATTERNS), ('All Files', '*.*')]
                if images_only
                else [('All Files', '*.*'), ('Image Files', IMAGE_FILE_PATTERNS)]
            )
            paths = filedialog.askopenfilenames(
                title='Attach Image' if images_only else 'Attach File',
                initialdir=start_dir,
                filetypes=filetypes,
            )
            root.destroy()
        except Exception:
            # Declared best-effort boundary (verified-live): Tk dialogs can fail on headless/Wayland setups without crashing the IDE.
            return ()
        return tuple(str(path) for path in paths if str(path).strip())


class MemoryFilePicker:
    """Deterministic file picker fake for unit and GUI tests."""

    def __init__(self, paths: tuple[str, ...] = ()) -> None:
        self.paths: tuple[str, ...] = paths
        self.calls: list[str] = []

    def pick_images(self, *, initial_dir: str = '') -> tuple[str, ...]:
        self.calls.append(initial_dir)
        return self.paths

    def pick_files(self, *, initial_dir: str = '') -> tuple[str, ...]:
        self.calls.append(initial_dir)
        return self.paths
