import contextlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, LOGS_DIRECTORY_NAME

_SENSITIVE_KEY_SUBSTRINGS: tuple[str, ...] = (
    'api_key',
    'authorization',
    'bearer_token',
    'password',
    'secret',
)
_SECRET_VALUE_PATTERN = re.compile(
    r'(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}|(sk-[A-Za-z0-9_-]{12,})', re.IGNORECASE
)


def _redact_payload(value: Any, *, key_hint: str = '') -> Any:
    lowered_key = key_hint.lower()
    if any(token in lowered_key for token in _SENSITIVE_KEY_SUBSTRINGS):
        return '<redacted>'
    if isinstance(value, str):
        return _SECRET_VALUE_PATTERN.sub(
            lambda match: f'{match.group(1)}<redacted>' if match.group(1) else '<redacted>', value
        )
    if isinstance(value, dict):
        return {str(k): _redact_payload(v, key_hint=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_payload(item) for item in value]
    return value


def arm_flight_recording() -> None:
    """Start filling the flight buffer so a later failure has a trail to dump.

    Event builders only do their work while a formal recording runs, unless a host
    asks for capture. Hosts such as Dandy IDE arm this at startup so post-mortem
    failure dumps written after a failed turn capture the request trail that
    led to the failure.
    """
    Recorder.capture_flight_events = True


def save_flight_recording(
    project_base_path: Path, session_name: str | None, label: str
) -> Path | None:
    """Dump the flight recorder's recent events to a per-failure JSON file.

    The file lands at ``<project>/.dandy/logs/flight-<session>-<label>.json``
    and carries the bounded ring buffer of recorder events (requests,
    responses, retries, failures, tool calls) that led up to the failure,
    whether or not a formal recording was running. Best effort: any failure
    returns ``None`` and never raises into the caller.
    """
    try:
        events = Recorder.snapshot_flight_events()

        if not events:
            return None

        safe_session = re.sub(r'[^a-zA-Z0-9_-]+', '-', session_name or 'session').strip('-')
        safe_label = re.sub(r'[^a-zA-Z0-9_-]+', '-', label).strip('-')
        file_name = f'flight-{safe_session or "session"}-{safe_label or "event"}.json'
        file_path = Path(
            project_base_path, DANDY_LOCAL_DIRECTORY_NAME, LOGS_DIRECTORY_NAME, file_name
        )
        file_path.parent.mkdir(parents=True, exist_ok=True)

        payload = _redact_payload(
            {
                'session': session_name,
                'label': label,
                'saved_at': datetime.now(UTC).isoformat(),
                'events': [event.model_dump(mode='json') for event in events],
            }
        )

        file_path.write_text(json.dumps(payload, indent=2, default=str), encoding='utf-8')
        if os.name == 'posix':
            with contextlib.suppress(OSError):
                file_path.chmod(0o600)
    except Exception:
        # Declared best-effort path: a failed dump must never replace the
        # failure it documents, so nothing here may raise into the caller.
        return None

    return file_path
