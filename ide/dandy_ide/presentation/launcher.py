import argparse
import contextlib
from collections.abc import Callable
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import traceback
from typing import IO

from dandy_ide import __version__
from dandy_ide.infrastructure.cli_target import resolve_project_target
from dandy_ide.infrastructure.instance_lock import (
    INSTANCE_LOCK_FILENAME,
    LOCK_WAIT_TIMEOUT_SECONDS,
    InstanceLock,
    instance_lock_path,
)
from dandy_ide.infrastructure.state_paths import last_project_path, user_cache_directory

FOREGROUND_ENV_VAR = 'DANDY_IDE_FOREGROUND'
DETACHED_LOG_FILENAME = 'dandy-ide.log'
MAX_LOG_BYTES = 1_000_000
DETACHED_STARTUP_CHECK_SECONDS = 0.45

__all__ = [
    'DETACHED_LOG_FILENAME',
    'DETACHED_STARTUP_CHECK_SECONDS',
    'FOREGROUND_ENV_VAR',
    'INSTANCE_LOCK_FILENAME',
    'LOCK_WAIT_TIMEOUT_SECONDS',
    'MAX_LOG_BYTES',
    'InstanceLock',
    'build_detached_command',
    'detached_log_path',
    'instance_lock_path',
    'main',
    'parse_args',
    'should_detach',
    'spawn_detached',
]


