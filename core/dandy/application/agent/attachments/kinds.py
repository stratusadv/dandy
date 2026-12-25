"""The attachment vocabulary: kinds, recognized media, size limits, and the value object."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class TurnAttachment:
    """One file attached to a turn, classified for how it reaches the model.

    Every attachment is copied under `<project>/.dandy/attachments/` as
    `delivery_path` so the turn does not depend on the user's original file
    surviving; `image` and `audio` attachments reach the LLM as native content
    parts read from that copy, and a `project_file` attachment is named in the
    message text so the agent reads it with its own tools.
    """

    source_path: Path
    kind: str
    delivery_path: Path | None = None


"""The attachment vocabulary: kinds, recognized media, and size limits."""

ATTACHMENT_KIND_IMAGE = 'image'
ATTACHMENT_KIND_AUDIO = 'audio'
ATTACHMENT_KIND_PROJECT_FILE = 'project_file'

_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
_AUDIO_EXTENSIONS = {'.mp3', '.wav', '.ogg', '.m4a', '.flac'}

ATTACHMENT_MAX_FILE_BYTES = 25 * 1024 * 1024
