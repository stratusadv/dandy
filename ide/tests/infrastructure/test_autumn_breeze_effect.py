import pygame
import pytest

from dandy_ide.infrastructure.effects.ambient import (
    AMBIENT_VERTEX_SHADER_SOURCE,
    AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE,
    AUTUMN_BREEZE_PRESETS,
    autumn_breeze_bounds,
    autumn_breeze_preset_for_level,
    render_autumn_breeze_cpu,
)


def _render(level: str, time_seconds: float, *, light_mode: bool = False) -> pygame.Surface:
    surface = pygame.Surface((320, 220))
    surface.fill((18, 22, 30))
    render_autumn_breeze_cpu(
        surface, level=level, time_seconds=time_seconds, scale=1.0, light_mode=light_mode
    )
    return surface


def _changed_pixels(surface: pygame.Surface, background: tuple[int, int, int]) -> int:
    return sum(
        1
        for y_coord in range(0, 220, 2)
        for x_coord in range(0, 320, 2)
        if surface.get_at((x_coord, y_coord))[:3] != background
    )


def test_autumn_breeze_registry_levels_are_off_plus_named_strengths() -> None:
    assert set(AUTUMN_BREEZE_PRESETS) == {'off', 'breeze', 'gust', 'squall'}
    off = autumn_breeze_preset_for_level('off')
    assert off is not None and off.count == 0
    counts = [autumn_breeze_preset_for_level(level).count for level in ('breeze', 'gust', 'squall')]
    assert counts == sorted(counts) and counts[0] > 0
    assert autumn_breeze_preset_for_level(' GUST ') is autumn_breeze_preset_for_level('gust')
    assert autumn_breeze_preset_for_level('monsoon') is None


def test_autumn_breeze_cpu_render_is_deterministic_per_level_and_theme() -> None:
    squall = _render('squall', 2.4)
    assert pygame.image.tobytes(squall, 'RGBA') == pygame.image.tobytes(
        _render('squall', 2.4), 'RGBA'
    )

    gust = _render('gust', 2.4)
    squall_pixels = _changed_pixels(squall, (18, 22, 30))
    gust_pixels = _changed_pixels(gust, (18, 22, 30))
    assert gust_pixels > 10
    assert squall_pixels > gust_pixels

    assert pygame.image.tobytes(
        _render('gust', 2.4, light_mode=True), 'RGBA'
    ) != pygame.image.tobytes(gust, 'RGBA')

    off = _render('off', 2.4)
    assert _changed_pixels(off, (18, 22, 30)) == 0


def test_autumn_breeze_bounds_cover_leaves_and_skip_off_level() -> None:
    assert autumn_breeze_bounds(level='off', time_seconds=2.4, resolution=(1280, 800)) is None
    assert autumn_breeze_bounds(level='monsoon', time_seconds=2.4, resolution=(1280, 800)) is None

    bounds = autumn_breeze_bounds(
        level='squall', time_seconds=2.4, resolution=(1280, 800), scale=1.0
    )
    assert bounds is not None
    assert pygame.Rect(0, 0, 1280, 800).contains(bounds)
    assert bounds.width > 100 and bounds.height > 100


def test_autumn_breeze_leaves_reach_every_viewport_edge() -> None:
    resolution = (320, 220)
    for level in ('breeze', 'gust', 'squall'):
        bounds = [
            autumn_breeze_bounds(level=level, time_seconds=step * 0.07, resolution=resolution)
            for step in range(40)
        ]
        assert all(item is not None for item in bounds)
        assert min(item.left for item in bounds) == 0
        assert max(item.right for item in bounds) == resolution[0]
        assert min(item.top for item in bounds) == 0
        assert max(item.bottom for item in bounds) == resolution[1]


def test_autumn_breeze_squall_transport_is_horizontal() -> None:
    from dandy_ide.infrastructure.effects.ambient.autumn_breeze import _leaf_pose

    resolution = (1280, 800)
    preset = autumn_breeze_preset_for_level('squall')
    assert preset is not None
    span = resolution[0] * 1.5
    horizontal = 0.0
    vertical = 0.0
    for leaf_index in range(preset.count):
        previous = None
        for step in range(400):
            time_seconds = step * 0.02
            pose = _leaf_pose(
                leaf_index, time_seconds * preset.speed, resolution, preset.size, preset.wind
            )
            current = (pose.x, pose.y, pose.fade, pose.angle)
            if previous is not None:
                delta_x = abs(current[0] - previous[0]) % span
                delta_x = min(delta_x, span - delta_x)
                if current[2] > 0.5 and previous[2] > 0.5:
                    horizontal += delta_x
                    vertical += abs(current[1] - previous[1])
                    assert delta_x > 0.0 or abs(current[1] - previous[1]) > 0.0
            previous = current
    assert horizontal > vertical


def test_autumn_breeze_glsl_shader_compiles_and_renders_when_gl_available() -> None:
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')
    try:
        program = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE,
        )
        for name in (
            'u_resolution',
            'u_time',
            'u_scale',
            'u_is_light',
            'u_count',
            'u_opacity',
            'u_speed',
            'u_wind',
            'u_size',
        ):
            assert name in program
        preset = autumn_breeze_preset_for_level('squall')
        assert preset is not None
        vao = ctx.vertex_array(program, [])
        fbo = ctx.simple_framebuffer((160, 120))
        fbo.use()
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        program['u_resolution'].value = (160.0, 120.0)
        program['u_time'].value = 2.4
        program['u_scale'].value = 1.0
        program['u_is_light'].value = 0
        program['u_count'].value = preset.count
        program['u_opacity'].value = preset.opacity
        program['u_speed'].value = preset.speed
        program['u_wind'].value = preset.wind
        program['u_size'].value = preset.size
        vao.render(moderngl.TRIANGLES, vertices=3)
        first_frame = fbo.read(components=4)

        ctx.clear(0.0, 0.0, 0.0, 0.0)
        vao.render(moderngl.TRIANGLES, vertices=3)
        assert fbo.read(components=4) == first_frame
        assert any(byte > 0 for byte in first_frame)

        fbo.release()
        vao.release()
        program.release()
    finally:
        ctx.release()
