"""Turn attachments: files the user's message points at.

Two reasons to change, two modules — `detection` (which words in the message
text are file paths) and `delivery` (classifying, copying, and pricing them) —
plus the shared `kinds` vocabulary. This package path stays the import
surface the CLI and the agent use.
"""

from dandy.application.agent.attachments.delivery import (
    attachments_token_count,
    prepare_turn_attachments,
)
from dandy.application.agent.attachments.detection import detect_attachment_paths
from dandy.application.agent.attachments.kinds import (
    ATTACHMENT_KIND_AUDIO,
    ATTACHMENT_KIND_IMAGE,
    ATTACHMENT_KIND_PROJECT_FILE,
    ATTACHMENT_MAX_FILE_BYTES,
    TurnAttachment,
)

__all__ = [
    'ATTACHMENT_KIND_AUDIO',
    'ATTACHMENT_KIND_IMAGE',
    'ATTACHMENT_KIND_PROJECT_FILE',
    'ATTACHMENT_MAX_FILE_BYTES',
    'TurnAttachment',
    'attachments_token_count',
    'detect_attachment_paths',
    'prepare_turn_attachments',
]