def detached_log_path() -> Path:
    return user_cache_directory() / DETACHED_LOG_FILENAME


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog='dandy-ide',
        description='Dandy IDE — hands-first AI software crafting',
        epilog=(
            'subcommands:\n'
            '  dandy-ide mcp [--transport {stdio,streamable-http}] [--project PROJECT]\n'
            '                        Start the headless MCP server'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('-V', '--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument(
        '-f',
        '--foreground',
        action='store_true',
        help='Stay attached to the current terminal instead of detaching',
    )
    parser.add_argument(
        'project',
        nargs='?',
        default=None,
        help='Project directory to open (defaults to the last project used)',
    )
    return parser.parse_args(argv)


def _foreground_env_enabled(env: dict[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    raw = source.get(FOREGROUND_ENV_VAR, '').strip().lower()
    return raw in {'1', 'true', 'yes', 'on'}


def should_detach(args: argparse.Namespace, env: dict[str, str] | None = None) -> bool:
    if getattr(args, 'foreground', False):
        return False
    return not _foreground_env_enabled(env)


def build_detached_command(project_arg: str | None, *, executable: str | None = None) -> list[str]:
    command = [executable or sys.executable, '-m', 'dandy_ide', '--foreground']
    if project_arg is not None:
        command.extend(['--', project_arg])
    return command


def _detached_popen_kwargs() -> dict[str, object]:
    if os.name == 'nt':
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(
            subprocess, 'CREATE_NEW_PROCESS_GROUP', 0
        )
        return {'creationflags': flags, 'close_fds': True}
    return {'start_new_session': True, 'close_fds': True}


def _rotate_log_if_oversized(log_path: Path, max_bytes: int = MAX_LOG_BYTES) -> None:
    with contextlib.suppress(OSError):
        if log_path.is_file() and log_path.stat().st_size >= max_bytes:
            rotated = log_path.with_name(f'{log_path.name}.1')
            log_path.replace(rotated)


def _open_log_file(log_path: Path) -> IO[bytes] | None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                log_path.parent.chmod(0o700)
        _rotate_log_if_oversized(log_path)
        flags = os.O_CREAT | os.O_WRONLY | os.O_APPEND
        if hasattr(os, 'O_NOFOLLOW'):
            flags |= os.O_NOFOLLOW
        fd = os.open(str(log_path), flags, 0o600)
        handle = os.fdopen(fd, 'ab')
        stamp = datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')
        header = f'\n--- dandy-ide v{__version__} launch {stamp} ---\n'.encode()
        handle.write(header)
        handle.flush()
    except OSError:
        return None
    else:
        return handle


def _read_log_tail(log_path: Path, *, max_lines: int = 20) -> str:
    try:
        text = log_path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    lines = [line for line in text.splitlines() if line.strip()]
    return '\n'.join(lines[-max_lines:])


def spawn_detached(
    project_arg: str | None,
    *,
    popen: Callable[..., object] = subprocess.Popen,
    log_path: Path | None = None,
    executable: str | None = None,
    env: dict[str, str] | None = None,
    startup_check_seconds: float = DETACHED_STARTUP_CHECK_SECONDS,
) -> object:
    command = build_detached_command(project_arg, executable=executable)
    child_env = dict(os.environ if env is None else env)
    child_env[FOREGROUND_ENV_VAR] = '1'
    target_log = detached_log_path() if log_path is None else log_path
    log_handle = _open_log_file(target_log)
    try:
        stdout_target: IO[bytes] | int = (
            log_handle if log_handle is not None else subprocess.DEVNULL
        )
        stderr_target = subprocess.STDOUT if log_handle is not None else subprocess.DEVNULL
        proc = popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=stdout_target,
            stderr=stderr_target,
            env=child_env,
            **_detached_popen_kwargs(),
        )
    finally:
        if log_handle is not None:
            log_handle.close()

    poll_fn = getattr(proc, 'poll', None)
    if callable(poll_fn) and startup_check_seconds > 0.0:
        deadline = time.monotonic() + startup_check_seconds
        while time.monotonic() < deadline:
            exit_code = poll_fn()
            if exit_code is not None:
                if exit_code != 0:
                    tail = _read_log_tail(target_log)
                    message = f'dandy-ide failed to start (exit {exit_code}).'
                    if tail:
                        message += f'\n--- {target_log} ---\n{tail}'
                    else:
                        message += f' See log: {target_log}'
                    print(message, file=sys.stderr)
                    raise SystemExit(exit_code)
                break
            time.sleep(0.05)
    return proc


def _has_stuck_non_daemon_threads() -> bool:
    main_thread = threading.main_thread()
    for thread in threading.enumerate():
        if thread is main_thread or thread.daemon or not thread.is_alive():
            continue
        return True
    return False


def _run_foreground(project_arg: str | None) -> None:
    target_project = resolve_project_target(project_arg, last_project_file=last_project_path())
    lock = InstanceLock(project_root=target_project)
    if not lock.acquire():
        pid_hint = f' (PID {lock.holder_pid})' if lock.holder_pid else ''
        print(
            f'Another Dandy IDE instance{pid_hint} is already open for {target_project}.',
            file=sys.stderr,
        )
        raise SystemExit(1)

    app: object | None = None
    stuck_workers = False
    raised_exception: BaseException | None = None
    try:
        from dandy_ide.presentation.workspace_app import WorkspaceApp

        app = WorkspaceApp(project_arg=str(target_project), workspace_lock=lock)
        app.run()
    except BaseException as error:
        # Declared CLI-entry boundary: record any fatal exit before finally teardown runs.
        raised_exception = error
        raise
    finally:
        if app is not None:
            close_fn = getattr(app, 'close', None)
            if callable(close_fn):
                # Declared best-effort boundary (verified-live): ensure app teardown runs even on abnormal exit.
                with contextlib.suppress(Exception):
                    close_fn()
            service = getattr(app, 'service', None)
            if service is not None:
                with contextlib.suppress(Exception):
                    stuck_workers = bool(service.has_stuck_background_workers())
        # Declared best-effort boundary (verified-live): thread-pool shutdown must not prevent lock release.
        with contextlib.suppress(Exception):
            from dandy import shutdown_futures

            shutdown_futures(timeout_seconds=1.0, permanent=True)
        lock.release()
        if stuck_workers or _has_stuck_non_daemon_threads():
            if raised_exception is not None and not isinstance(raised_exception, SystemExit):
                traceback.print_exception(
                    type(raised_exception), raised_exception, raised_exception.__traceback__
                )
            with contextlib.suppress(OSError):
                sys.stdout.flush()
                sys.stderr.flush()
            if raised_exception is None:
                exit_code = 0
            elif isinstance(raised_exception, SystemExit) and isinstance(
                raised_exception.code, int
            ):
                exit_code = raised_exception.code
            else:
                exit_code = 1
            os._exit(exit_code)


def _run_mcp(argv: list[str]) -> None:
    from dandy_ide.presentation.mcp_server import main as mcp_main

    mcp_main(argv)


def main(
    argv: list[str] | None = None,
    *,
    spawn: Callable[[str | None], object] = spawn_detached,
    run_app: Callable[[str | None], None] = _run_foreground,
    run_mcp: Callable[[list[str]], None] = _run_mcp,
) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] == 'mcp':
        run_mcp(raw_argv[1:])
        return
    args = parse_args(raw_argv)
    if should_detach(args):
        spawn(args.project)
        return
    run_app(args.project)
