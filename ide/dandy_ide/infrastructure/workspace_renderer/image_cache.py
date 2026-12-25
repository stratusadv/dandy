import io
from collections import OrderedDict
from pathlib import Path

import pygame

from dandy_ide.domain.explorer import IMAGE_BACKDROP_DARK, IMAGE_BACKDROP_LIGHT, ImagePreview
from dandy_ide.domain.icons import resolve_svg_tokens
from dandy_ide.domain.theme import Theme

RAW_IMAGE_CACHE_LIMIT = 8
SCALED_IMAGE_CACHE_LIMIT = 12
CHECKER_TILE_CACHE_LIMIT = 8
MAX_RASTER_DIMENSION = 4096


def _clamp_target_size(width: int, height: int) -> tuple[int, int]:
    clamped_width = max(1, int(width))
    clamped_height = max(1, int(height))
    largest = max(clamped_width, clamped_height)
    if largest <= MAX_RASTER_DIMENSION:
        return (clamped_width, clamped_height)
    ratio = MAX_RASTER_DIMENSION / float(largest)
    return (max(1, round(clamped_width * ratio)), max(1, round(clamped_height * ratio)))


def _svg_primary_color(preview: ImagePreview, theme: Theme) -> tuple[int, int, int]:
    if preview.backdrop == IMAGE_BACKDROP_DARK:
        return theme.color('image_mat_light')
    if preview.backdrop == IMAGE_BACKDROP_LIGHT:
        return theme.color('image_mat_dark')
    return theme.text


class ImageSurfaceCache:
    def __init__(self) -> None:
        self._raw_cache: OrderedDict[tuple[str, int], pygame.Surface] = OrderedDict()
        self._scaled_cache: OrderedDict[
            tuple[str, int, int, int, tuple[int, int, int] | None, str], pygame.Surface
        ] = OrderedDict()
        self._checker_cache: OrderedDict[
            tuple[int, tuple[int, int, int], tuple[int, int, int]], pygame.Surface
        ] = OrderedDict()

    def clear(self) -> None:
        self._raw_cache.clear()
        self._scaled_cache.clear()
        self._checker_cache.clear()

    def surface_for(
        self, preview: ImagePreview, target_width: int, target_height: int, theme: Theme
    ) -> pygame.Surface | None:
        try:
            mtime_ns = Path(preview.path).stat().st_mtime_ns
        except OSError:
            return None

        render_width, render_height = _clamp_target_size(target_width, target_height)
        svg_color = _svg_primary_color(preview, theme) if preview.is_vector else None
        theme_key = theme.mode if preview.is_vector else ''
        scaled_key = (preview.path, mtime_ns, render_width, render_height, svg_color, theme_key)
        cached_scaled = self._scaled_cache.get(scaled_key)
        if cached_scaled is not None:
            self._scaled_cache.move_to_end(scaled_key)
            return cached_scaled

        if preview.is_vector:
            rendered = self._rasterize_svg(
                preview.path, (render_width, render_height), svg_color or theme.text, theme
            )
        else:
            raw_surface = self._load_raw_raster(preview.path, mtime_ns)
            if raw_surface is None:
                return None
            rendered = self._scale_raster(raw_surface, (render_width, render_height))

        if rendered is None:
            return None
        if len(self._scaled_cache) >= SCALED_IMAGE_CACHE_LIMIT:
            self._scaled_cache.popitem(last=False)
        self._scaled_cache[scaled_key] = rendered
        return rendered

    def checker_tile(
        self, cell_size: int, color_a: tuple[int, int, int], color_b: tuple[int, int, int]
    ) -> pygame.Surface:
        size = max(4, int(cell_size))
        key = (size, color_a, color_b)
        cached = self._checker_cache.get(key)
        if cached is not None:
            self._checker_cache.move_to_end(key)
            return cached
        tile_span = size * 4
        tile = pygame.Surface((tile_span, tile_span))
        tile.fill(color_a)
        for row_index in range(4):
            for col_index in range(4):
                if (row_index + col_index) % 2 == 1:
                    pygame.draw.rect(
                        tile, color_b, (col_index * size, row_index * size, size, size)
                    )
        if len(self._checker_cache) >= CHECKER_TILE_CACHE_LIMIT:
            self._checker_cache.popitem(last=False)
        self._checker_cache[key] = tile
        return tile

    def _load_raw_raster(self, path: str, mtime_ns: int) -> pygame.Surface | None:
        raw_key = (path, mtime_ns)
        cached = self._raw_cache.get(raw_key)
        if cached is not None:
            self._raw_cache.move_to_end(raw_key)
            return cached
        try:
            loaded = pygame.image.load(path)
        except (pygame.error, OSError, ValueError):
            return None
        if loaded.get_bitsize() not in (24, 32):
            rgba = pygame.Surface(loaded.get_size(), pygame.SRCALPHA)
            rgba.blit(loaded, (0, 0))
            loaded = rgba
        if len(self._raw_cache) >= RAW_IMAGE_CACHE_LIMIT:
            self._raw_cache.popitem(last=False)
        self._raw_cache[raw_key] = loaded
        return loaded

    def _scale_raster(
        self, raw_surface: pygame.Surface, target_size: tuple[int, int]
    ) -> pygame.Surface | None:
        raw_width, raw_height = raw_surface.get_size()
        target_width, target_height = target_size
        if (target_width, target_height) == (raw_width, raw_height):
            return raw_surface
        try:
            if target_width >= raw_width * 2 and target_height >= raw_height * 2:
                return pygame.transform.scale(raw_surface, target_size)
            return pygame.transform.smoothscale(raw_surface, target_size)
        except (pygame.error, ValueError):
            try:
                return pygame.transform.scale(raw_surface, target_size)
            except (pygame.error, ValueError):
                return None

    def _rasterize_svg(
        self,
        path: str,
        target_size: tuple[int, int],
        primary_color: tuple[int, int, int],
        theme: Theme,
    ) -> pygame.Surface | None:
        try:
            raw_svg = Path(path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            return None
        themed_svg = resolve_svg_tokens(raw_svg, primary_color, theme=theme)
        try:
            # verified-live: pygame-ce 2.5+ exposes native NanoSVG load_sized_svg returning RGBA Surface.
            return pygame.image.load_sized_svg(io.BytesIO(themed_svg.encode('utf-8')), target_size)
        except (pygame.error, OSError, ValueError):
            return None
