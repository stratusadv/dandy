from collections.abc import Mapping
import os
from pathlib import Path
import shutil
import sys

from dandy_ide.domain.terminal.session import ShellProfile

DEFAULT_TERM_VALUE = 'xterm-256color'
DEFAULT_COLORTERM_VALUE = 'truecolor'


def _is_windows() -> bool:
    return sys.platform == 'win32'


def _posix_profiles() -> tuple[ShellProfile, ...]:
    profiles: list[ShellProfile] = []
    seen_ids: set[str] = set()

    def _add(identifier: str, title: str, command: str, args: tuple[str, ...] = ()) -> None:
        if identifier in seen_ids:
            return
        seen_ids.add(identifier)
        profiles.append(
            ShellProfile(identifier=identifier, title=title, command=command, args=args)
        )

    env_shell = os.environ.get('SHELL', '').strip()
    if env_shell and Path(env_shell).exists():
        shell_name = Path(env_shell).name.lower()
        _add(shell_name, Path(env_shell).name, env_shell, ('-l',))

    candidates: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
        ('zsh', 'Zsh', 'zsh', ('-l',)),
        ('bash', 'Bash', 'bash', ('-l',)),
        ('fish', 'Fish', 'fish', ('-l',)),
        ('sh', 'POSIX sh', 'sh', ()),
    )
    for identifier, title, executable, args in candidates:
        resolved = shutil.which(executable)
        if resolved:
            _add(identifier, title, resolved, args)

    if not profiles:
        _add('sh', 'POSIX sh', '/bin/sh', ())
    return tuple(profiles)


def _windows_profiles() -> tuple[ShellProfile, ...]:
    profiles: list[ShellProfile] = []
    seen_ids: set[str] = set()

    def _add(identifier: str, title: str, command: str, args: tuple[str, ...] = ()) -> None:
        if identifier in seen_ids:
            return
        seen_ids.add(identifier)
        profiles.append(
            ShellProfile(identifier=identifier, title=title, command=command, args=args)
        )

    pwsh = shutil.which('pwsh') or shutil.which('pwsh.exe')
    if pwsh:
        _add('pwsh', 'PowerShell 7', pwsh, ('-NoLogo',))

    powershell = shutil.which('powershell') or shutil.which('powershell.exe')
    if powershell:
        _add('powershell', 'PowerShell', powershell, ('-NoLogo',))

    comspec = os.environ.get('COMSPEC', '').strip()
    cmd_path = (
        comspec if comspec and Path(comspec).exists() else (shutil.which('cmd.exe') or 'cmd.exe')
    )
    _add('cmd', 'Command Prompt', cmd_path, ())

    git_bash_candidates = (
        Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Git' / 'bin' / 'bash.exe',
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Git' / 'bin' / 'bash.exe',
    )
    for candidate in git_bash_candidates:
        if candidate.is_file():
            _add('git_bash', 'Git Bash', str(candidate), ('--login', '-i'))
            break

    return tuple(profiles)


def discover_shell_profiles() -> tuple[ShellProfile, ...]:
    return _windows_profiles() if _is_windows() else _posix_profiles()


def resolve_shell_profile(profile_id: str = 'auto') -> ShellProfile:
    profiles = discover_shell_profiles()
    normalized = profile_id.strip().lower()
    if normalized and normalized != 'auto':
        for profile in profiles:
            if profile.identifier.lower() == normalized:
                return profile
    return profiles[0]


def detect_project_venv(project_root: str) -> Path | None:
    if not project_root:
        return None
    root = Path(project_root)
    bin_dir_name = 'Scripts' if _is_windows() else 'bin'
    python_name = 'python.exe' if _is_windows() else 'python'
    for candidate_name in ('.venv', 'venv', 'env'):
        venv_dir = root / candidate_name
        if (venv_dir / bin_dir_name / python_name).is_file():
            return venv_dir
    return None


def build_terminal_environment(
    *,
    activate_venv: bool = False,
    project_root: str = '',
    extra_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    env['TERM'] = DEFAULT_TERM_VALUE
    env['COLORTERM'] = DEFAULT_COLORTERM_VALUE
    env['TERM_PROGRAM'] = 'DandyIDE'
    env.pop('PYTHONHOME', None)

    if activate_venv:
        venv_dir = detect_project_venv(project_root)
        if venv_dir is not None:
            bin_dir = venv_dir / ('Scripts' if _is_windows() else 'bin')
            env['VIRTUAL_ENV'] = str(venv_dir)
            existing_path = env.get('PATH', '')
            env['PATH'] = f'{bin_dir}{os.pathsep}{existing_path}' if existing_path else str(bin_dir)

    if extra_env:
        env.update(extra_env)
    return env
