import pygame

from dandy_ide.infrastructure.gpu_presenter import (
    FRAGMENT_SHADER_SOURCE,
    VERTEX_SHADER_SOURCE,
    CpuWindowPresenter,
    create_window_presenter,
    should_attempt_gpu,
    surface_texture_swizzle,
)


def test_should_attempt_gpu_respects_dummy_driver_and_env_flag(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.delenv("DANDY_GPU", raising=False)
    assert should_attempt_gpu() is False

    monkeypatch.setenv("SDL_VIDEODRIVER", "x11")
    assert should_attempt_gpu() is True

    monkeypatch.setenv("DANDY_GPU", "0")
    assert should_attempt_gpu() is False

    monkeypatch.setenv("DANDY_GPU", "cpu")
    assert should_attempt_gpu() is False

    monkeypatch.setenv("DANDY_GPU", "1")
    assert should_attempt_gpu() is True


def test_create_window_presenter_falls_back_to_cpu_when_headless():
    pygame.init()
    try:
        presenter = create_window_presenter(
            title="Test", size=(320, 200), hidden=True
        )
        assert isinstance(presenter, CpuWindowPresenter)
        assert presenter.is_gpu_accelerated is False
        assert presenter.backend_name == "cpu"
        presenter.surface.fill((30, 40, 50))
        presenter.present(crt_effect=False)
        presenter.present(crt_effect=True)
        assert presenter.sync_size().get_size() == (320, 200)
        presenter.release()
    finally:
        pygame.quit()


def test_gpu_shaders_compile_and_render_both_normal_and_crt_passes():
    import moderngl

    try:
        context = moderngl.create_standalone_context(require=330)
    except Exception:
        return

    try:
        program = context.program(
            vertex_shader=VERTEX_SHADER_SOURCE,
            fragment_shader=FRAGMENT_SHADER_SOURCE,
        )
        vertex_array = context.vertex_array(program, [])
        size = (64, 48)
        surface = pygame.Surface(size, depth=32)
        surface.fill((60, 120, 200))
        pygame.draw.rect(surface, (240, 240, 240), pygame.Rect(16, 12, 32, 24))

        texture = context.texture(size, 4)
        texture.swizzle = surface_texture_swizzle(surface)
        texture.write(surface.get_buffer())
        texture.filter = (moderngl.NEAREST, moderngl.NEAREST)
        framebuffer = context.simple_framebuffer(size)
        framebuffer.use()
        texture.use(location=0)
        program["u_frame"].value = 0
        program["u_resolution"].value = (float(size[0]), float(size[1]))

        program["u_crt"].value = 0
        vertex_array.render(moderngl.TRIANGLES, vertices=3)
        normal_bytes = framebuffer.read(components=3)
        assert len(normal_bytes) == size[0] * size[1] * 3
        assert tuple(normal_bytes[:3]) == (60, 120, 200)

        program["u_crt"].value = 1
        vertex_array.render(moderngl.TRIANGLES, vertices=3)
        crt_bytes = framebuffer.read(components=3)
        assert len(crt_bytes) == size[0] * size[1] * 3
        assert crt_bytes != normal_bytes

        framebuffer.release()
        texture.release()
        vertex_array.release()
        program.release()
    finally:
        context.release()
