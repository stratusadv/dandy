from collections.abc import Mapping
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

from dandy_ide.infrastructure.state_paths import user_cache_directory
import contextlib

SNAPSHOT_DIRECTORY_NAME = 'snapshots'
SNAPSHOT_SKIP_DIRS: frozenset[str] = frozenset(
    {
        '.git',
        '.venv',
        'venv',
        'node_modules',
        '__pycache__',
        '.pytest_cache',
        '.mypy_cache',
        '.ruff_cache',
        '.dandy',
        '.dandy-ide',
        '.crush',
        'screenshots',
        'build',
        'dist',
    }
)
SNAPSHOT_LINK_DIRS: tuple[str, ...] = ('.venv', 'venv', 'node_modules', '.git')


def snapshots_root(base_dir: Path | None = None) -> Path:
    return base_dir if base_dir is not None else user_cache_directory() / SNAPSHOT_DIRECTORY_NAME


def _link_directory(source: Path, target: Path) -> None:
    if not source.exists() or target.exists() or target.is_symlink():
        return
    if os.name == 'nt':
        create_junction = None
        try:
            import _winapi  # type: ignore[import-not-found]

            create_junction = getattr(_winapi, 'CreateJunction', None)
        except ImportError:
            create_junction = None
        if callable(create_junction):
            with contextlib.suppress(OSError):
                create_junction(str(source), str(target))
                return
    with contextlib.suppress(OSError):
        target.symlink_to(source, target_is_directory=True)


def _try_reflink_copy_file(source: Path, target: Path) -> bool:
    if sys.platform == 'darwin':
        command = ['cp', '-c', str(source), str(target)]
    elif sys.platform.startswith('linux'):
        command = ['cp', '--reflink=auto', '--preserve=mode,timestamps', str(source), str(target)]
    else:
        return False
    try:
        completed = subprocess.run(command, check=False, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    else:
        return completed.returncode == 0


def _copy_filtered_tree(source_root: Path, destination_root: Path) -> None:
    destination_root.mkdir(parents=True, exist_ok=True)
    for current_dir, dirnames, filenames in os.walk(source_root, topdown=True):
        dirnames[:] = [
            name
            for name in dirnames
            if name not in SNAPSHOT_SKIP_DIRS and not name.endswith('.egg-info')
        ]
        rel_dir = Path(current_dir).relative_to(source_root)
        target_dir = destination_root / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in filenames:
            src_file = Path(current_dir) / filename
            dst_file = target_dir / filename
            if src_file.is_symlink():
                with contextlib.suppress(OSError):
                    dst_file.symlink_to(src_file.readlink())
                continue
            try:
                shutil.copy2(src_file, dst_file)
            except OSError:
                continue


def create_workspace_snapshot(
    project_root: Path, *, base_dir: Path | None = None, label: str = ''
) -> Path:
    """Create an isolated, cross-platform read-only verification snapshot of a workspace.

    Source files are copied (never hardlinked) so in-place edits by a concurrent Builder
    cannot mutate files under test, while heavy dependency directories (.venv, node_modules)
    are symlinked/junctioned into the snapshot for zero-copy startup speed.
    """
    resolved_source = project_root.resolve()
    root = snapshots_root(base_dir)
    root.mkdir(parents=True, exist_ok=True)
    safe_label = ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in label).strip('-')[:24]
    folder_name = f'{safe_label + "-" if safe_label else ""}{uuid.uuid4().hex[:10]}'
    destination = root / folder_name

    # provider-documented: macOS APFS `cp -c -R` uses copy-on-write clones for instant snapshots.
    used_cow = False
    if sys.platform == 'darwin':
        destination.mkdir(parents=True, exist_ok=True)
        used_cow = True
        for entry in resolved_source.iterdir():
            if entry.name in SNAPSHOT_SKIP_DIRS or entry.name.endswith('.egg-info'):
                continue
            target = destination / entry.name
            try:
                completed = subprocess.run(
                    ['cp', '-c', '-R', str(entry), str(target)],
                    check=False,
                    capture_output=True,
                    timeout=30,
                )
                if completed.returncode != 0:
                    used_cow = False
                    break
            except (OSError, subprocess.SubprocessError):
                used_cow = False
                break
        if not used_cow:
            cleanup_snapshot(destination)

    if not used_cow:
        _copy_filtered_tree(resolved_source, destination)

    for link_name in SNAPSHOT_LINK_DIRS:
        source_entry = resolved_source / link_name
        if source_entry.exists():
            _link_directory(source_entry, destination / link_name)

    return destination


def build_snapshot_env(
    snapshot_dir: Path, base_env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Prepend snapshot paths to PYTHONPATH so PathFinder beats editable install hooks."""
    env = dict(os.environ if base_env is None else base_env)
    resolved = snapshot_dir.resolve()
    entries: list[str] = [str(resolved)]
    src_dir = resolved / 'src'
    if src_dir.is_dir():
        entries.append(str(src_dir))
    existing = env.get('PYTHONPATH', '').strip()
    if existing:
        entries.append(existing)
    env['PYTHONPATH'] = os.pathsep.join(entries)
    return env


def cleanup_snapshot(snapshot_dir: Path | None) -> None:
    if snapshot_dir is None or not snapshot_dir.exists():
        return
    # verified-live: remove top-level directory symlinks/junctions first so rmtree never recurses into target trees.
    for link_name in SNAPSHOT_LINK_DIRS:
        candidate = snapshot_dir / link_name
        if candidate.is_symlink():
            with contextlib.suppress(OSError):
                candidate.unlink()
        elif os.name == 'nt' and candidate.exists():
            with contextlib.suppress(OSError):
                candidate.rmdir()
    shutil.rmtree(snapshot_dir, ignore_errors=True)


def prune_stale_snapshots(*, base_dir: Path | None = None, max_age_seconds: float = 3600.0) -> int:
    root = snapshots_root(base_dir)
    if not root.is_dir():
        return 0
    cutoff = time.time() - max(0.0, max_age_seconds)
    removed = 0
    for entry in list(root.iterdir()):
        if not entry.is_dir():
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime <= cutoff:
            cleanup_snapshot(entry)
            removed += 1
    return removed
