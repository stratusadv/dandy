"""Attachment *delivery*: classifying, copying into the project, and pricing.

The detected paths become `TurnAttachment` objects — each copied into
`<project>/.dandy/attachments/` so the conversation never depends on the
user's original file — with media classification driven by the file's magic
header rather than its suffix, and a token estimate for the context-fit check.
"""

from __future__ import annotations

import contextlib
import shutil
from datetime import UTC, datetime
from pathlib import Path

from dandy.application.agent.attachments.kinds import (
    ATTACHMENT_KIND_AUDIO,
    ATTACHMENT_KIND_IMAGE,
    ATTACHMENT_KIND_PROJECT_FILE,
    ATTACHMENT_MAX_FILE_BYTES,
    _AUDIO_EXTENSIONS,
    _IMAGE_EXTENSIONS,
    TurnAttachment,
)
from dandy.domain.message.media import base64_length_for_file_size
from dandy.domain.tokens.estimate import (
    get_estimated_token_count_for_audio_length,
    get_estimated_token_count_for_image,
)
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import FileExternalError, FileUsageError
from dandy.shared.files import encode_file_header_to_base64
from dandy.shared.media import (
    get_audio_mime_type_from_base64_string,
    get_image_mime_type_from_base64_string,
)


def _sniff_mime_type(file_path: Path, kind: str) -> str | None:
    """The sniffed MIME type of a media file, or `None` when it is not that media.

    Classification starts from the extension, but the wire format is decided by
    the file's magic header (that is what the message builders sniff when they
    base64 the file), so an extension that lies about its contents is caught
    here rather than blowing up on the way to the provider.
    """
    try:
        header = encode_file_header_to_base64(file_path)
    except (FileUsageError, OSError):
        return None

    sniffer = (
        get_image_mime_type_from_base64_string
        if kind == ATTACHMENT_KIND_IMAGE
        else get_audio_mime_type_from_base64_string
    )

    try:
        mime_type = sniffer(header)
    except FileUsageError:
        return None

    prefix = f'{kind}/'

    if not mime_type.startswith(prefix):
        return None

    return mime_type


def _attachment_kind(file_path: Path) -> str:
    """Classify a file by the header it actually has, falling back to its suffix.

    An image or audio extension is only trusted when the file's magic header
    agrees; anything else becomes a `project_file`, which the agent reads with
    its own tools instead of the provider rejecting the request.
    """
    suffix = file_path.suffix.lower()

    for kind in (ATTACHMENT_KIND_IMAGE, ATTACHMENT_KIND_AUDIO):
        extensions = _IMAGE_EXTENSIONS if kind == ATTACHMENT_KIND_IMAGE else _AUDIO_EXTENSIONS

        if suffix in extensions and _sniff_mime_type(file_path, kind) is not None:
            return kind

    return ATTACHMENT_KIND_PROJECT_FILE


def _size_issue(file_path: Path) -> str | None:
    """Why the file cannot go on a turn, or `None` when it can."""
    try:
        size_bytes = file_path.stat().st_size
    except OSError as error:
        return f'Could not be read ({error.strerror or error})'

    if size_bytes == 0:
        return 'is empty'

    if size_bytes > ATTACHMENT_MAX_FILE_BYTES:
        size_mb = size_bytes / (1024 * 1024)
        limit_mb = ATTACHMENT_MAX_FILE_BYTES / (1024 * 1024)
        return f'is too large ({size_mb:.1f} MB; max {limit_mb:.0f} MB)'

    return None


def _delivery_name(file_path: Path) -> str:
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S')
    return f'{stamp}__{file_path.name}'


def _unique_delivery_path(directory: Path, name: str) -> Path:
    delivery = directory / name
    counter = 2
    suffix = Path(name).suffix
    stem = Path(name).name[: -len(suffix)] if suffix else name

    while delivery.exists():
        delivery = directory / f'{stem}-{counter}{suffix}'
        counter += 1

    return delivery


def prepare_turn_attachments(
    paths: list[Path], base_path: Path
) -> tuple[list[TurnAttachment], list[str]]:
    """Classify the detected paths and copy them into the project.

    Every file is copied into `<base>/.dandy/attachments/`: media parts store
    that path (the payload is read from disk per request), and a project file
    is named in the message text so the agent reads it with its read_file tool.
    The conversation therefore never depends on the user's original file.
    Empty, unreadable and oversized files become issue strings and never raise,
    so a mis-detected token costs the user a notice rather than their message.
    """
    attachments: list[TurnAttachment] = []
    issues: list[str] = []

    for source_path in paths:
        try:
            size_issue = _size_issue(source_path)

            if size_issue is not None:
                issues.append(f'"{source_path.name}" {size_issue}')
                continue

            kind = _attachment_kind(source_path)
            directory = base_path / DANDY_LOCAL_DIRECTORY_NAME / 'attachments'
            directory.mkdir(parents=True, exist_ok=True)
            delivery_path = _unique_delivery_path(directory, _delivery_name(source_path))
            shutil.copyfile(source_path, delivery_path)
            attachments.append(
                TurnAttachment(source_path=source_path, kind=kind, delivery_path=delivery_path)
            )
        except (FileUsageError, FileExternalError, OSError) as error:
            issues.append(f'Could not attach "{source_path.name}": {error}')

    return attachments, issues


def attachments_token_count(attachments: list[TurnAttachment]) -> int:
    """The calibrated token estimate the attachments add to a turn.

    Images are priced at the high-detail default (they are attached at the
    wire default `auto`, which the estimator treats as high); audio is priced
    on its base64 payload size computed from the file size on disk.
    """
    token_count = 0

    for attachment in attachments:
        if attachment.kind == ATTACHMENT_KIND_IMAGE:
            token_count += get_estimated_token_count_for_image(detail='auto')
        elif attachment.kind == ATTACHMENT_KIND_AUDIO:
            priced_path = attachment.delivery_path or attachment.source_path
            with contextlib.suppress(OSError):
                file_size = priced_path.stat().st_size
                token_count += get_estimated_token_count_for_audio_length(
                    base64_length_for_file_size(file_size)
                )

    return token_count
