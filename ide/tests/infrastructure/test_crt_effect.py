import pygame

from dandy_ide.infrastructure.effects.crt_effect import CrtEffect


def solid(size, color):
    surface = pygame.Surface(size)
    surface.fill(color)
    return surface


def test_scanlines_darken_every_third_row():
    surface = solid((12, 9), (200, 200, 200))
    CrtEffect(scanline_shade=90, glow_multiplier=0, vignette_strength=0).apply(surface)
    rows = [surface.get_at((6, row))[1] for row in range(9)]
    assert rows[0] < rows[1] == rows[2]
    assert rows[3] < rows[4] == rows[5]
    assert rows[1] == 200


def test_glow_spills_light_onto_the_dark_pixels_beside_a_glyph():
    surface = solid((40, 40), (0, 0, 0))
    pygame.draw.rect(surface, (255, 255, 255), (18, 18, 4, 4))
    CrtEffect(scanline_shade=0, vignette_strength=0, glow_reduction=4).apply(surface)
    assert surface.get_at((20, 20))[0] == 255
    assert surface.get_at((14, 20))[0] > 0
    assert surface.get_at((2, 20))[0] == 0


def test_vignette_darkens_the_corners_more_than_the_middle():
    surface = solid((120, 80), (200, 200, 200))
    CrtEffect(scanline_shade=0, glow_multiplier=0).apply(surface)
    corner = sum(surface.get_at((1, 1))[:3])
    middle = sum(surface.get_at((60, 40))[:3])
    assert corner < middle
    assert middle == 600


def test_masks_are_rebuilt_only_when_the_size_changes():
    effect = CrtEffect()
    effect.apply(solid((30, 20), (10, 20, 30)))
    first_mask = effect._overlay
    first_shrunk = effect._shrunk_surface
    first_blurred = effect._blurred_surface
    effect.apply(solid((30, 20), (10, 20, 30)))
    assert effect._overlay is first_mask
    assert effect._shrunk_surface is first_shrunk
    assert effect._blurred_surface is first_blurred
    effect.apply(solid((40, 20), (10, 20, 30)))
    assert effect._overlay is not first_mask
    assert effect._shrunk_surface is not first_shrunk
    assert effect._blurred_surface is not first_blurred


def test_release_frees_cached_surfaces():
    effect = CrtEffect()
    effect.apply(solid((30, 20), (10, 20, 30)))
    assert effect._overlay is not None
    assert effect._shrunk_surface is not None
    assert effect._blurred_surface is not None
    effect.release()
    assert effect._overlay is None
    assert effect._shrunk_surface is None
    assert effect._blurred_surface is None


def test_apply_copes_with_surfaces_smaller_than_the_effect_knobs():
    effect = CrtEffect()
    effect.apply(solid((2, 1), (5, 5, 5)))
    effect.apply(solid((1, 1), (5, 5, 5)))
    effect.apply(solid((300, 200), (20, 20, 20)))
