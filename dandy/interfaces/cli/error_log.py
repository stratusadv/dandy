import json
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


def log_cli_error(
    project_base_path: Path,
    context: str,
    error: BaseException,
    session_name: str | None = None,
    turn_number: int | None = None,
) -> Path | None:
    """Append one JSON line per error to the project's CLI error log.

    The log lives at ``<project>/.dandy/logs/errors.log`` as JSONL (timestamp,
    context, session name, turn number, error type, message, traceback) so
    entries correlate with saved sessions and parse mechanically. It is
    append-only; once it passes ``ERROR_LOG_MAX_BYTES`` it rotates to
    ``errors.log.1`` (one kept generation) instead of trimming history.
    Writing is best effort: a failure to log never raises into the CLI, and
    ``None`` is returned when the entry could not be written.
    """
    try:
        log_path = error_log_path(project_base_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        if log_path.is_file() and log_path.stat().st_size >= ERROR_LOG_MAX_BYTES:
            log_path.replace(log_path.with_name(_ROTATED_LOG_FILE_NAME))

        entry = {
            'timestamp': datetime.now(UTC).isoformat(),
            'context': context,
            'session': session_name,
            'turn': turn_number,
            'error_type': type(error).__name__,
            'message': str(error),
            'traceback': ''.join(traceback.format_exception(error)),
        }

        with open(log_path, 'a', encoding='utf-8') as log_file:
            log_file.write(json.dumps(entry) + '\n')
    except Exception:
        return None

    return log_path
