import stat
from pathlib import Path

import pygame

from dandy_ide.domain.exceptions import DocumentNotReadableExternalError
from dandy_ide.domain.explorer import ImageMetadata, image_format_label, is_vector_image_path

MAX_IMAGE_FILE_BYTES = 25 * 1024 * 1024
MAX_SVG_IMAGE_BYTES = 2 * 1024 * 1024


class FileImageRepository:
    def inspect(self, path: str) -> ImageMetadata:
        target = Path(path)
        try:
            stat_result = target.stat()
        except OSError as error:
            error_message = f'{path}: {error}'
            raise DocumentNotReadableExternalError(error_message) from error
        if not stat.S_ISREG(stat_result.st_mode):
            error_message = f'{path}: not a regular file'
            raise DocumentNotReadableExternalError(error_message)
        if stat_result.st_size <= 0:
            error_message = f'{path}: empty image file'
            raise DocumentNotReadableExternalError(error_message)
        max_bytes = MAX_SVG_IMAGE_BYTES if is_vector_image_path(path) else MAX_IMAGE_FILE_BYTES
        if stat_result.st_size > max_bytes:
            error_message = f'{path}: image exceeds maximum supported size ({max_bytes} bytes)'
            raise DocumentNotReadableExternalError(error_message)

        try:
            surface = pygame.image.load(str(target))
        except (pygame.error, OSError, ValueError) as error:
            error_message = f'{path}: {error}'
            raise DocumentNotReadableExternalError(error_message) from error

        width, height = surface.get_size()
        if width <= 0 or height <= 0:
            error_message = f'{path}: invalid image dimensions'
            raise DocumentNotReadableExternalError(error_message)

        has_alpha = bool(
            is_vector_image_path(path)
            or surface.get_masks()[3] != 0
            or (surface.get_flags() & pygame.SRCALPHA)
            or surface.get_colorkey() is not None
        )
        return ImageMetadata(
            width=width,
            height=height,
            file_size_bytes=stat_result.st_size,
            format_label=image_format_label(path),
            has_alpha=has_alpha,
        )
