from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path
import re
import shutil

from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.exceptions import FileUsageError
from dandy.shared.files import encode_file_header_to_base64
from dandy.shared.media import get_image_mime_type_from_base64_string
from dandy_ide.domain.exceptions import DandyExternalError, DandyUsageError

MAX_IMAGE_ATTACHMENT_BYTES = 20 * 1024 * 1024
SUPPORTED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'}
)
_SAFE_NAME_RE = re.compile(r'[^A-Za-z0-9._-]+')


def _sanitize_filename(name: str, fallback: str = 'image.png') -> str:
    cleaned = _SAFE_NAME_RE.sub('_', name.strip()).strip('._')
    return cleaned or fallback


def _unique_destination(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    counter = 2
    suffix = candidate.suffix
    stem = candidate.name[: -len(suffix)] if suffix else candidate.name
    while candidate.exists():
        candidate = directory / f'{stem}-{counter}{suffix}'
        counter += 1
    return candidate


def _attachment_directory(project_root: str) -> Path:
    root = Path(project_root).resolve()
    directory = root / DANDY_LOCAL_DIRECTORY_NAME / 'attachments'
    directory.mkdir(parents=True, exist_ok=True)
    return directory


class DiskImageAttachmentStore:
    """Validates and copies user-uploaded images into `<project>/.dandy/attachments/`."""

    def stage_image(self, source_path: str, project_root: str) -> str:
        raw = source_path.strip()
        if not raw:
            error_message = 'No image file selected'
            raise DandyUsageError(error_message)
        source = Path(raw).expanduser().resolve()
        if not source.is_file():
            error_message = f'Image file not found: {source.name}'
            raise DandyUsageError(error_message)
        suffix = source.suffix.lower()
        if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
            error_message = f'Unsupported image format: {source.suffix or source.name}'
            raise DandyUsageError(error_message)
        try:
            size_bytes = source.stat().st_size
        except OSError as error:
            error_message = f'Could not read image "{source.name}": {error}'
            raise DandyExternalError(error_message) from error
        if size_bytes == 0:
            error_message = f'Image file "{source.name}" is empty'
            raise DandyUsageError(error_message)
        if size_bytes > MAX_IMAGE_ATTACHMENT_BYTES:
            limit_mb = MAX_IMAGE_ATTACHMENT_BYTES // (1024 * 1024)
            error_message = f'Image "{source.name}" exceeds {limit_mb} MB limit'
            raise DandyUsageError(error_message)
        try:
            header_b64 = encode_file_header_to_base64(source)
            mime_type = get_image_mime_type_from_base64_string(header_b64)
        except (FileUsageError, OSError) as error:
            error_message = f'"{source.name}" is not a valid image file'
            raise DandyUsageError(error_message) from error
        if not mime_type.startswith('image/'):
            error_message = f'"{source.name}" is not a supported image ({mime_type})'
            raise DandyUsageError(error_message)

        root = Path(project_root).resolve()
        attachments_dir = _attachment_directory(project_root)
        if source.is_relative_to(attachments_dir):
            return source.relative_to(root).as_posix()
        stamp = datetime.now().astimezone().strftime('%Y%m%dT%H%M%S')
        safe_name = _sanitize_filename(source.name, fallback=f'image{suffix}')
        destination = _unique_destination(attachments_dir, f'{stamp}__{safe_name}')
        try:
            shutil.copyfile(source, destination)
        except OSError as error:
            error_message = f'Could not copy image "{source.name}": {error}'
            raise DandyExternalError(error_message) from error
        return destination.relative_to(root).as_posix()

    def stage_image_bytes(
        self,
        image_bytes: bytes,
        project_root: str,
        *,
        extension: str = '.png',
        prefix: str = 'pasted',
    ) -> str:
        if not image_bytes:
            error_message = 'Clipboard image is empty'
            raise DandyUsageError(error_message)
        if len(image_bytes) > MAX_IMAGE_ATTACHMENT_BYTES:
            limit_mb = MAX_IMAGE_ATTACHMENT_BYTES // (1024 * 1024)
            error_message = f'Pasted image exceeds {limit_mb} MB limit'
            raise DandyUsageError(error_message)
        header_b64 = base64.b64encode(image_bytes[:64]).decode('ascii')
        try:
            mime_type = get_image_mime_type_from_base64_string(header_b64)
        except FileUsageError as error:
            error_message = 'Clipboard does not contain a valid image'
            raise DandyUsageError(error_message) from error
        if not mime_type.startswith('image/'):
            error_message = f'Unsupported clipboard image format ({mime_type})'
            raise DandyUsageError(error_message)
        normalized_ext = extension.lower() if extension.startswith('.') else f'.{extension.lower()}'
        if normalized_ext not in SUPPORTED_IMAGE_EXTENSIONS:
            normalized_ext = '.png'
        root = Path(project_root).resolve()
        attachments_dir = _attachment_directory(project_root)
        stamp = datetime.now().astimezone().strftime('%Y%m%dT%H%M%S')
        safe_prefix = _sanitize_filename(prefix, fallback='pasted')
        destination = _unique_destination(
            attachments_dir, f'{stamp}__{safe_prefix}{normalized_ext}'
        )
        try:
            destination.write_bytes(image_bytes)
        except OSError as error:
            error_message = f'Could not save pasted image: {error}'
            raise DandyExternalError(error_message) from error
        return destination.relative_to(root).as_posix()

    def stage_text_file(self, source_path: str, project_root: str) -> str:
        raw = source_path.strip()
        if not raw:
            error_message = 'No file selected'
            raise DandyUsageError(error_message)
        source = Path(raw).expanduser().resolve()
        if not source.is_file():
            error_message = f'File not found: {source.name}'
            raise DandyUsageError(error_message)
        try:
            size_bytes = source.stat().st_size
        except OSError as error:
            error_message = f'Could not read "{source.name}": {error}'
            raise DandyExternalError(error_message) from error
        if size_bytes == 0:
            error_message = f'File "{source.name}" is empty'
            raise DandyUsageError(error_message)
        if size_bytes > MAX_IMAGE_ATTACHMENT_BYTES:
            limit_mb = MAX_IMAGE_ATTACHMENT_BYTES // (1024 * 1024)
            error_message = f'File "{source.name}" exceeds {limit_mb} MB limit'
            raise DandyUsageError(error_message)
        try:
            with source.open('rb') as handle:
                sample = handle.read(4096)
        except OSError as error:
            error_message = f'Could not read "{source.name}": {error}'
            raise DandyExternalError(error_message) from error
        if b'\x00' in sample:
            error_message = f'"{source.name}" appears to be a binary file'
            raise DandyUsageError(error_message)

        root = Path(project_root).resolve()
        attachments_dir = _attachment_directory(project_root)
        if source.is_relative_to(attachments_dir):
            return source.relative_to(root).as_posix()
        stamp = datetime.now().astimezone().strftime('%Y%m%dT%H%M%S')
        safe_name = _sanitize_filename(source.name, fallback='attachment.txt')
        destination = _unique_destination(attachments_dir, f'{stamp}__{safe_name}')
        try:
            shutil.copyfile(source, destination)
        except OSError as error:
            error_message = f'Could not copy "{source.name}": {error}'
            raise DandyExternalError(error_message) from error
        return destination.relative_to(root).as_posix()

    def stage_pasted_text(self, text: str, project_root: str, *, prefix: str = 'pasted') -> str:
        normalized = text.replace('\r\n', '\n').replace('\r', '\n')
        if not normalized.strip():
            error_message = 'Pasted text is empty'
            raise DandyUsageError(error_message)
        encoded = normalized.encode('utf-8')
        if len(encoded) > MAX_IMAGE_ATTACHMENT_BYTES:
            limit_mb = MAX_IMAGE_ATTACHMENT_BYTES // (1024 * 1024)
            error_message = f'Pasted text exceeds {limit_mb} MB limit'
            raise DandyUsageError(error_message)
        root = Path(project_root).resolve()
        attachments_dir = _attachment_directory(project_root)
        stamp = datetime.now().astimezone().strftime('%Y%m%dT%H%M%S')
        line_count = normalized.count('\n') + 1
        safe_prefix = _sanitize_filename(prefix, fallback='pasted')
        destination = _unique_destination(
            attachments_dir, f'{stamp}__{safe_prefix}_{line_count}lines.txt'
        )
        try:
            destination.write_bytes(encoded)
        except OSError as error:
            error_message = f'Could not save pasted text: {error}'
            raise DandyExternalError(error_message) from error
        return destination.relative_to(root).as_posix()

    def stage_attachment(self, source_path: str, project_root: str) -> tuple[str, str]:
        source = Path(source_path.strip()).expanduser()
        if source.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS:
            return self.stage_image(source_path, project_root), 'image'
        return self.stage_text_file(source_path, project_root), 'file'
