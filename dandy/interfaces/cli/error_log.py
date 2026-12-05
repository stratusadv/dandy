import traceback
from datetime import UTC, datetime
from pathlib import Path

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, LOGS_DIRECTORY_NAME

_ERROR_LOG_FILE_NAME = 'errors.log'
_ROTATED_LOG_FILE_NAME = 'errors.log.1'
ERROR_LOG_MAX_BYTES = 1_000_000


def error_log_path(project_base_path: Path) -> Path:
    return Path(
        project_base_path, DANDY_LOCAL_DIRECTORY_NAME, LOGS_DIRECTORY_NAME, _ERROR_LOG_FILE_NAME
    )


def _entry_header(context: str, session_name: str | None, turn_number: int | None) -> str:
    timestamp = datetime.now(UTC).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    parts = [context]

    if session_name:
        parts.append(f'session "{session_name}"')
    if turn_number is not None:
        parts.append(f'turn {turn_number}')

    return f'[{timestamp}] {" · ".join(part for part in parts if part)}'


def log_cli_error(
    project_base_path: Path,
    context: str,
    error: BaseException,
    session_name: str | None = None,
    turn_number: int | None = None,
) -> Path | None:
    """Append an error and its traceback to the project's CLI error log.

    The log lives at ``<project>/.dandy/logs/errors.log`` as plain text: one
    ``[timestamp] context · session · turn`` header line followed by the
    traceback, so the file reads top to bottom in a terminal or an editor. The
    structured (JSON) form of a failed turn's error is not duplicated here — it
    lives in the saved session as ``last_error``. Entries are separated by a
    blank line, the log is append-only, and once it passes
    ``ERROR_LOG_MAX_BYTES`` it rotates to ``errors.log.1`` (one kept
    generation) instead of trimming history. Writing is best effort: a failure
    to log never raises into the CLI, and ``None`` is returned when the entry
    could not be written.
    """
    try:
        log_path = error_log_path(project_base_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        if log_path.is_file() and log_path.stat().st_size >= ERROR_LOG_MAX_BYTES:
            log_path.replace(log_path.with_name(_ROTATED_LOG_FILE_NAME))

        header = _entry_header(context, session_name, turn_number)
        entry_text = f'{header}\n{"".join(traceback.format_exception(error)).rstrip()}\n'

        needs_separator = log_path.is_file() and log_path.stat().st_size > 0

        with open(log_path, 'a', encoding='utf-8') as log_file:
            if needs_separator:
                log_file.write('\n')
            log_file.write(entry_text)
    except Exception:
        # Declared best-effort path: a failure to write the error log must never
        # replace the failure it is recording, so nothing here may raise.
        return None

    return log_path
