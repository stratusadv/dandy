import io
from collections import OrderedDict
from pathlib import Path

import pygame

from dandy_ide.domain.explorer import IMAGE_BACKDROP_DARK, IMAGE_BACKDROP_LIGHT, ImagePreview
from dandy_ide.domain.icons import resolve_svg_tokens
from dandy_ide.domain.theme import Theme

RAW_IMAGE_CACHE_LIMIT = 8
SCALED_IMAGE_CACHE_LIMIT = 12
THUMBNAIL_CACHE_LIMIT = 48
CHECKER_TILE_CACHE_LIMIT = 8
CHECKER_TILE_TARGET_PIXELS = 256
MAX_RASTER_DIMENSION = 4096

SurfaceFormatKey = tuple[int, tuple[int, int, int, int]]


def _surface_format_key(target_surface: pygame.Surface | None) -> SurfaceFormatKey | None:
    if target_surface is None:
        return None
    return (target_surface.get_bitsize(), target_surface.get_masks())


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
            tuple[str, int, int, int, tuple[int, int, int] | None, str, SurfaceFormatKey | None],
            pygame.Surface,
        ] = OrderedDict()
        self._thumbnail_cache: OrderedDict[
            tuple[str, int, int, int, int, SurfaceFormatKey | None], pygame.Surface
        ] = OrderedDict()
        self._checker_cache: OrderedDict[
            tuple[int, tuple[int, int, int], tuple[int, int, int], SurfaceFormatKey | None],
            pygame.Surface,
        ] = OrderedDict()
        self._alpha_templates: dict[SurfaceFormatKey, pygame.Surface] = {}

    def clear(self) -> None:
        self._raw_cache.clear()
        self._scaled_cache.clear()
        self._thumbnail_cache.clear()
        self._checker_cache.clear()
        self._alpha_templates.clear()

    def _alpha_template_for(self, target_surface: pygame.Surface) -> pygame.Surface:
        format_key = (target_surface.get_bitsize(), target_surface.get_masks())
        cached = self._alpha_templates.get(format_key)
        if cached is not None:
            return cached
        r_mask, g_mask, b_mask, a_mask = target_surface.get_masks()
        if target_surface.get_bitsize() == 32:
            alpha_mask = a_mask if a_mask != 0 else (0xFFFFFFFF ^ (r_mask | g_mask | b_mask))
            if alpha_mask != 0:
                template = pygame.Surface(
                    (1, 1), pygame.SRCALPHA, masks=(r_mask, g_mask, b_mask, alpha_mask)
                )
                self._alpha_templates[format_key] = template
                return template
        template = pygame.Surface((1, 1), pygame.SRCALPHA)
        self._alpha_templates[format_key] = template
        return template

    def _match_surface_format(
        self,
        surface: pygame.Surface,
        target_surface: pygame.Surface | None,
        *,
        preserve_alpha: bool,
    ) -> pygame.Surface:
        if target_surface is None:
            return surface
        # measured: pygame.image.load and load_sized_svg return ABGR8888 surfaces whose channel
        # order differs from the 32-bit XRGB display surface, causing ~12ms format-converting
        # software blits per frame; converting once into a matching template drops blits to ~0.5ms.
        try:
            if preserve_alpha:
                template = self._alpha_template_for(target_surface)
                if surface.get_masks() == template.get_masks() and bool(
                    surface.get_flags() & pygame.SRCALPHA
                ):
                    return surface
                return surface.convert(template)
            if (
                surface.get_bitsize() == target_surface.get_bitsize()
                and surface.get_masks() == target_surface.get_masks()
                and not (surface.get_flags() & pygame.SRCALPHA)
            ):
                return surface
            return surface.convert(target_surface)
        except (pygame.error, ValueError):
            return surface

    def thumbnail_for(
        self,
        path: str,
        max_width: int,
        max_height: int,
        *,
        corner_radius: int = 0,
        target_surface: pygame.Surface | None = None,
    ) -> pygame.Surface | None:
        bound_width = max(16, int(max_width))
        bound_height = max(16, int(max_height))
        radius = max(0, int(corner_radius))
        try:
            mtime_ns = Path(path).stat().st_mtime_ns
        except OSError:
            return None

        format_key = _surface_format_key(target_surface)
        thumb_key = (path, mtime_ns, bound_width, bound_height, radius, format_key)
        cached = self._thumbnail_cache.get(thumb_key)
        if cached is not None:
            self._thumbnail_cache.move_to_end(thumb_key)
            return cached

        raw_surface = self._load_raw_raster(path, mtime_ns)
        if raw_surface is None:
            return None
        raw_w, raw_h = raw_surface.get_size()
        if raw_w <= 0 or raw_h <= 0:
            return None

        fit_ratio = min(bound_width / float(raw_w), bound_height / float(raw_h), 1.0)
        if raw_w < 32 and raw_h < 32:
            fit_ratio = min(bound_width / float(raw_w), bound_height / float(raw_h), 4.0)
        target_w = max(1, round(raw_w * fit_ratio))
        target_h = max(1, round(raw_h * fit_ratio))
        scaled = self._scale_raster(raw_surface, (target_w, target_h))
        if scaled is None:
            return None

        rgba = pygame.Surface((target_w, target_h), pygame.SRCALPHA)
        rgba.blit(scaled, (0, 0))
        if radius > 0:
            effective_radius = min(radius, target_w // 2, target_h // 2)
            mask = pygame.Surface((target_w, target_h), pygame.SRCALPHA)
            pygame.draw.rect(
                mask,
                (255, 255, 255, 255),
                (0, 0, target_w, target_h),
                border_radius=effective_radius,
            )
            rgba.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)

        matched = self._match_surface_format(rgba, target_surface, preserve_alpha=True)
        if len(self._thumbnail_cache) >= THUMBNAIL_CACHE_LIMIT:
            self._thumbnail_cache.popitem(last=False)
        self._thumbnail_cache[thumb_key] = matched
        return matched

    def surface_for(
        self,
        preview: ImagePreview,
        target_width: int,
        target_height: int,
        theme: Theme,
        *,
        target_surface: pygame.Surface | None = None,
        fast_scale: bool = False,
    ) -> pygame.Surface | None:
        try:
            mtime_ns = Path(preview.path).stat().st_mtime_ns
        except OSError:
            return None

        render_width, render_height = _clamp_target_size(target_width, target_height)
        svg_color = _svg_primary_color(preview, theme) if preview.is_vector else None
        theme_key = theme.mode if preview.is_vector else ''
        format_key = _surface_format_key(target_surface)
        scaled_key = (
            preview.path,
            mtime_ns,
            render_width,
            render_height,
            svg_color,
            theme_key,
            format_key,
        )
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
            rendered = self._scale_raster(
                raw_surface, (render_width, render_height), fast_scale=fast_scale
            )

        if rendered is None:
            return None
        has_alpha = bool(
            preview.is_vector
            or (rendered.get_flags() & pygame.SRCALPHA)
            or rendered.get_masks()[3] != 0
        )
        matched = self._match_surface_format(rendered, target_surface, preserve_alpha=has_alpha)
        if fast_scale and not preview.is_vector:
            return matched
        if len(self._scaled_cache) >= SCALED_IMAGE_CACHE_LIMIT:
            self._scaled_cache.popitem(last=False)
        self._scaled_cache[scaled_key] = matched
        return matched

    def checker_tile(
        self,
        cell_size: int,
        color_a: tuple[int, int, int],
        color_b: tuple[int, int, int],
        *,
        target_surface: pygame.Surface | None = None,
    ) -> pygame.Surface:
        size = max(4, int(cell_size))
        format_key = _surface_format_key(target_surface)
        key = (size, color_a, color_b, format_key)
        cached = self._checker_cache.get(key)
        if cached is not None:
            self._checker_cache.move_to_end(key)
            return cached
        # measured: a ~256px format-matched tile cuts checkerboard blits from ~375/frame (~6.5ms)
        # down to ~15/frame (~0.45ms) while keeping an even cell count so tiling is seamless.
        cells_per_side = max(4, (CHECKER_TILE_TARGET_PIXELS // size) // 2 * 2)
        tile_span = size * cells_per_side
        tile = pygame.Surface((tile_span, tile_span))
        tile.fill(color_a)
        unit_span = size * 2
        pygame.draw.rect(tile, color_b, (size, 0, size, size))
        pygame.draw.rect(tile, color_b, (0, size, size, size))
        filled_x = unit_span
        while filled_x < tile_span:
            copy_width = min(filled_x, tile_span - filled_x)
            tile.blit(tile, (filled_x, 0), area=(0, 0, copy_width, unit_span))
            filled_x += copy_width
        filled_y = unit_span
        while filled_y < tile_span:
            copy_height = min(filled_y, tile_span - filled_y)
            tile.blit(tile, (0, filled_y), area=(0, 0, tile_span, copy_height))
            filled_y += copy_height
        matched = self._match_surface_format(tile, target_surface, preserve_alpha=False)
        if len(self._checker_cache) >= CHECKER_TILE_CACHE_LIMIT:
            self._checker_cache.popitem(last=False)
        self._checker_cache[key] = matched
        return matched

    def _load_raw_raster(self, path: str, mtime_ns: int) -> pygame.Surface | None:
        raw_key = (path, mtime_ns)
        cached = self._raw_cache.get(raw_key)
        if cached is not None:
            self._raw_cache.move_to_end(raw_key)
            return cached
        try:
            if Path(path).stat().st_size > 25 * 1024 * 1024:
                return None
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
        self, raw_surface: pygame.Surface, target_size: tuple[int, int], *, fast_scale: bool = False
    ) -> pygame.Surface | None:
        raw_width, raw_height = raw_surface.get_size()
        target_width, target_height = target_size
        if (target_width, target_height) == (raw_width, raw_height):
            return raw_surface
        try:
            if fast_scale or (target_width >= raw_width * 2 and target_height >= raw_height * 2):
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
            svg_path = Path(path)
            if svg_path.stat().st_size > 2 * 1024 * 1024:
                return None
            raw_svg = svg_path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            return None
        themed_svg = resolve_svg_tokens(raw_svg, primary_color, theme=theme)
        try:
            # verified-live: pygame-ce 2.5+ exposes native NanoSVG load_sized_svg returning RGBA Surface.
            return pygame.image.load_sized_svg(io.BytesIO(themed_svg.encode('utf-8')), target_size)
        except (pygame.error, OSError, ValueError):
            return None
