"""The session summaries the webview index shows beside session files."""

import json
from pathlib import Path
from typing import Any

# Dynamic seam: the session JSON is the AgentSession snapshot as written;
# the summary reads a handful of optional fields, so its shape stays open.


def is_session_path(relative_path: str) -> bool:
    parts = relative_path.split('/')
    return len(parts) >= 3 and parts[0] == 'agent' and parts[1] == 'sessions'


def read_session_summary(file_path: Path) -> dict[str, Any] | None:
    # best-effort: a session file the index cannot parse contributes no
    # summary, never an error — measured: partially written session files
    # appear while a turn is saving.
    try:
        record = json.loads(file_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None

    if not isinstance(record, dict):
        return None

    session_data = record.get('session')
    session_dict = session_data if isinstance(session_data, dict) else {}
    messages = session_dict.get('messages')

    return {
        'name': record.get('name'),
        'created_at': record.get('created_at'),
        'updated_at': record.get('updated_at'),
        'message_count': len(messages) if isinstance(messages, list) else 0,
        'token_count': session_dict.get('token_count'),
        'model': session_dict.get('model'),
    }
