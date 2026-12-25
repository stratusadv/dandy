from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dandy_ide.domain.animation import smooth_approach

RASTER_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.ico', '.tif', '.tiff', '.tga'}
)
VECTOR_IMAGE_EXTENSIONS: frozenset[str] = frozenset({'.svg'})
IMAGE_EXTENSIONS: frozenset[str] = RASTER_IMAGE_EXTENSIONS | VECTOR_IMAGE_EXTENSIONS

FORMAT_LABEL_BY_EXTENSION: dict[str, str] = {
    '.png': 'PNG',
    '.jpg': 'JPEG',
    '.jpeg': 'JPEG',
    '.webp': 'WEBP',
    '.gif': 'GIF',
    '.bmp': 'BMP',
    '.ico': 'ICO',
    '.tif': 'TIFF',
    '.tiff': 'TIFF',
    '.tga': 'TGA',
    '.svg': 'SVG',
}

IMAGE_ZOOM_MODE_FIT = 'fit'
IMAGE_ZOOM_MODE_MANUAL = 'manual'

IMAGE_BACKDROP_CHECKER = 'checker'
IMAGE_BACKDROP_DARK = 'dark'
IMAGE_BACKDROP_LIGHT = 'light'
IMAGE_BACKDROPS: tuple[str, ...] = (
    IMAGE_BACKDROP_CHECKER,
    IMAGE_BACKDROP_DARK,
    IMAGE_BACKDROP_LIGHT,
)

MIN_IMAGE_ZOOM = 0.1
MAX_IMAGE_ZOOM = 8.0
IMAGE_ZOOM_STEPS: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0)
DEFAULT_COMFORTABLE_VECTOR_PIXELS = 280.0


