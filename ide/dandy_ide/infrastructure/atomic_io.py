from datetime import datetime
import json
import os
from pathlib import Path
import tempfile
from typing import Any
import contextlib


def backup_path_for(path: Path) -> Path:
    return path.with_name(f'{path.name}.bak')


def _write_temp_and_replace(target: Path, content: str, *, fsync: bool = True) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='w',
            encoding='utf-8',
            dir=target.parent,
            prefix=f'.{target.name}.',
            suffix='.tmp',
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            if fsync:
                with contextlib.suppress(OSError):
                    os.fsync(handle.fileno())
        tmp_path.replace(target)
        tmp_path = None
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)


def atomic_write_text(
    path: Path, content: str, *, backup: bool = False, fsync: bool = True
) -> None:
    """Atomically replace *path* via a sibling temp file, optionally keeping a rolling .bak."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.is_file() and not path.is_symlink():
        try:
            existing = path.read_text(encoding='utf-8')
            if existing.strip():
                _write_temp_and_replace(backup_path_for(path), existing, fsync=False)
        except OSError:
            pass
    _write_temp_and_replace(path, content, fsync=fsync)


def _quarantine_corrupt_file(path: Path) -> Path | None:
    if not path.is_file():
        return None
    stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')
    candidate = path.with_name(f'{path.name}.corrupt.{stamp}')
    counter = 2
    while candidate.exists():
        candidate = path.with_name(f'{path.name}.corrupt.{stamp}-{counter}')
        counter += 1
    try:
        path.replace(candidate)
    except OSError:
        return None
    else:
        return candidate


# Dynamic seam: parsed user JSON object from disk with arbitrary schema keys.
def _read_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return loaded if isinstance(loaded, dict) else None


def load_json_object_with_recovery(path: Path) -> tuple[dict[str, Any], str | None]:
    """Load a JSON object from *path*, recovering from .bak if missing or corrupted.

    Returns ``(data, recovery_notice)``. ``recovery_notice`` is ``None`` on a clean read
    (or when neither the primary file nor a backup exists yet).
    """
    bak = backup_path_for(path)
    if not path.exists():
        recovered = _read_json_dict(bak)
        if recovered is not None:
            with contextlib.suppress(OSError):
                _write_temp_and_replace(path, json.dumps(recovered, indent=2), fsync=True)
            return recovered, f'Recovered {path.name} from backup'
        return {}, None

    primary = _read_json_dict(path)
    if primary is not None:
        return primary, None

    quarantined = _quarantine_corrupt_file(path)
    recovered = _read_json_dict(bak)
    if recovered is not None:
        with contextlib.suppress(OSError):
            _write_temp_and_replace(path, json.dumps(recovered, indent=2), fsync=True)
        return recovered, f'Recovered {path.name} from backup after corruption'

    if quarantined is not None:
        return {}, f'Reset corrupted {path.name} (saved copy as {quarantined.name})'
    return {}, f'Reset unreadable {path.name}'
