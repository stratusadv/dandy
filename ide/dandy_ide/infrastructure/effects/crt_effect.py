import math

import pygame

SCANLINE_PERIOD = 3
SCANLINE_SHADE = 90
GLOW_MULTIPLIER = 70
GLOW_REDUCTION = 2
VIGNETTE_GRID = (48, 30)
VIGNETTE_START = 0.55
VIGNETTE_SPAN = 0.85
VIGNETTE_CURVE = 1.6
VIGNETTE_STRENGTH = 110


class CrtEffect:
    def __init__(
        self,
        scanline_period: int = SCANLINE_PERIOD,
        scanline_shade: int = SCANLINE_SHADE,
        glow_multiplier: int = GLOW_MULTIPLIER,
        glow_reduction: int = GLOW_REDUCTION,
        vignette_strength: int = VIGNETTE_STRENGTH,
    ) -> None:
        self.scanline_period = max(scanline_period, 2)
        self.scanline_shade = scanline_shade
        self.glow_multiplier = glow_multiplier
        self.glow_reduction = max(glow_reduction, 2)
        self.vignette_strength = vignette_strength
        self._size: tuple[int, int] | None = None
        self._surface_key: tuple[int, int, int, int] | None = None
        self._overlay: pygame.Surface | None = None
        self._shrunk_surface: pygame.Surface | None = None
        self._blurred_surface: pygame.Surface | None = None

    def release(self) -> None:
        self._size = None
        self._surface_key = None
        self._overlay = None
        self._shrunk_surface = None
        self._blurred_surface = None

    def apply(self, surface: pygame.Surface) -> None:
        size = surface.get_size()
        self._ensure_masks(size, surface)
        if self.glow_multiplier > 0:
            self._add_glow(surface, size)
        if self._overlay is not None:
            surface.blit(self._overlay, (0, 0))

    def _ensure_masks(self, size: tuple[int, int], surface: pygame.Surface) -> None:
        if self._size != size:
            self._size = size
            self._overlay = self._build_overlay(size)
            self._surface_key = None
            self._shrunk_surface = None
            self._blurred_surface = None

        if self.glow_multiplier > 0:
            surface_key = (
                size[0],
                size[1],
                surface.get_bitsize(),
                surface.get_flags() & pygame.SRCALPHA,
            )
            if self._surface_key != surface_key:
                self._surface_key = surface_key
                shrunk_size = (
                    max(size[0] // self.glow_reduction, 1),
                    max(size[1] // self.glow_reduction, 1),
                )
                self._shrunk_surface = pygame.Surface(shrunk_size, 0, surface)
                self._blurred_surface = pygame.Surface(size, 0, surface)

    def _add_glow(self, surface: pygame.Surface, size: tuple[int, int]) -> None:
        assert self._shrunk_surface is not None
        assert self._blurred_surface is not None
        shrunk_size = self._shrunk_surface.get_size()
        pygame.transform.smoothscale(surface, shrunk_size, self._shrunk_surface)
        # provider-documented: pygame's BLEND_RGB_ADD saturates and ignores source alpha, so
        # glow strength is premultiplied into the shrunk copy (1/4 pixels) before upscaling.
        multiplier = max(0, min(255, self.glow_multiplier))
        self._shrunk_surface.fill(
            (multiplier, multiplier, multiplier), special_flags=pygame.BLEND_RGB_MULT
        )
        pygame.transform.smoothscale(self._shrunk_surface, size, self._blurred_surface)
        # measured: BLEND_RGB_ADD takes pygame-ce's fast 3-channel path (~4x faster than BLEND_RGBA_ADD).
        surface.blit(self._blurred_surface, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

    def _build_overlay(self, size: tuple[int, int]) -> pygame.Surface | None:
        if self.scanline_shade <= 0 and self.vignette_strength <= 0:
            return None
        if self.scanline_shade > 0 and self.vignette_strength > 0:
            overlay = self._build_scanlines(size)
            overlay.blit(self._build_vignette(size), (0, 0))
        elif self.scanline_shade > 0:
            overlay = self._build_scanlines(size)
        else:
            overlay = self._build_vignette(size)
        try:
            return overlay.convert_alpha()
        except pygame.error:
            return overlay

    def _build_scanlines(self, size: tuple[int, int]) -> pygame.Surface:
        scanline_mask = pygame.Surface(size, pygame.SRCALPHA)
        scanline_mask.fill((0, 0, 0, 0))
        for scanline_top in range(0, size[1], self.scanline_period):
            scanline_mask.fill((0, 0, 0, self.scanline_shade), (0, scanline_top, size[0], 1))
        return scanline_mask

    def _build_vignette(self, size: tuple[int, int]) -> pygame.Surface:
        columns, rows = VIGNETTE_GRID
        grid = pygame.Surface((columns, rows), pygame.SRCALPHA)
        grid.fill((0, 0, 0, 0))
        for row_index in range(rows):
            vertical = (2 * row_index / (rows - 1) - 1) ** 2
            for column_index in range(columns):
                horizontal = (2 * column_index / (columns - 1) - 1) ** 2
                distance = math.sqrt(horizontal + vertical)
                falloff = (
                    min(max((distance - VIGNETTE_START) / VIGNETTE_SPAN, 0.0), 1.0)
                    ** VIGNETTE_CURVE
                )
                grid.set_at(
                    (column_index, row_index), (0, 0, 0, int(self.vignette_strength * falloff))
                )
        return pygame.transform.smoothscale(grid, size)