def is_image_path(path: str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def is_vector_image_path(path: str) -> bool:
    return Path(path).suffix.lower() in VECTOR_IMAGE_EXTENSIONS


def image_format_label(path: str) -> str:
    suffix = Path(path).suffix.lower()
    return FORMAT_LABEL_BY_EXTENSION.get(suffix, 'IMAGE')


def format_byte_size(byte_count: int) -> str:
    clamped = max(0, int(byte_count))
    if clamped < 1024:
        return f'{clamped} B'
    if clamped < 1024 * 1024:
        return f'{clamped / 1024.0:.1f} KB'
    return f'{clamped / (1024.0 * 1024.0):.1f} MB'


@dataclass(frozen=True)
class ImageMetadata:
    width: int
    height: int
    file_size_bytes: int
    format_label: str
    has_alpha: bool = False


class ImagePreview:
    def __init__(
        self,
        path: str,
        width: int,
        height: int,
        file_size_bytes: int,
        format_label: str,
        *,
        has_alpha: bool = False,
        is_vector: bool = False,
        has_source: bool = False,
    ) -> None:
        self.path: str = path
        self.width: int = max(0, int(width))
        self.height: int = max(0, int(height))
        self.file_size_bytes: int = max(0, int(file_size_bytes))
        self.format_label: str = format_label
        self.has_alpha: bool = has_alpha
        self.is_vector: bool = is_vector
        self.has_source: bool = has_source
        self.show_source: bool = False
        self.zoom_mode: str = IMAGE_ZOOM_MODE_FIT
        self.zoom_level: float = 1.0
        self.pan_x: float = 0.0
        self.pan_y: float = 0.0
        self.target_pan_x: float = 0.0
        self.target_pan_y: float = 0.0
        self.backdrop: str = IMAGE_BACKDROP_CHECKER

    @property
    def is_animating(self) -> bool:
        return (
            abs(self.target_pan_x - self.pan_x) >= 1e-3
            or abs(self.target_pan_y - self.pan_y) >= 1e-3
        )

    @property
    def dimensions_label(self) -> str:
        if self.width > 0 and self.height > 0:
            return f'{self.width}×{self.height}'
        return self.format_label

    @property
    def backdrop_label(self) -> str:
        if self.backdrop == IMAGE_BACKDROP_DARK:
            return 'Dark'
        if self.backdrop == IMAGE_BACKDROP_LIGHT:
            return 'Light'
        return 'Grid'

    def effective_scale(
        self,
        viewport_width: int,
        viewport_height: int,
        comfortable_vector_pixels: float = DEFAULT_COMFORTABLE_VECTOR_PIXELS,
    ) -> float:
        if self.zoom_mode == IMAGE_ZOOM_MODE_MANUAL:
            return self.zoom_level
        if self.width <= 0 or self.height <= 0 or viewport_width <= 0 or viewport_height <= 0:
            return 1.0
        fit_scale = min(viewport_width / float(self.width), viewport_height / float(self.height))
        if self.is_vector:
            largest_dimension = float(max(self.width, self.height))
            comfortable_cap = max(1.0, float(comfortable_vector_pixels) / largest_dimension)
            return max(MIN_IMAGE_ZOOM, min(fit_scale, comfortable_cap))
        return max(MIN_IMAGE_ZOOM, min(1.0, fit_scale))

    def target_dimensions(
        self,
        viewport_width: int,
        viewport_height: int,
        comfortable_vector_pixels: float = DEFAULT_COMFORTABLE_VECTOR_PIXELS,
    ) -> tuple[int, int]:
        if self.width <= 0 or self.height <= 0:
            return (0, 0)
        scale = self.effective_scale(
            viewport_width, viewport_height, comfortable_vector_pixels=comfortable_vector_pixels
        )
        rendered_width = max(1, round(self.width * scale))
        rendered_height = max(1, round(self.height * scale))
        return (rendered_width, rendered_height)

    def zoom_label(self, display_scale: float | None = None) -> str:
        if self.zoom_mode == IMAGE_ZOOM_MODE_FIT:
            return 'Fit'
        shown_scale = display_scale if display_scale is not None else self.zoom_level
        return f'{round(shown_scale * 100)}%'

    def summary_meta(self, display_scale: float | None = None) -> str:
        parts = [self.format_label]
        if self.width > 0 and self.height > 0:
            parts.append(f'{self.width}×{self.height}')
        if self.file_size_bytes > 0:
            parts.append(format_byte_size(self.file_size_bytes))
        if display_scale is not None and self.zoom_mode == IMAGE_ZOOM_MODE_FIT:
            parts.append(f'{round(display_scale * 100)}%')
        return ' · '.join(parts)

    def zoom_in(self, reference_scale: float | None = None) -> float:
        current = (
            self.zoom_level
            if self.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
            else (reference_scale if reference_scale is not None else 1.0)
        )
        chosen = MAX_IMAGE_ZOOM
        for step in IMAGE_ZOOM_STEPS:
            if step > current + 1e-4:
                chosen = step
                break
        return self.set_zoom(chosen)

    def zoom_out(self, reference_scale: float | None = None) -> float:
        current = (
            self.zoom_level
            if self.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
            else (reference_scale if reference_scale is not None else 1.0)
        )
        chosen = MIN_IMAGE_ZOOM
        for step in reversed(IMAGE_ZOOM_STEPS):
            if step < current - 1e-4:
                chosen = step
                break
        return self.set_zoom(chosen)

    def set_zoom(self, scale: float) -> float:
        self.zoom_mode = IMAGE_ZOOM_MODE_MANUAL
        self.zoom_level = max(MIN_IMAGE_ZOOM, min(float(scale), MAX_IMAGE_ZOOM))
        return self.zoom_level

    def set_fit(self) -> None:
        self.zoom_mode = IMAGE_ZOOM_MODE_FIT
        self.zoom_level = 1.0
        self.reset_pan()

    def set_actual_size(self) -> None:
        self.zoom_mode = IMAGE_ZOOM_MODE_MANUAL
        self.zoom_level = 1.0
        self.reset_pan()

    def toggle_fit(self) -> str:
        if self.zoom_mode == IMAGE_ZOOM_MODE_FIT:
            self.set_actual_size()
        else:
            self.set_fit()
        return self.zoom_mode

    def reset_pan(self) -> None:
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.target_pan_x = 0.0
        self.target_pan_y = 0.0

    def pan(self, delta_x: float, delta_y: float, animated: bool = False) -> None:
        self.target_pan_x += float(delta_x)
        self.target_pan_y += float(delta_y)
        if not animated:
            self.pan_x = self.target_pan_x
            self.pan_y = self.target_pan_y

    def clamp_pan(
        self, rendered_width: int, rendered_height: int, viewport_width: int, viewport_height: int
    ) -> None:
        max_pan_x = max(0.0, (rendered_width - viewport_width) / 2.0)
        max_pan_y = max(0.0, (rendered_height - viewport_height) / 2.0)
        self.target_pan_x = max(-max_pan_x, min(self.target_pan_x, max_pan_x))
        self.target_pan_y = max(-max_pan_y, min(self.target_pan_y, max_pan_y))
        self.pan_x = max(-max_pan_x, min(self.pan_x, max_pan_x))
        self.pan_y = max(-max_pan_y, min(self.pan_y, max_pan_y))

    def cycle_backdrop(self) -> str:
        try:
            current_index = IMAGE_BACKDROPS.index(self.backdrop)
        except ValueError:
            current_index = -1
        self.backdrop = IMAGE_BACKDROPS[(current_index + 1) % len(IMAGE_BACKDROPS)]
        return self.backdrop

    def toggle_source(self) -> bool:
        if not self.has_source:
            self.show_source = False
            return False
        self.show_source = not self.show_source
        return self.show_source

    def tick(self, dt: float, animated: bool = True) -> None:
        if not animated:
            self.pan_x = self.target_pan_x
            self.pan_y = self.target_pan_y
            return
        self.pan_x = smooth_approach(self.pan_x, self.target_pan_x, dt, speed=18.0)
        self.pan_y = smooth_approach(self.pan_y, self.target_pan_y, dt, speed=18.0)

    def to_dict(self) -> dict[str, Any]:  # Any: JSON-serializable snapshot payload
        return {
            'path': self.path,
            'width': self.width,
            'height': self.height,
            'file_size_bytes': self.file_size_bytes,
            'format': self.format_label,
            'has_alpha': self.has_alpha,
            'is_vector': self.is_vector,
            'has_source': self.has_source,
            'show_source': self.show_source,
            'zoom_mode': self.zoom_mode,
            'zoom_level': round(self.zoom_level, 3),
            'backdrop': self.backdrop,
        }
